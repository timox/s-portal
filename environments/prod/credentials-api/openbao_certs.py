#!/usr/bin/env python3
"""openbao_certs — lecture des certificats Let's Encrypt émis PAR SOUS-DOMAINE.

Distinct du wildcard (secret/certs/wildcard, lu par pomeguac_certs/Ansible) :
ici, un certificat par fqdn, écrit par la capability `acme` de l'agent unifié
(environments/prod/agent/agent.py, via issue-letsencrypt-subdomain.sh) sous
secret/data/certs/subdomains/<fqdn>.

AppRole DÉDIÉE 'certs-subdomains-reader' (policy du même nom) — même mécanique
qu'openbao_store.py (AppRole -> token court caché), mais volontairement un
module SÉPARÉ : cette AppRole ne doit jamais pouvoir créer ni modifier un
certificat (ça reste le monopole de la capability `acme` de l'agent), et
openbao_store.py est scopé aux credentials utilisateur (secret/users/*), pas
aux certificats. Exception étroite et explicite (2026-10-06) : le wildcard envoyé
depuis la page admin (secret/certs/wildcard-upload, distinct de
secret/certs/wildcard lu par Ansible) est écrit ici. Autre exception
(2026-09-23) : delete, pour
retirer définitivement une entrée de suivi (tests, erreurs de frappe) — sans
effet sur l'historique d'émission ACME lui-même, qui n'appartient pas à
OpenBao. Aucun FALLBACK : si OpenBao est indisponible, les opérations lèvent
OpenBaoError.
"""

import base64
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request

OPENBAO_ADDR = os.environ.get('OPENBAO_ADDR', '').rstrip('/')
OPENBAO_ROLE_ID = os.environ.get('OPENBAO_CERTS_ROLE_ID', '')
OPENBAO_SECRET_ID = os.environ.get('OPENBAO_CERTS_SECRET_ID', '')
OPENBAO_MOUNT = os.environ.get('OPENBAO_MOUNT', 'secret')

_BAO_CTX = ssl.create_default_context()
_BAO_CTX.check_hostname = False
_BAO_CTX.verify_mode = ssl.CERT_NONE

_token = {'value': None, 'exp': 0.0}

_FQDN_RE = re.compile(r'^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$')


class OpenBaoError(RuntimeError):
    """Le coffre est indisponible ou refuse l'opération. Jamais silencieux."""


def is_configured():
    return bool(OPENBAO_ADDR and OPENBAO_ROLE_ID and OPENBAO_SECRET_ID)


def _login():
    now = time.time()
    if _token['value'] and now < _token['exp']:
        return _token['value']
    if not is_configured():
        raise OpenBaoError('openbao_certs_not_configured (OPENBAO_ADDR/OPENBAO_CERTS_ROLE_ID/OPENBAO_CERTS_SECRET_ID)')
    body = json.dumps({'role_id': OPENBAO_ROLE_ID, 'secret_id': OPENBAO_SECRET_ID}).encode()
    req = urllib.request.Request(OPENBAO_ADDR + '/v1/auth/approle/login', data=body,
                                 headers={'Content-Type': 'application/json'})
    try:
        auth = json.loads(urllib.request.urlopen(req, timeout=5, context=_BAO_CTX).read()).get('auth', {})
    except Exception as e:
        raise OpenBaoError('login AppRole (certs-subdomains-reader) échoué: %s' % e)
    tok, ttl = auth.get('client_token'), auth.get('lease_duration', 300)
    if not tok:
        raise OpenBaoError('login AppRole (certs-subdomains-reader): pas de client_token')
    _token['value'], _token['exp'] = tok, now + max(30, ttl - 15)
    return tok


def _get(sub):
    tok = _login()
    url = '%s/v1/%s/%s' % (OPENBAO_ADDR, OPENBAO_MOUNT, sub)
    req = urllib.request.Request(url, headers={'X-Vault-Token': tok}, method='GET')
    try:
        r = urllib.request.urlopen(req, timeout=5, context=_BAO_CTX)
        raw = r.read()
        return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise OpenBaoError('GET %s -> HTTP %s' % (sub, e.code))
    except Exception as e:
        raise OpenBaoError('GET %s -> %s' % (sub, e))


def _send(method, sub, payload=None):
    """Écriture/suppression KV. 404 = déjà absent, sans erreur."""
    tok = _login()
    url = '%s/v1/%s/%s' % (OPENBAO_ADDR, OPENBAO_MOUNT, sub)
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        'X-Vault-Token': tok, 'Content-Type': 'application/json'})
    try:
        urllib.request.urlopen(req, timeout=5, context=_BAO_CTX)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return
        raise OpenBaoError('%s %s -> HTTP %s' % (method, sub, e.code))
    except Exception as e:
        raise OpenBaoError('%s %s -> %s' % (method, sub, e))


