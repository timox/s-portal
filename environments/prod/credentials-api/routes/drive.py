#!/usr/bin/env python3
"""Vue utilisateur du drive Guacamole personnel.

L'utilisateur consulte / télécharge / supprime SES PROPRES fichiers du lecteur
réseau RDP (dossier /data/guacamole/drive/<username>/ sur l'hôte Guacamole).
L'isolation est garantie côté serveur : le username transmis à l'agent guac est
TOUJOURS `request.username` (oauth2-proxy), jamais une valeur fournie par le
client. L'agent guac re-valide le containment (anti path-traversal).

Routes (relayées par HAProxy sous /api/agent/credential/...) :
  GET    /api/drive/files          -> liste des fichiers du drive de l'utilisateur
  GET    /api/drive/file?path=...  -> téléchargement d'un fichier (stream)
  DELETE /api/drive/file?path=...  -> suppression d'un fichier
  POST   .../drives/file/transfer?path=... -> déplacement vers Fichiers
"""
import logging
import urllib.parse

import requests as http_requests
from flask import Blueprint, request, jsonify, Response, stream_with_context

from auth import verify_user_header, sign_upload_ticket, verify_upload_ticket, UPLOAD_TICKET_TTL
from config import (GUAC_AGENT_URL, GUAC_AGENT_TOKEN, DRIVE_MAX_UPLOAD_BYTES,
                    FICHIERS_URL, FICHIERS_HOSTNAME)

logger = logging.getLogger(__name__)


def _fichiers_ready():
    """Fichiers déployé : FICHIERS_URL et FICHIERS_HOSTNAME ne sont rendus dans le
    .env que si pomeguac_deploy_drive vaut true dans l'inventaire."""
    return bool(FICHIERS_URL and FICHIERS_HOSTNAME)

drive_bp = Blueprint('drive', __name__)

# Upload BYPASSÉ côté HAProxy (bufsize 16K casse les bodies > ~13 KiB) : auth par ticket
# HMAC court (auth.sign_upload_ticket), obtenu via un appel AUTH-GARDÉ. Sans ticket -> 401.
_TICKET_PURPOSE = 'drive-upload'
# Plafond de taille (garde-fou anti-abus) ; l'agent guac le re-vérifie aussi.
_UPLOAD_MAX_BYTES = 524288000  # 500 Mo


def _agent_ready():
    return bool(GUAC_AGENT_URL and GUAC_AGENT_TOKEN)


# Transport partage avec le provisionnement (guac_agent.py) : un seul endroit
# construit l'URL et pose le jeton de l'agent.
from guac_agent import agent_url as _agent_url, agent_headers as _headers  # noqa: E402


def _user_seg():
    """Segment d'URL = username courant, encodé. Source = oauth2-proxy."""
    return urllib.parse.quote(request.username, safe='')


def _scan_verdicts():
    """Map best-effort {path_relatif: {verdict, scanned_at}} pour l'utilisateur
    courant, depuis filetransfer_scan_log (sas antivirus). Tolérant aux erreurs :
    en cas de souci, on renvoie {} (la liste de fichiers reste fonctionnelle)."""
    out = {}
    try:
        from db import get_db_connection, get_all_db_sources
        for src in get_all_db_sources():
            conn = None
            try:
                conn = get_db_connection(src['db_info'])
                cur = conn.cursor()
                cur.execute("""
                    SELECT EXISTS (
                        SELECT 1 FROM information_schema.tables
                        WHERE table_name = 'filetransfer_scan_log'
                    ) AS present
                """)
                if not cur.fetchone()['present']:
                    continue
                cur.execute("""
                    SELECT DISTINCT ON (file_name) file_name, verdict, scanned_at
                    FROM filetransfer_scan_log
                    WHERE username = %s
                    ORDER BY file_name, scanned_at DESC
                """, (request.username,))
                for row in cur.fetchall():
                    out[row['file_name']] = {
                        'verdict': row['verdict'],
                        'scannedAt': row['scanned_at'].isoformat() if row['scanned_at'] else None,
                    }
            finally:
                if conn:
                    conn.close()
    except Exception:
        logger.warning("drive: enrichissement scan indisponible", exc_info=True)
    return out


