#!/usr/bin/env python3
"""Route certs : page admin Certificats — Let's Encrypt par sous-domaine
(DNS-01 automatisé) et PKI interne OpenBao (self-service).

Admin uniquement. Deux modules OpenBao dédiés (AppRoles moindre privilège,
distinctes de CREDENTIALS_OPENBAO_* qui sert les creds utilisateur) :
  - openbao_certs.py  lecture des certs LE par sous-domaine (écriture réservée
                       à la capability `acme` de l'agent, jamais à credentials-api)
  - openbao_pki.py    émission/révocation/lecture PKI interne

Endpoints :
  GET  /api/certs/letsencrypt                  liste des certs LE par sous-domaine
  POST /api/certs/letsencrypt                  {fqdn} -> émission via l'agent OpenBao
  GET  /api/certs/letsencrypt/<fqdn>/material  cert+clé persistés (relecture a
                                                posteriori, jamais perdus : lego
                                                les écrit tous les deux dans KV)
  GET  /api/certs/letsencrypt/<fqdn>/export/<fmt>  der|p7b|pfx (cf cert_export.py)
  DELETE /api/certs/letsencrypt/<fqdn>         retire l'entrée de suivi (définitif)
  GET  /api/certs/pki                          état CA/rôle + liste des certs émis
  POST /api/certs/pki                          {common_name, alt_names?, ip_sans?, role?, usage}
                                                -> émission (role : internal | infra)
  GET  /api/certs/pki/<serial>/material        cert+clé+chaîne persistés (idem LE)
  GET  /api/certs/pki/<serial>/export/<fmt>    der|p7b|pfx (cf cert_export.py)
  POST /api/certs/pki/<serial>/revoke          révocation (Vault CRL)
  DELETE /api/certs/pki/<serial>               retire l'entrée de suivi (définitif)
  GET  /api/certs/formats                      catalogue des formats + usage
  GET  /api/certs/wildcard                     état du wildcard envoyé (sans matériel)
  POST /api/certs/wildcard/upload-ticket       ticket court (admin), appel petit auth-gardé
  PUT  /api/certs/wildcard/upload              {cert, key, chain?} + X-Upload-Ticket
                                                -> valide, génère les formats non protégés, stocke dans
                                                OpenBao (path bypassé HAProxy, auth par ticket)
  GET  /api/certs/wildcard/material            cert, chaîne, clé en PEM
  GET  /api/certs/wildcard/export/<fmt>        format stocké, ou produit à la demande s'il est protégé
  DELETE /api/certs/wildcard                   supprime le wildcard stocké

Formats (cert_export.FORMATS, un seul catalogue). Wildcard, LE et PKI interne :
les formats non protégés sont générés une fois à l'émission et stockés dans
OpenBao. Les formats protégés (pfx, p12, jks, clé chiffrée) ne sont jamais
stockés : ils sont produits à chaque téléchargement depuis la clé conservée, avec
le mot de passe de l'en-tête X-Export-Password (jamais dans l'URL : elle est
journalisée par HAProxy). Aucun mot de passe à l'émission, donc rien à perdre :
un nouveau téléchargement prend un nouveau mot de passe. Les certificats LE/PKI
émis avant le stockage sont convertis à la demande pour tous les formats.

Chaque échec (pas seulement les succès) est journalisé : ces logs suivent le
même chemin que tous les conteneurs du cœur (log-driver syslog -> rsyslog
local -> forward Loki/Grafana, cf ARCHITECTURE-GENERALE.md) — aucune UI de
logs à construire ici, c'est déjà le système d'observabilité du portail.
"""

import base64
import datetime
import logging
import re

from flask import Blueprint, request, jsonify, Response
import requests as http_requests

from config import ACME_AGENT_URL, ACME_EMAIL, CERT_THRESHOLDS
from auth import verify_user_header, _require_admin, sign_upload_ticket, verify_upload_ticket, UPLOAD_TICKET_TTL
import openbao_certs
import openbao_pki
import cert_export
import cert_inventory

