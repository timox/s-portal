#!/usr/bin/env python3
"""openbao_pki — PKI interne OpenBao, self-service (page admin Certificats).

Deux moteurs OpenBao distincts :
  - pki/            matériel crypto (CA, rôle, émission, révocation) — jamais
                     de lecture sur la clé privée de la CA (aucun endpoint
                     Vault PKI ne l'expose de toute façon).
  - secret/pki-meta/<serial>   contexte humain (usage, demandeur, date) ET
                     matériel émis (certificat + clé privée + chaîne CA) —
                     Vault ne restitue la clé qu'une fois à l'émission, mais
                     rien n'empêche de la stocker nous-mêmes dans le même
                     coffre que les credentials utilisateur (secret/users/*) :
                     même moteur KV, même modèle de confiance. Choix explicite
                     (2026-09-23) : la disponibilité continue prime sur la
                     réduction de la fenêtre d'exposition côté Vault natif.

AppRole DÉDIÉE 'pki-issuer' (policy du même nom), consolidée : émission +
révocation + lecture d'état + métadonnée, un seul rôle pour toute la
fonctionnalité (cf. bootstrap-openbao.sh section 6). Aucun FALLBACK : si
OpenBao est indisponible, les opérations lèvent OpenBaoError.
"""

import base64
import ipaddress
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

import cert_export

OPENBAO_ADDR = os.environ.get('OPENBAO_ADDR', '').rstrip('/')
OPENBAO_ROLE_ID = os.environ.get('OPENBAO_PKI_ROLE_ID', '')
OPENBAO_SECRET_ID = os.environ.get('OPENBAO_PKI_SECRET_ID', '')
OPENBAO_MOUNT = os.environ.get('OPENBAO_MOUNT', 'secret')
PKI_ROLE_NAME = os.environ.get('PKI_ROLE_NAME', 'internal')
# Rôle des équipements d'infrastructure (hyperviseurs, iDRAC, baies) : example.lan
# seul, durée longue (2 ans), hors ACME. Posé par bootstrap-openbao.sh, section 6.
PKI_INFRA_ROLE_NAME = 'infra'
PKI_ROLES = (PKI_ROLE_NAME, PKI_INFRA_ROLE_NAME)

_BAO_CTX = ssl.create_default_context()
_BAO_CTX.check_hostname = False
_BAO_CTX.verify_mode = ssl.CERT_NONE

_token = {'value': None, 'exp': 0.0}

# Common name : nom d'hôte/domaine raisonnable (mêmes règles qu'un fqdn), pas
# de wildcard ici (pas d'usage identifié, allowed_domains du rôle contraint déjà).
_CN_RE = re.compile(r'^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$')
_SERIAL_RE = re.compile(r'^[0-9a-fA-F:-]{8,128}$')


class OpenBaoError(RuntimeError):
    """Le coffre est indisponible ou refuse l'opération. Jamais silencieux."""


def _join_chain(value):
    """Vault renvoie ca_chain en LISTE de certificats PEM (un élément par
    certificat de la chaîne), jamais une chaîne déjà concaténée — contrairement
    à `certificate` et `issuing_ca`. Normalise en une seule chaîne PEM (blocs
    concaténés), format attendu partout ailleurs (stockage, UI, cert_export)."""
    if isinstance(value, list):
        return '\n'.join(value)
    return value