@drive_bp.route('/api/applications/guacamole-web/drives/files', methods=['GET'])
@verify_user_header
def my_drive_files():
    """Liste les fichiers du drive de l'utilisateur courant (+ verdict de scan)."""
    if not _agent_ready():
        return jsonify({'error': 'service drive non configuré'}), 503
    try:
        r = http_requests.get(_agent_url('/drives/%s/files' % _user_seg()),
                              headers=_headers(), timeout=30)
    except Exception:
        logger.warning("drive: agent injoignable")
        return jsonify({'error': 'agent drive injoignable'}), 502
    if r.status_code == 404:
        # Pas encore de dossier drive pour cet utilisateur = drive vide.
        return jsonify({'files': [], 'count': 0, 'total_bytes': 0,
                        'maxUploadBytes': DRIVE_MAX_UPLOAD_BYTES,
                        'transferToFichiers': _fichiers_ready()})
    try:
        data = r.json()
    except ValueError:
        return jsonify({'error': 'réponse agent invalide'}), 502
    if not r.ok:
        return jsonify(data), r.status_code
    verdicts = _scan_verdicts()
    for f in data.get('files', []):
        v = verdicts.get(f.get('path')) or verdicts.get(f.get('name'))
        if v:
            f['scan'] = v
    # Limite d'upload exposee au front : il rejette les fichiers trop gros AVANT
    # de les envoyer (message clair, pas de reset opaque de connexion).
    data['maxUploadBytes'] = DRIVE_MAX_UPLOAD_BYTES
    # Fichiers non déployé (pomeguac_deploy_drive: false) : le front masque le
    # bouton « Transférer vers Fichiers ».
    data['transferToFichiers'] = _fichiers_ready()
    return jsonify(data)


@drive_bp.route('/api/applications/guacamole-web/drives/file', methods=['GET'])
@verify_user_header
def my_drive_download():
    """Télécharge un fichier du drive de l'utilisateur (stream, attachment)."""
    if not _agent_ready():
        return jsonify({'error': 'service drive non configuré'}), 503
    rel = request.args.get('path', '')
    if not rel:
        return jsonify({'error': 'paramètre path requis'}), 400
    try:
        up = http_requests.get(_agent_url('/drives/%s/file' % _user_seg()),
                               headers=_headers(), params={'path': rel},
                               stream=True, timeout=120)
    except Exception:
        return jsonify({'error': 'agent drive injoignable'}), 502
    if up.status_code != 200:
        try:
            return jsonify(up.json()), up.status_code
        except ValueError:
            return jsonify({'error': 'fichier indisponible'}), up.status_code
    fname = rel.split('/')[-1].replace('"', '')
    out_headers = {'Content-Disposition': 'attachment; filename="%s"' % fname}
    if up.headers.get('Content-Length'):
        out_headers['Content-Length'] = up.headers['Content-Length']
    return Response(stream_with_context(up.iter_content(chunk_size=65536)),
                    content_type=up.headers.get('Content-Type', 'application/octet-stream'),
                    headers=out_headers)


@drive_bp.route('/api/applications/guacamole-web/drives/file', methods=['DELETE'])
@verify_user_header
def my_drive_delete():
    """Supprime un fichier du drive de l'utilisateur courant."""
    if not _agent_ready():
        return jsonify({'error': 'service drive non configuré'}), 503
    rel = request.args.get('path', '')
    if not rel:
        return jsonify({'error': 'paramètre path requis'}), 400
    try:
        r = http_requests.delete(_agent_url('/drives/%s/file' % _user_seg()),
                                 headers=_headers(), params={'path': rel}, timeout=30)
    except Exception:
        return jsonify({'error': 'agent drive injoignable'}), 502
    try:
        body = r.json()
    except ValueError:
        body = {'error': 'réponse agent invalide'}
    if r.ok:
        logger.info("drive: %s a supprimé %s", request.username, rel)
    return jsonify(body), r.status_code