logger = logging.getLogger(__name__)

certs_bp = Blueprint('certs', __name__)

_FQDN_RE = re.compile(r'^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$')
_SERIAL_RE = re.compile(r'^[0-9a-fA-F:-]{8,128}$')


def _safe_name(name):
    return re.sub(r'[^A-Za-z0-9._-]', '_', (name or 'certificate').replace('*', 'wildcard'))


def _download(fmt, raw, filename_base):
    spec = cert_export.FORMATS_BY_ID[fmt]
    return Response(raw, mimetype=spec['mime'], headers={
        'Content-Disposition': 'attachment; filename="%s.%s"' % (_safe_name(filename_base), spec['ext'])})


def _export_response(fmt, cert, key, chain, filename_base):
    """Convertit à la demande (LE, PKI interne) vers un format du catalogue."""
    if fmt not in cert_export.FORMATS_BY_ID:
        return jsonify({'error': 'format invalide (%s)' % ', '.join(cert_export.FORMATS_BY_ID)}), 400
    password = request.headers.get('X-Export-Password') or None
    if fmt in cert_export.PROTECTED and not password:
        # Jamais d'archive contenant la clé sans protection.
        return jsonify({'error': 'X-Export-Password requis pour le format %s' % fmt}), 400
    try:
        raw = cert_export.render(fmt, cert, key, chain, password, _safe_name(filename_base))
    except LookupError as e:
        return jsonify({'error': str(e)}), 404
    except ValueError as e:
        return jsonify({'error': 'conversion %s impossible : %s' % (fmt, e)}), 422
    except Exception as e:
        logger.error("Export %s de %s échoué : %s", fmt, filename_base, e)
        return jsonify({'error': 'conversion %s impossible : %s' % (fmt, e)}), 500
    return _download(fmt, raw, filename_base)


def _acme_broker(fqdn):
    """Appel à l'agent OpenBao (capability acme). Auth = allowlist IP, comme
    _broker() dans bastion.py. Retourne (status_code, data) ou None si non
    configuré."""
    if not ACME_AGENT_URL:
        return None
    url = ACME_AGENT_URL.rstrip('/') + '/api/vms/self/agent/acme/subdomains'
    r = http_requests.request('POST', url, json={'fqdn': fqdn}, timeout=180)
    try:
        body = r.json()
    except ValueError:
        return r.status_code, {'raw': r.text}
    if r.ok and isinstance(body, dict) and 'data' in body:
        return r.status_code, body['data']
    return r.status_code, body


@certs_bp.route('/api/certs/letsencrypt', methods=['GET'])
@verify_user_header
def letsencrypt_list():
    deny = _require_admin()
    if deny:
        return deny
    try:
        return jsonify({'email': ACME_EMAIL, 'certs': openbao_certs.list_subdomain_certs()})
    except openbao_certs.OpenBaoError as e:
        logger.error("Liste certs LE illisible : %s", e)
        return jsonify({'error': str(e)}), 503