def _fmt_ts(value):
    """Vault renvoie expiration en epoch (int) ; normalise en ISO 8601 UTC.
    Accepte aussi une valeur déjà texte (idempotent, entrées déjà migrées)."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
    return value


def is_configured():
    return bool(OPENBAO_ADDR and OPENBAO_ROLE_ID and OPENBAO_SECRET_ID)


def _login():
    now = time.time()
    if _token['value'] and now < _token['exp']:
        return _token['value']
    if not is_configured():
        raise OpenBaoError('openbao_pki_not_configured (OPENBAO_ADDR/OPENBAO_PKI_ROLE_ID/OPENBAO_PKI_SECRET_ID)')
    body = json.dumps({'role_id': OPENBAO_ROLE_ID, 'secret_id': OPENBAO_SECRET_ID}).encode()
    req = urllib.request.Request(OPENBAO_ADDR + '/v1/auth/approle/login', data=body,
                                 headers={'Content-Type': 'application/json'})
    try:
        auth = json.loads(urllib.request.urlopen(req, timeout=5, context=_BAO_CTX).read()).get('auth', {})
    except Exception as e:
        raise OpenBaoError('login AppRole (pki-issuer) échoué: %s' % e)
    tok, ttl = auth.get('client_token'), auth.get('lease_duration', 300)
    if not tok:
        raise OpenBaoError('login AppRole (pki-issuer): pas de client_token')
    _token['value'], _token['exp'] = tok, now + max(30, ttl - 15)
    return tok


def _request(method, sub, payload=None):
    tok = _login()
    url = '%s/v1/%s' % (OPENBAO_ADDR, sub)
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {'X-Vault-Token': tok}
    if data is not None:
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=10, context=_BAO_CTX)
        raw = r.read()
        return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        detail = e.read().decode('utf-8', 'replace') if hasattr(e, 'read') else ''
        raise OpenBaoError('%s %s -> HTTP %s %s' % (method, sub, e.code, detail[:200]))
    except Exception as e:
        raise OpenBaoError('%s %s -> %s' % (method, sub, e))


def pki_status():
    """État lecture seule : CA (présence, pas la clé privée) + rôles d'émission.
    Un rôle absent d'OpenBao est signalé `present: false` : l'émission y échouera."""
    ca = _request('GET', 'pki/cert/ca')
    roles = []
    for name in PKI_ROLES:
        role = _request('GET', 'pki/roles/%s' % name)
        data = (role or {}).get('data') or {}
        roles.append({
            'name': name,
            'present': role is not None,
            'allowed_domains': data.get('allowed_domains'),
            'allow_subdomains': data.get('allow_subdomains'),
            'max_ttl_seconds': data.get('max_ttl'),
        })
    return {
        'ca_present': bool(ca and (ca.get('data') or {}).get('certificate')),
        'ca_certificate': (ca or {}).get('data', {}).get('certificate'),
        'default_role': PKI_ROLE_NAME,
        'roles': roles,
    }


def _check_names(common_name, alt_names, ip_sans):
    """Valide les noms avant OpenBao : un message clair par nom fautif. Le
    périmètre (allowed_domains) reste contrôlé par le rôle OpenBao."""
    for n in [common_name] + list(alt_names):
        if not _CN_RE.match(n or ''):
            raise ValueError('nom invalide: %r' % n)
    for ip in ip_sans:
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            raise ValueError('adresse IP invalide: %r' % ip)


def pki_issue(common_name, usage, requested_by, alt_names=(), ip_sans=(), role=None):
    """Émet un certificat, persiste certificat + clé privée + chaîne + contexte
    humain dans secret/pki-meta/<serial> (même coffre, même modèle de confiance
    que les credentials utilisateur — décision explicite du 2026-09-23, cf
    docstring du module) : la clé reste disponible après l'émission, pas
    seulement affichée une fois. Les formats non protégés du catalogue sont
    générés maintenant et stockés dans la même entrée sous `files` ; les formats
    protégés sont produits au téléchargement (cert_export.build_files).

    alt_names : SAN DNS en plus du CN (alias, CNAME) — le client TLS compare le
    nom saisi aux SAN, il ne suit pas le CNAME. ip_sans : SAN IP. role : l'un de
    PKI_ROLES (défaut PKI_ROLE_NAME). Lève ValueError sur une entrée invalide."""
    role = role or PKI_ROLE_NAME
    if role not in PKI_ROLES:
        raise ValueError('rôle inconnu: %r (attendu : %s)' % (role, ', '.join(PKI_ROLES)))
    alt_names = [n for n in alt_names if n != common_name]
    _check_names(common_name, alt_names, ip_sans)
    # Le rôle est en key_type=any (ACME, CSR EC) : sans type demandé, OpenBao refuse l'émission.
    # RSA 2048 = type par défaut du rôle avant le 29/10/2026, accepté par Kemp, NAS et Windows.
    payload = {'common_name': common_name, 'key_type': 'rsa', 'key_bits': 2048}
    if alt_names:
        payload['alt_names'] = ','.join(alt_names)
    if ip_sans:
        payload['ip_sans'] = ','.join(ip_sans)
    resp = _request('POST', 'pki/issue/%s' % role, payload)
    data = (resp or {}).get('data') or {}
    serial = data.get('serial_number')
    if not serial:
        raise OpenBaoError('émission pki/issue/%s: pas de serial_number en réponse' % role)
    issued_at = datetime.now(timezone.utc).isoformat()
    expires_at = _fmt_ts(data.get('expiration'))
    chain = _join_chain(data.get('ca_chain')) or data.get('issuing_ca')
    try:
        files = cert_export.build_files({'cert': data.get('certificate'), 'key': data.get('private_key'),
                                         'chain': chain, 'fqdn': common_name})
    except ValueError as e:
        raise OpenBaoError('génération des formats: %s' % e)
    meta = {
        'common_name': common_name,
        'alt_names': alt_names,
        'ip_sans': list(ip_sans),
        'role': role,
        'usage': (usage or '').strip()[:500],
        'requested_by': requested_by or '',
        'issued_at': issued_at,
        'expires_at': expires_at,
        'serial_number': serial,
        'certificate': data.get('certificate'),
        'private_key': data.get('private_key'),
        'ca_chain': chain,
        'files': {k: base64.b64encode(v).decode() for k, v in files.items()},
    }
    _request('POST', '%s/data/pki-meta/%s' % (OPENBAO_MOUNT, serial), {'data': meta})
    return {
        'certificate': data.get('certificate'),
        'private_key': data.get('private_key'),
        'ca_chain': _join_chain(data.get('ca_chain')) or data.get('issuing_ca'),
        'serial_number': serial,
        'issued_at': issued_at,
        'expires_at': expires_at,
        'alt_names': alt_names,
        'ip_sans': list(ip_sans),
        'role': role,
    }


def get_pki_material(serial):
    """Cert + clé + chaîne persistés, pour relecture à volonté après
    l'émission (symétrique de openbao_certs.get_subdomain_cert pour LE)."""
    if not _SERIAL_RE.match(serial or ''):
        raise OpenBaoError('serial invalide: %r' % serial)
    body = _request('GET', '%s/data/pki-meta/%s' % (OPENBAO_MOUNT, serial))
    meta = (body or {}).get('data', {}).get('data') if body else None
    if meta:
        meta['ca_chain'] = _join_chain(meta.get('ca_chain'))
    return meta