# --- Transférer vers Fichiers (La Suite Drive) --------------------------------
# Le drive Guacamole est un espace temporaire ; Fichiers est le stockage durable.
# credentials-api agit AU NOM de l'utilisateur : jeton Keycloak de sa session
# portail (X-Forwarded-Access-Token, posé par HAProxy sur cette seule route),
# contrôlé par Fichiers (API externe, serveur de ressources). Aucun compte de
# service : on ne peut écrire que dans le Fichiers de l'utilisateur lui-même.
FICHIERS_FOLDER = 'Depuis Guacamole'
_FICHIERS_API = '/external_api/v1.0/'


class _FichiersError(Exception):
    def __init__(self, status, code, detail):
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail


def _log_token_claims(token):
    """Diagnostic d'un refus de Fichiers : dates, émetteur et audience du jeton
    (jamais le jeton ni sa signature). La signature n'est pas vérifiée ici :
    c'est Keycloak qui fait foi, ceci ne sert qu'à lire le journal."""
    import base64, json, time
    try:
        part = token.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)))
        logger.warning("drive: jeton refusé par Fichiers : iss=%s azp=%s aud=%s typ=%s "
                       "sub=%s scope=%s exp-now=%ss iat-now=%ss",
                       claims.get('iss'), claims.get('azp'), claims.get('aud'), claims.get('typ'),
                       'présent' if claims.get('sub') else 'ABSENT', claims.get('scope'),
                       int(claims.get('exp', 0) - time.time()), int(claims.get('iat', 0) - time.time()))
    except Exception:
        logger.warning("drive: jeton refusé par Fichiers, illisible (pas un JWT)")


def _fichiers(method, path, token, **kw):
    """Appel de l'API externe de Fichiers, en direct sur son frontal interne."""
    try:
        r = http_requests.request(
            method, FICHIERS_URL + _FICHIERS_API + path,
            headers={'Authorization': 'Bearer ' + token, 'Host': FICHIERS_HOSTNAME},
            timeout=30, **kw)
    except Exception:
        raise _FichiersError(502, 'upstream_unreachable', 'Fichiers injoignable')
    if r.status_code in (401, 403):
        _log_token_claims(token)
        if 'not active' in r.text:
            # Keycloak juge le jeton inactif pour Fichiers : session expirée, ou
            # `drive` absent de l'audience du jeton (mapper Audience du client
            # oauth2-proxy, à poser sur Keycloak).
            raise _FichiersError(403, 'fichiers_token_rejected',
                                 'Fichiers ne reconnaît pas la session du portail.')
        # Sinon : utilisateur sans compte Fichiers (Fichiers ne crée pas de compte
        # par cette API : il faut l'avoir ouvert une première fois).
        raise _FichiersError(403, 'fichiers_refused',
                             'Fichiers refuse le dépôt. Ouvrez Fichiers une première '
                             'fois, puis réessayez.')
    if not r.ok:
        raise _FichiersError(502, 'fichiers_error', 'Fichiers a répondu %s' % r.status_code)
    return r


def _fichiers_folder(token):
    """Id du dossier FICHIERS_FOLDER à la racine de l'utilisateur ; créé au besoin."""
    r = _fichiers('GET', 'items/', token, params={
        'type': 'folder', 'title': FICHIERS_FOLDER, 'is_creator_me': 'true'})
    for it in r.json().get('results', []):
        if it.get('title') == FICHIERS_FOLDER and it.get('depth') == 1:
            return it['id']
    r = _fichiers('POST', 'items/', token, json={'type': 'folder', 'title': FICHIERS_FOLDER})
    return r.json()['id']


class _SizedStream:
    """Flux de l'agent vu comme un fichier de taille connue. Passé tel quel,
    requests ne sait pas mesurer la réponse urllib3 et ajoute
    `Transfer-Encoding: chunked` à côté du Content-Length signé : nginx répond
    400. Avec __len__ (et sans __iter__), requests n'envoie que Content-Length."""

    def __init__(self, raw, size):
        self._raw, self._size = raw, size

    def read(self, *args):
        return self._raw.read(*args)

    def __len__(self):
        return self._size