@certs_bp.route('/api/certs/letsencrypt', methods=['POST'])
@verify_user_header
def letsencrypt_issue():
    deny = _require_admin()
    if deny:
        return deny
    body = request.get_json(silent=True) or {}
    fqdn = str(body.get('fqdn', '')).strip().lower()
    who = getattr(request, 'username', '?')
    if not _FQDN_RE.match(fqdn):
        return jsonify({'error': 'fqdn invalide'}), 400
    res = _acme_broker(fqdn)
    if res is None:
        logger.error("Émission LE %s par %s : capability acme non configurée", fqdn, who)
        return jsonify({'error': 'Capability acme non configurée (ACME_AGENT_URL)'}), 503
    code, data = res
    if code >= 400:
        logger.error("Émission LE %s par %s échouée (HTTP %s) : %s", fqdn, who, code, data)
        return jsonify(data), code
    # Formats non protégés du catalogue, générés une fois.
    try:
        rec = openbao_certs.get_subdomain_cert(fqdn)
        if not rec:
            raise openbao_certs.OpenBaoError('certificat introuvable dans OpenBao après émission')
        files = cert_export.build_files({'cert': rec.get('cert'), 'key': rec.get('key'), 'chain': None,
                                         'fqdn': fqdn})
        openbao_certs.put_subdomain_files(fqdn, files)
    except (openbao_certs.OpenBaoError, ValueError) as e:
        logger.error("Formats LE %s par %s non enregistrés : %s", fqdn, who, e)
        return jsonify({'error': "certificat émis, mais formats non enregistrés : %s" % e}), 502
    logger.info("Certificat LE émis pour %s par %s", fqdn, who)
    return jsonify(data), code


@certs_bp.route('/api/certs/letsencrypt/<fqdn>/material', methods=['GET'])
@verify_user_header
def letsencrypt_material(fqdn):
    """Cert + clé tels qu'écrits par lego (jamais perdus, contrairement à la
    PKI interne dont Vault ne restitue la clé qu'une fois) : relecture à
    volonté après l'émission, plus besoin de tout copier dans la fenêtre
    d'affichage initiale."""
    deny = _require_admin()
    if deny:
        return deny
    try:
        data = openbao_certs.get_subdomain_cert(fqdn)
        stored = bool(data) and openbao_certs.get_subdomain_file(fqdn, 'pem') is not None
    except openbao_certs.OpenBaoError as e:
        logger.error("Relecture matériel LE %s illisible : %s", fqdn, e)
        return jsonify({'error': str(e)}), 503
    if not data:
        return jsonify({'error': 'aucun certificat pour ce fqdn'}), 404
    return jsonify({
        'fqdn': data.get('fqdn', fqdn),
        'cert': data.get('cert'),
        'key': data.get('key'),
        'issued_at': data.get('issued_at'),
        'expires_at': data.get('expires_at'),
        'stored': stored,
    })


@certs_bp.route('/api/certs/letsencrypt/<fqdn>/export/<fmt>', methods=['GET'])
@verify_user_header
def letsencrypt_export(fqdn, fmt):
    deny = _require_admin()
    if deny:
        return deny
    if fmt not in cert_export.FORMATS_BY_ID:
        return jsonify({'error': 'format invalide (%s)' % ', '.join(cert_export.FORMATS_BY_ID)}), 400
    try:
        data = openbao_certs.get_subdomain_cert(fqdn)
        raw = openbao_certs.get_subdomain_file(fqdn, fmt) if data else None
    except openbao_certs.OpenBaoError as e:
        logger.error("Export LE %s illisible : %s", fqdn, e)
        return jsonify({'error': str(e)}), 503
    if not data:
        return jsonify({'error': 'aucun certificat pour ce fqdn'}), 404
    if raw is not None and fmt not in cert_export.PROTECTED:
        return _download(fmt, raw, fqdn)
    return _export_response(fmt, data.get('cert'), data.get('key'), None, fqdn)


@certs_bp.route('/api/certs/letsencrypt/<fqdn>', methods=['DELETE'])
@verify_user_header
def letsencrypt_delete(fqdn):
    """Retire définitivement l'entrée de suivi (KV, toutes versions). N'annule
    pas l'émission ACME elle-même (hors de portée d'OpenBao) : une nouvelle
    demande sur le même fqdn recréera simplement une entrée neuve."""
    deny = _require_admin()
    if deny:
        return deny
    who = getattr(request, 'username', '?')
    if not _FQDN_RE.match(fqdn or ''):
        return jsonify({'error': 'fqdn invalide'}), 400
    try:
        openbao_certs.delete_subdomain_cert(fqdn)
    except openbao_certs.OpenBaoError as e:
        logger.error("Suppression LE %s par %s échouée : %s", fqdn, who, e)
        return jsonify({'error': str(e)}), 502
    logger.info("Suivi LE %s supprimé par %s", fqdn, who)
    return jsonify({'deleted': True, 'fqdn': fqdn})