def get_pki_file(serial, fmt):
    """Octets d'un format stocké à l'émission, ou None (certificat émis avant
    ce stockage, ou format absent)."""
    b64 = ((get_pki_material(serial) or {}).get('files') or {}).get(fmt)
    return base64.b64decode(b64) if b64 else None


def revoke_pki_cert(serial):
    if not _SERIAL_RE.match(serial or ''):
        raise OpenBaoError('serial invalide: %r' % serial)
    _request('POST', 'pki/revoke', {'serial_number': serial})
    # pki/config/crl a auto_rebuild=true : OpenBao ne reconstruit plus la CRL à la
    # révocation. Sans cette rotation, le certificat révoqué resterait accepté par les
    # clients jusqu'à la reconstruction suivante (jusqu'à 72 h).
    try:
        _request('GET', 'pki/crl/rotate')
    except OpenBaoError as e:
        raise OpenBaoError('certificat révoqué, mais CRL non republiée : %s' % e)


def delete_pki_meta(serial):
    """Supprime DÉFINITIVEMENT l'entrée de suivi (toutes versions + métadonnée
    KV v2, y compris la clé privée qu'elle contient) : disparaît de la liste,
    plus jamais lisible ni exportable d'ici. N'efface pas le fait que Vault a
    émis ce certificat — pki/certs le garde en interne (aucune API Vault ne
    permet de purger un serial individuel, seul `pki/tidy` fait un ménage
    global des certs expirés/révoqués) ; révoquer reste une action séparée."""
    if not _SERIAL_RE.match(serial or ''):
        raise OpenBaoError('serial invalide: %r' % serial)
    _request('DELETE', '%s/metadata/pki-meta/%s' % (OPENBAO_MOUNT, serial))


def list_pki_certs():
    """Vue de suivi : croise pki-meta (contexte humain) — la liste des serials
    vient de secret/metadata/pki-meta (list), pas de pki/certs (qui inclut
    aussi les certs émis hors self-service, hors périmètre de ce suivi)."""
    tok = _login()
    url = '%s/v1/%s?list=true' % (OPENBAO_ADDR, OPENBAO_MOUNT + '/metadata/pki-meta')
    req = urllib.request.Request(url, headers={'X-Vault-Token': tok}, method='GET')
    try:
        r = urllib.request.urlopen(req, timeout=5, context=_BAO_CTX)
        serials = json.loads(r.read()).get('data', {}).get('keys', []) or []
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return []
        raise OpenBaoError('list pki-meta -> HTTP %s' % e.code)
    except Exception as e:
        raise OpenBaoError('list pki-meta -> %s' % e)
    out = []
    for serial in serials:
        body = _request('GET', '%s/data/pki-meta/%s' % (OPENBAO_MOUNT, serial))
        meta = (body or {}).get('data', {}).get('data') if body else None
        if not meta:
            continue
        # pki/cert/<serial> porte l'état de révocation (OpenBao en est la source :
        # rien n'est recopié dans pki-meta) et le certificat des entrées émises
        # avant l'ajout du champ 'certificate' à la métadonnée.
        cert = ((_request('GET', 'pki/cert/%s' % serial) or {}).get('data') or {})
        if not meta.get('certificate'):
            meta['certificate'] = cert.get('certificate')
        meta['revoked_at'] = _fmt_ts(cert.get('revocation_time') or None)
        meta['expires_at'] = _fmt_ts(meta.get('expires_at'))
        meta['ca_chain'] = _join_chain(meta.get('ca_chain'))
        meta.pop('private_key', None)  # jamais dans un listing ; cf get_pki_material
        meta['stored'] = bool(meta.pop('files', None))
        out.append(meta)
    return out