def list_subdomain_fqdns():
    """Liste les fqdn ayant un certificat (metadata list). [] si aucun."""
    tok = _login()
    url = '%s/v1/%s?list=true' % (OPENBAO_ADDR, OPENBAO_MOUNT + '/metadata/certs/subdomains')
    req = urllib.request.Request(url, headers={'X-Vault-Token': tok}, method='GET')
    try:
        r = urllib.request.urlopen(req, timeout=5, context=_BAO_CTX)
        return json.loads(r.read()).get('data', {}).get('keys', []) or []
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return []
        raise OpenBaoError('list certs/subdomains -> HTTP %s' % e.code)
    except Exception as e:
        raise OpenBaoError('list certs/subdomains -> %s' % e)


def get_subdomain_cert(fqdn):
    """Métadonnées + matériel du certificat d'un fqdn, ou None si absent.

    Ne renvoie PAS la clé privée dans la vue de suivi (l'admin l'a déjà reçue
    à l'émission) : seuls fqdn/issued_at/expires_at sont exposés par la route
    qui appelle cette fonction — cf routes/certs.py."""
    if not _FQDN_RE.match(fqdn or ''):
        raise OpenBaoError('fqdn invalide: %r' % fqdn)
    body = _get('data/certs/subdomains/%s' % fqdn)
    if not body:
        return None
    return (body.get('data') or {}).get('data') or None


# Formats du catalogue d'un certificat LE, générés à l'émission avec le mot de
# passe saisi alors. Chemin SÉPARÉ de certs/subdomains/<fqdn> : l'enregistrement
# de lego (écrit par l'agent) n'est jamais réécrit par credentials-api.
_SUBDOMAIN_FILES = 'certs/subdomains-files'


def put_subdomain_files(fqdn, files):
    """Stocke {id de format: octets} pour ce fqdn (remplace l'existant)."""
    if not _FQDN_RE.match(fqdn or ''):
        raise OpenBaoError('fqdn invalide: %r' % fqdn)
    _send('POST', 'data/%s/%s' % (_SUBDOMAIN_FILES, fqdn),
          {'data': {'files': {k: base64.b64encode(v).decode() for k, v in files.items()}}})


def get_subdomain_file(fqdn, fmt):
    """Octets d'un format stocké, ou None (certificat émis avant ce stockage)."""
    if not _FQDN_RE.match(fqdn or ''):
        raise OpenBaoError('fqdn invalide: %r' % fqdn)
    body = _get('data/%s/%s' % (_SUBDOMAIN_FILES, fqdn))
    b64 = ((((body or {}).get('data') or {}).get('data') or {}).get('files') or {}).get(fmt)
    return base64.b64decode(b64) if b64 else None


def delete_subdomain_cert(fqdn):
    """Supprime DÉFINITIVEMENT l'entrée de suivi (toutes versions + métadonnée
    KV v2) : disparaît de la liste, plus jamais lisible ni exportable d'ici.
    N'efface pas le fait que Let's Encrypt a émis ce certificat (hors de portée
    d'OpenBao) ; une nouvelle émission créera simplement une entrée neuve."""
    if not _FQDN_RE.match(fqdn or ''):
        raise OpenBaoError('fqdn invalide: %r' % fqdn)
    _send('DELETE', 'metadata/certs/subdomains/%s' % fqdn)
    _send('DELETE', 'metadata/%s/%s' % (_SUBDOMAIN_FILES, fqdn))


def list_subdomain_certs():
    """Vue de suivi complète : [{fqdn, issued_at, expires_at}, ...]."""
    out = []
    for fqdn in list_subdomain_fqdns():
        data = get_subdomain_cert(fqdn)
        if data:
            out.append({
                'fqdn': data.get('fqdn', fqdn),
                'issued_at': data.get('issued_at'),
                'expires_at': data.get('expires_at'),
            })
    return out


# --- Wildcard envoyé depuis le portail --------------------------------------
# Un enregistrement unique : métadonnées lues dans le certificat + `files`
# {id de format: base64}, générés une fois à l'envoi (cert_export.build_files).

_WILDCARD = 'certs/wildcard-upload'


def get_wildcard():
    """Enregistrement du wildcard (métadonnées + files base64), ou None."""
    body = _get('data/' + _WILDCARD)
    return ((body or {}).get('data') or {}).get('data') or None


def get_wildcard_file(fmt):
    """Octets d'un format stocké, ou None si wildcard ou format absent."""
    rec = get_wildcard()
    b64 = ((rec or {}).get('files') or {}).get(fmt)
    return base64.b64decode(b64) if b64 else None


def put_wildcard(meta, files, uploaded_by, uploaded_at):
    """Remplace le wildcard : meta (parse_bundle, sans le matériel PEM) et
    files {id: octets}."""
    record = dict(meta, uploaded_by=uploaded_by, uploaded_at=uploaded_at,
                  files={k: base64.b64encode(v).decode() for k, v in files.items()})
    _send('POST', 'data/' + _WILDCARD, {'data': record})


def delete_wildcard():
    """Supprime définitivement le wildcard stocké (toutes versions)."""
    _send('DELETE', 'metadata/' + _WILDCARD)