@certs_bp.route('/api/certs/pki', methods=['GET'])
@verify_user_header
def pki_list():
    deny = _require_admin()
    if deny:
        return deny
    try:
        return jsonify({'status': openbao_pki.pki_status(), 'certs': openbao_pki.list_pki_certs()})
    except openbao_pki.OpenBaoError as e:
        logger.error("Liste PKI interne illisible : %s", e)
        return jsonify({'error': str(e)}), 503


@certs_bp.route('/api/certs/pki', methods=['POST'])
@verify_user_header
def pki_issue():
    deny = _require_admin()
    if deny:
        return deny
    body = request.get_json(silent=True) or {}
    common_name = str(body.get('common_name', '')).strip().lower()
    usage = str(body.get('usage', '')).strip()
    role = str(body.get('role', '')).strip() or None
    alt_names, ip_sans = body.get('alt_names') or [], body.get('ip_sans') or []
    who = getattr(request, 'username', '?')
    if not common_name:
        return jsonify({'error': 'common_name requis'}), 400
    if not isinstance(alt_names, list) or not isinstance(ip_sans, list):
        return jsonify({'error': 'alt_names et ip_sans : listes attendues'}), 400
    alt_names = list(dict.fromkeys(str(n).strip().lower() for n in alt_names if str(n).strip()))
    ip_sans = list(dict.fromkeys(str(i).strip() for i in ip_sans if str(i).strip()))
    try:
        result = openbao_pki.pki_issue(common_name, usage, who, alt_names, ip_sans, role)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except openbao_pki.OpenBaoError as e:
        logger.error("Émission PKI interne %s par %s échouée : %s", common_name, who, e)
        return jsonify({'error': str(e)}), 502
    logger.info("Certificat PKI interne émis pour %s (rôle=%s, SAN=%s, IP=%s, usage=%s, serial=%s) par %s",
                common_name, result.get('role'), ','.join(alt_names) or '-', ','.join(ip_sans) or '-',
                usage or '-', result.get('serial_number'), who)
    return jsonify(result), 201


@certs_bp.route('/api/certs/pki/<serial>/material', methods=['GET'])
@verify_user_header
def pki_material(serial):
    """Cert + clé + chaîne persistés (symétrique de letsencrypt_material) :
    depuis le 2026-09-23, OpenBao garde la clé au même titre qu'un credential
    utilisateur — plus de restriction one-shot Vault natif côté suivi."""
    deny = _require_admin()
    if deny:
        return deny
    if not _SERIAL_RE.match(serial or ''):
        return jsonify({'error': 'serial invalide'}), 400
    try:
        data = openbao_pki.get_pki_material(serial)
    except openbao_pki.OpenBaoError as e:
        logger.error("Relecture matériel PKI %s illisible : %s", serial, e)
        return jsonify({'error': str(e)}), 503
    if not data:
        return jsonify({'error': 'aucun certificat pour ce serial'}), 404
    data['stored'] = bool(data.pop('files', None))
    return jsonify(data)


@certs_bp.route('/api/certs/pki/<serial>/export/<fmt>', methods=['GET'])
@verify_user_header
def pki_export(serial, fmt):
    deny = _require_admin()
    if deny:
        return deny
    if not _SERIAL_RE.match(serial or ''):
        return jsonify({'error': 'serial invalide'}), 400
    if fmt not in cert_export.FORMATS_BY_ID:
        return jsonify({'error': 'format invalide (%s)' % ', '.join(cert_export.FORMATS_BY_ID)}), 400
    try:
        data = openbao_pki.get_pki_material(serial)
    except openbao_pki.OpenBaoError as e:
        logger.error("Export PKI %s illisible : %s", serial, e)
        return jsonify({'error': str(e)}), 503
    if not data:
        return jsonify({'error': 'aucun certificat pour ce serial'}), 404
    b64 = (data.get('files') or {}).get(fmt)
    if b64 and fmt not in cert_export.PROTECTED:
        return _download(fmt, base64.b64decode(b64), data.get('common_name') or serial)
    return _export_response(fmt, data.get('certificate'), data.get('private_key'), data.get('ca_chain'),
                             (data.get('common_name') or serial))