def _put_signed(policy_url, body, size):
    """Dépôt sur l'URL S3 signée, par le frontal interne. Le Host public est
    conservé : la signature en dépend (comme le relais du frontal pour le navigateur)."""
    u = urllib.parse.urlsplit(policy_url)
    target = FICHIERS_URL + u.path + ('?' + u.query if u.query else '')
    headers = {'Host': FICHIERS_HOSTNAME, 'Content-Length': str(size)}
    signed = urllib.parse.parse_qs(u.query).get('X-Amz-SignedHeaders', [''])[0].split(';')
    if 'x-amz-acl' in signed:
        # Signé par Fichiers mais absent de l'URL : valeur de AWS_S3_UPLOAD_ACL,
        # « private » par défaut (le navigateur l'envoie aussi). Sans lui : 400.
        headers['x-amz-acl'] = 'private'
    try:
        r = http_requests.put(target, data=body, timeout=600, headers=headers)
    except Exception:
        raise _FichiersError(502, 'upstream_unreachable', 'Fichiers injoignable pendant le dépôt')
    if not r.ok:
        raise _FichiersError(502, 'fichiers_error', 'dépôt refusé par Fichiers (%s)' % r.status_code)


@drive_bp.route('/api/applications/guacamole-web/drives/file/transfer', methods=['POST'])
@verify_user_header
def my_drive_transfer_to_fichiers():
    """Déplace un fichier du drive de l'utilisateur vers son Fichiers (dossier
    FICHIERS_FOLDER). Le fichier n'est supprimé du drive qu'après la fin du dépôt
    confirmée par Fichiers ; sinon le drive n'est pas touché."""
    if not _agent_ready() or not _fichiers_ready():
        return jsonify({'error': 'transfert vers Fichiers non configuré', 'code': 'not_configured'}), 503
    token = request.headers.get('X-Forwarded-Access-Token', '')
    if not token:
        return jsonify({'error': 'jeton de session absent', 'code': 'access_token_missing'}), 401
    rel = request.args.get('path', '')
    if not rel:
        return jsonify({'error': 'paramètre path requis'}), 400
    fname = rel.split('/')[-1]

    try:
        up = http_requests.get(_agent_url('/drives/%s/file' % _user_seg()),
                               headers=_headers(), params={'path': rel},
                               stream=True, timeout=120)
    except Exception:
        return jsonify({'error': 'agent drive injoignable', 'code': 'upstream_unreachable'}), 502
    try:
        if up.status_code != 200:
            try:
                return jsonify(up.json()), up.status_code
            except ValueError:
                return jsonify({'error': 'fichier indisponible'}), up.status_code
        size = up.headers.get('Content-Length')
        if size is None or not size.isdigit():
            return jsonify({'error': "taille du fichier inconnue (réponse de l'agent)",
                            'code': 'upstream_invalid'}), 502
        size = int(size)
        try:
            folder = _fichiers_folder(token)
            item = _fichiers('POST', 'items/%s/children/' % folder, token,
                             json={'type': 'file', 'filename': fname, 'size': size}).json()
            _put_signed(item['policy'], _SizedStream(up.raw, size), size)
            _fichiers('POST', 'items/%s/upload-ended/' % item['id'], token)
        except _FichiersError as e:
            logger.warning("drive: transfert vers Fichiers échoué pour %s (%s) : %s",
                           request.username, rel, e.detail)
            return jsonify({'error': e.detail, 'code': e.code}), e.status
    finally:
        up.close()

    # Dépôt confirmé : on retire le fichier du drive (déplacement).
    deleted = False
    try:
        r = http_requests.delete(_agent_url('/drives/%s/file' % _user_seg()),
                                 headers=_headers(), params={'path': rel}, timeout=30)
        deleted = r.ok
    except Exception:
        pass
    logger.info("drive: %s a transféré %s vers Fichiers (item %s, retiré du drive: %s)",
                request.username, rel, item['id'], deleted)
    return jsonify({'status': 'ok', 'itemId': item['id'], 'folder': FICHIERS_FOLDER,
                    'deletedFromDrive': deleted}), 200