@certs_bp.route('/api/certs/pki/<serial>/revoke', methods=['POST'])
@verify_user_header
def pki_revoke(serial):
    deny = _require_admin()
    if deny:
        return deny
    who = getattr(request, 'username', '?')
    if not _SERIAL_RE.match(serial or ''):
        return jsonify({'error': 'serial invalide'}), 400
    try:
        openbao_pki.revoke_pki_cert(serial)
    except openbao_pki.OpenBaoError as e:
        logger.error("Révocation PKI interne %s par %s échouée : %s", serial, who, e)
        return jsonify({'error': str(e)}), 502
    logger.info("Certificat PKI interne %s révoqué par %s", serial, who)
    return jsonify({'revoked': True, 'serial_number': serial})


@certs_bp.route('/api/certs/pki/<serial>', methods=['DELETE'])
@verify_user_header
def pki_delete(serial):
    """Retire définitivement l'entrée de suivi (KV, toutes versions, y compris
    la clé privée qu'elle contient). N'annule pas l'émission côté Vault
    (pki/certs le garde en interne, aucune API de purge par serial) — action
    distincte de la révocation, à faire en plus si le certificat est encore
    utilisable ailleurs."""
    deny = _require_admin()
    if deny:
        return deny
    who = getattr(request, 'username', '?')
    if not _SERIAL_RE.match(serial or ''):
        return jsonify({'error': 'serial invalide'}), 400
    try:
        openbao_pki.delete_pki_meta(serial)
    except openbao_pki.OpenBaoError as e:
        logger.error("Suppression PKI %s par %s échouée : %s", serial, who, e)
        return jsonify({'error': str(e)}), 502
    logger.info("Suivi PKI %s supprimé par %s", serial, who)
    return jsonify({'deleted': True, 'serial_number': serial})


@certs_bp.route('/api/certs/formats', methods=['GET'])
@verify_user_header
def formats_list():
    deny = _require_admin()
    if deny:
        return deny
    return jsonify({'formats': [{k: f[k] for k in ('id', 'ext', 'label', 'usage', 'has_key', 'password')}
                                for f in cert_export.FORMATS]})


_WILDCARD_META = ('fqdn', 'sans', 'subject', 'issuer', 'issued_at', 'expires_at',
                  'serial_number', 'sha256', 'chain_length', 'uploaded_by', 'uploaded_at')
_WILDCARD_MAX = 64 * 1024


def _wildcard_summary(rec):
    out = {k: rec.get(k) for k in _WILDCARD_META}
    out['present'] = True
    # Formats protégés : produits au téléchargement, donc toujours disponibles.
    out['formats'] = sorted(set(rec.get('files') or {}) | cert_export.PROTECTED)
    return out


@certs_bp.route('/api/certs/wildcard', methods=['GET'])
@verify_user_header
def wildcard_get():
    deny = _require_admin()
    if deny:
        return deny
    try:
        rec = openbao_certs.get_wildcard()
    except openbao_certs.OpenBaoError as e:
        logger.error("Wildcard illisible : %s", e)
        return jsonify({'error': str(e)}), 503
    return jsonify(_wildcard_summary(rec) if rec else {'present': False})


_WILDCARD_TICKET = 'wildcard-upload'


@certs_bp.route('/api/certs/wildcard/upload-ticket', methods=['POST'])
@verify_user_header
def wildcard_upload_ticket():
    """Ticket court (admin) pour l'envoi du wildcard. Petit appel, passe par
    l'auth-request ; l'envoi lui-même (PEM + clé + chaîne, plus de ~13 Kio avec
    les en-têtes) est bypassé côté HAProxy et authentifié par ce ticket."""
    deny = _require_admin()
    if deny:
        return deny
    return jsonify({'ticket': sign_upload_ticket(_WILDCARD_TICKET, request.username),
                    'expiresIn': UPLOAD_TICKET_TTL})


@certs_bp.route('/api/certs/wildcard/upload', methods=['PUT'])
def wildcard_put():
    """Valide (clé ↔ certificat, chaîne, SAN wildcard, non expiré), génère
    les formats non protégés puis remplace le wildcard stocké. Rien n'est écrit si la
    validation échoue.

    AUTH PAR TICKET, PAS PAR HEADER OAUTH2 : path bypassé côté HAProxy (gros
    corps). L'identité vient du ticket HMAC signé (X-Upload-Ticket), émis par
    /upload-ticket à un admin. Sans ticket valide -> 401."""
    who = verify_upload_ticket(_WILDCARD_TICKET, request.headers.get('X-Upload-Ticket', ''))
    if not who:
        return jsonify({'error': "ticket d'envoi invalide ou expiré"}), 401
    body = request.get_json(silent=True) or {}
    cert, key = body.get('cert'), body.get('key')
    chain = body.get('chain') or ''
    key_password = body.get('key_password') or None
    if not all(isinstance(v, str) and v.strip() for v in (cert, key)):
        return jsonify({'error': 'cert et key requis'}), 400
    if not isinstance(chain, str) or not (key_password is None or isinstance(key_password, str)) or any(len(v) > _WILDCARD_MAX for v in (cert, key, chain)):
        return jsonify({'error': 'PEM trop volumineux'}), 400
    try:
        parsed = cert_export.parse_bundle(cert, key, chain, key_password)
        files = cert_export.build_files(parsed)
    except ValueError as e:
        logger.error("Wildcard refusé pour %s : %s", who, e)
        return jsonify({'error': str(e)}), 422
    now = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    meta = {k: parsed[k] for k in _WILDCARD_META if k in parsed}
    try:
        openbao_certs.put_wildcard(meta, files, who, now)
    except openbao_certs.OpenBaoError as e:
        logger.error("Écriture wildcard par %s échouée : %s", who, e)
        return jsonify({'error': str(e)}), 502
    logger.info("Wildcard %s enregistré par %s (serial=%s, expire=%s)",
                parsed['fqdn'], who, parsed['serial_number'], parsed['expires_at'])
    return jsonify(_wildcard_summary(dict(meta, uploaded_by=who, uploaded_at=now, files=files))), 201


@certs_bp.route('/api/certs/wildcard/material', methods=['GET'])
@verify_user_header
def wildcard_material():
    deny = _require_admin()
    if deny:
        return deny
    try:
        rec = openbao_certs.get_wildcard()
        files = {f: openbao_certs.get_wildcard_file(f) for f in ('pem', 'chain', 'key')} if rec else {}
    except openbao_certs.OpenBaoError as e:
        logger.error("Relecture wildcard illisible : %s", e)
        return jsonify({'error': str(e)}), 503
    if not rec:
        return jsonify({'error': 'aucun wildcard enregistré'}), 404
    dec = lambda b: b.decode() if b else ''
    return jsonify(dict(_wildcard_summary(rec), cert=dec(files['pem']), chain=dec(files['chain']),
                        key=dec(files['key'])))