@drive_bp.route('/api/applications/guacamole-clamav/scan', methods=['POST'])
@verify_user_header
def my_drive_scan():
    """Relance un scan ClamAV du drive de l'utilisateur. La log est déposée comme
    fichier dans son dossier (visible ensuite dans la liste)."""
    if not _agent_ready():
        return jsonify({'error': 'service drive non configuré'}), 503
    try:
        r = http_requests.post(_agent_url('/drives/%s/scan' % _user_seg()),
                               headers=_headers(), timeout=600)
    except Exception:
        return jsonify({'error': 'agent drive injoignable'}), 502
    try:
        body = r.json()
    except ValueError:
        body = {'error': 'réponse agent invalide'}
    if r.ok:
        logger.info("drive: scan à la demande par %s", request.username)
    return jsonify(body), r.status_code


@drive_bp.route('/api/applications/guacamole-web/drives/upload', methods=['POST'])
def my_drive_upload():
    """Téléverse un fichier dans le drive de l'utilisateur. Dépose dans le SAS
    (staging) : le scanner antivirus l'analyse puis le livre au drive si propre.
    Pas de dépôt direct dans le drive (pas de bypass antivirus).

    AUTH PAR TICKET, PAS PAR HEADER OAUTH2 : ce path est BYPASSÉ côté HAProxy
    (gros body, sinon lua.auth-request + tune.bufsize casse l'upload). L'identité
    vient donc du ticket HMAC signé (X-Upload-Ticket), obtenu via l'appel
    auth-gardé /upload-ticket. Sans ticket valide -> 401."""
    username = verify_upload_ticket(_TICKET_PURPOSE, request.headers.get('X-Upload-Ticket', ''))
    if not username:
        return jsonify({'error': "ticket d'upload invalide ou expiré"}), 401
    request.username = username
    if not _agent_ready():
        return jsonify({'error': 'service drive non configuré'}), 503
    name = request.args.get('name', '')
    if not name:
        return jsonify({'error': 'paramètre name requis'}), 400
    # Limite de taille : MÊME valeur que l'agent (guac-agent MAX_UPLOAD), via
    # l'inventaire. On valide le Content-Length AVANT de streamer -> 413 propre.
    # (Le front rejette deja cote client ; ceci est le garde-fou serveur.)
    clen = request.headers.get('Content-Length')
    try:
        clen_n = int(clen) if clen else 0
    except ValueError:
        clen_n = 0
    if clen_n > DRIVE_MAX_UPLOAD_BYTES:
        return jsonify({'error': 'Fichier trop volumineux',
                        'maxUploadBytes': DRIVE_MAX_UPLOAD_BYTES}), 413
    headers = dict(_headers())
    headers['Content-Type'] = 'application/octet-stream'
    if clen:
        headers['Content-Length'] = clen
    try:
        r = http_requests.post(_agent_url('/drives/%s/upload' % _user_seg()),
                               headers=headers, params={'name': name},
                               data=request.stream, timeout=600)
    except Exception:
        return jsonify({'error': 'agent drive injoignable'}), 502
    try:
        body = r.json()
    except ValueError:
        body = {'error': 'réponse agent invalide'}
    if r.ok:
        logger.info("drive: upload '%s' par %s", name, request.username)
    return jsonify(body), r.status_code


@drive_bp.route('/api/applications/guacamole-web/drives/upload-ticket', methods=['POST'])
@verify_user_header
def my_drive_upload_ticket():
    """Délivre un ticket d'upload court (lié à l'utilisateur courant). Petit appel,
    passe par l'auth-request oauth2-proxy normalement. À utiliser ensuite sur
    POST /api/drive-upload (path bypassé, gros body autorisé)."""
    if not _agent_ready():
        return jsonify({'error': 'service drive non configuré'}), 503
    return jsonify({'ticket': sign_upload_ticket(_TICKET_PURPOSE, request.username), 'expiresIn': UPLOAD_TICKET_TTL,
                    'maxUploadBytes': DRIVE_MAX_UPLOAD_BYTES})