@certs_bp.route('/api/certs/wildcard/export/<fmt>', methods=['GET'])
@verify_user_header
def wildcard_export(fmt):
    deny = _require_admin()
    if deny:
        return deny
    if fmt not in cert_export.FORMATS_BY_ID:
        return jsonify({'error': 'format invalide (%s)' % ', '.join(cert_export.FORMATS_BY_ID)}), 400
    protected = fmt in cert_export.PROTECTED
    try:
        rec = openbao_certs.get_wildcard()
        if rec and protected:
            pem = {f: openbao_certs.get_wildcard_file(f) for f in ('pem', 'chain', 'key')}
        raw = openbao_certs.get_wildcard_file(fmt) if rec and not protected else None
    except openbao_certs.OpenBaoError as e:
        logger.error("Export wildcard %s illisible : %s", fmt, e)
        return jsonify({'error': str(e)}), 503
    if not rec:
        return jsonify({'error': 'aucun wildcard enregistré'}), 404
    if protected:
        logger.info("Wildcard exporté en %s par %s", fmt, getattr(request, 'username', '?'))
        dec = lambda b: b.decode() if b else None
        return _export_response(fmt, dec(pem['pem']), dec(pem['key']), dec(pem['chain']), rec.get('fqdn'))
    if raw is None:
        return jsonify({'error': 'format absent du wildcard stocké'}), 404
    logger.info("Wildcard exporté en %s par %s", fmt, getattr(request, 'username', '?'))
    return _download(fmt, raw, rec.get('fqdn'))


@certs_bp.route('/api/certs/wildcard', methods=['DELETE'])
@verify_user_header
def wildcard_delete():
    """Supprime le wildcard stocké (toutes versions, clé comprise). Sans effet
    sur secret/certs/wildcard (celui qu'Ansible déploie)."""
    deny = _require_admin()
    if deny:
        return deny
    who = getattr(request, 'username', '?')
    try:
        openbao_certs.delete_wildcard()
    except openbao_certs.OpenBaoError as e:
        logger.error("Suppression wildcard par %s échouée : %s", who, e)
        return jsonify({'error': str(e)}), 502
    logger.info("Wildcard supprimé par %s", who)
    return jsonify({'deleted': True})


def _inventory_sources():
    """(nom, renewal, fournisseur de PEM) des filières lisibles dans OpenBao."""
    def wildcard():
        pem = openbao_certs.get_wildcard_file('pem')
        return [pem] if pem else []

    def letsencrypt():
        return [c for c in (openbao_certs.get_subdomain_cert(f) for f in openbao_certs.list_subdomain_fqdns()) if c]

    def pki():
        return openbao_pki.list_pki_certs()

    return [('sectigo', 'manual', wildcard, None),
            ('letsencrypt', 'on-demand', letsencrypt, 'cert'),
            ('openbao-pki', 'on-demand', pki, 'certificate')]


@certs_bp.route('/api/certs/inventory', methods=['GET'])
@verify_user_header
def certs_inventory():
    deny = _require_admin()
    if deny:
        return deny
    try:
        thresholds = {k: int(v) for k, v in CERT_THRESHOLDS.items()}
    except ValueError:
        return jsonify({'error': 'seuils CERT_*_DAYS absents ou invalides'}), 503
    items, sources = [], []
    for source, renewal, fetch, pem_key in _inventory_sources():
        try:
            for rec in fetch():
                pem = rec if pem_key is None else rec.get(pem_key)
                if pem:
                    items.append(cert_inventory.item(pem, source, renewal, {'kind': 'openbao-kv', 'host': 'openbao'}, thresholds,
                                                     revoked_at=rec.get('revoked_at') if isinstance(rec, dict) else None))
            sources.append({'name': source, 'ok': True})
        except (openbao_certs.OpenBaoError, openbao_pki.OpenBaoError, ValueError) as e:
            logger.error("Inventaire certs, source %s : %s", source, e)
            sources.append({'name': source, 'ok': False, 'error': str(e)[:200]})
    items.sort(key=lambda i: i['days_left'])
    return jsonify({'generated_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    'thresholds': thresholds, 'items': items, 'sources': sources})
