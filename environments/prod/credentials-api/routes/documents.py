#!/usr/bin/env python3
"""Documents utiles — fichiers déposés au nom d'un ROLE EMETTEUR.

Un petit nombre de documents (plafonds ci-dessous, par role emetteur), stockés
dans la base du portail. Capacite documents.manage ; chaque document porte son
role emetteur (colonne `role`) et n'est lu que par la population de ce role,
supprime que par un titulaire de ce role (admins : tout). Les pages d'aide y
renvoient par un lien relatif /api/documents/<id>.

  GET    /api/documents                liste
  GET    /api/documents/<id>           téléchargement (pièce jointe)
  DELETE /api/documents/<id>           suppression
  POST   /api/documents                {path} : copie un fichier du dossier sécurisé
                                       (« Mes fichiers ») de l'appelant

Pas d'envoi depuis le navigateur : le document se choisit dans le drive de
l'appelant, qui ne reçoit que des fichiers déjà passés à l'antivirus (sas). Le
portail le lit par l'agent .86 et en garde une copie en base (le drive est purgé).
"""

import io
import logging
import mimetypes
import re
import urllib.parse

import requests as http_requests
from flask import Blueprint, jsonify, request, send_file

from auth import verify_user_header
from db import get_db_connection
from guac_agent import agent_url, agent_headers
from config import GUAC_AGENT_URL, GUAC_AGENT_TOKEN
import roles

logger = logging.getLogger(__name__)
documents_bp = Blueprint('documents', __name__)

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_DOCUMENTS = 20
_CTRL_RE = re.compile(r'[\x00-\x1f\x7f/\\]')


def _clean_name(raw):
    name = _CTRL_RE.sub('', raw or '').strip().lstrip('.')
    return name[:200]


def _meta(row):
    return {'id': row['id'], 'name': row['filename'], 'size': row['size_bytes'],
            'role': row['role'], 'uploaded_by': row['uploaded_by'],
            'uploaded_at': row['uploaded_at'].strftime('%Y-%m-%dT%H:%M:%SZ')}


def _readable(role_id):
    """Document du role `role_id` lisible par l'appelant : sa population contient
    l'appelant (admin : tout). Role absent de l'inventaire : admin seul."""
    if roles.is_admin():
        return True
    role = roles.role_by_id(role_id)
    return role is not None and roles.in_population(role)


def _own_role(role_id):
    """Un non-admin ne supprime que les documents de l'un de SES roles."""
    return roles.is_admin() or any(r['id'] == role_id for r in roles.caller_roles())


@documents_bp.route('/api/documents', methods=['GET'])
@verify_user_header
def list_documents():
    deny = roles.require_capability('documents.manage')
    if deny:
        return deny
    demande = (request.args.get('role') or '').strip()
    if demande:
        if not roles.is_admin():
            return jsonify({'error': 'Rôle non détenu', 'code': 'role_not_held'}), 403
        if roles.role_by_id(demande) is None:
            return jsonify({'error': 'Rôle inconnu', 'code': 'unknown_role'}), 404
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, filename, size_bytes, role, uploaded_by, uploaded_at "
                    "FROM pomeguac_document ORDER BY lower(filename), id")
        rows = [r for r in cur.fetchall()
                if _readable(r['role']) and (not demande or r['role'] == demande)]
        return jsonify({'documents': [_meta(r) for r in rows],
                        'maxBytes': MAX_DOCUMENT_BYTES, 'maxCount': MAX_DOCUMENTS})
    finally:
        conn.close()


@documents_bp.route('/api/documents/<int:doc_id>', methods=['GET'])
@verify_user_header
def download_document(doc_id):
    deny = roles.require_capability('documents.manage')
    if deny:
        return deny
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT filename, role, data FROM pomeguac_document WHERE id = %s", (doc_id,))
        row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return roles.target_not_found()
    if not _readable(row['role']):
        return roles.out_of_scope()
    resp = send_file(io.BytesIO(bytes(row['data'])), as_attachment=True, download_name=row['filename'],
                     mimetype=mimetypes.guess_type(row['filename'])[0] or 'application/octet-stream')
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    return resp


@documents_bp.route('/api/documents/<int:doc_id>', methods=['DELETE'])
@verify_user_header
def delete_document(doc_id):
    deny = roles.require_capability('documents.manage')
    if deny:
        return deny
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT filename, role, data FROM pomeguac_document WHERE id = %s", (doc_id,))
        row = cur.fetchone()
        if not row:
            return roles.target_not_found()
        if not _own_role(row['role']):
            return roles.out_of_scope()
        cur.execute("DELETE FROM pomeguac_document WHERE id = %s AND role = %s RETURNING filename",
                    (doc_id, row['role']))
        row = cur.fetchone()
        conn.commit()
    finally:
        conn.close()
    if not row:
        return roles.target_not_found()
    logger.info("document SUPPRIME '%s' (id=%d) par %s", row['filename'], doc_id, request.username)
    return jsonify({'deleted': doc_id})


@documents_bp.route('/api/documents', methods=['POST'])
@verify_user_header
def add_document():
    """Copie {path} du drive de l'appelant (dossier sécurisé) dans les documents
    utiles, au nom d'un ROLE EMETTEUR (plafonds evalues sur ce role)."""
    deny = roles.require_capability('documents.manage')
    if deny:
        return deny
    corps = request.get_json(silent=True) or {}
    role, err = roles.issuing_role('documents.manage', corps.get('role'))
    if err:
        return err
    if not (GUAC_AGENT_URL and GUAC_AGENT_TOKEN):
        return jsonify({'error': 'service drive non configuré'}), 503
    rel = str(corps.get('path') or '')
    name = _clean_name(rel.replace('\\', '/').rsplit('/', 1)[-1])
    if not rel or not name:
        return jsonify({'error': 'path requis (fichier de « Mes fichiers »)'}), 400
    try:
        up = http_requests.get(agent_url('/drives/%s/file' % urllib.parse.quote(request.username, safe='')),
                               headers=agent_headers(), params={'path': rel}, stream=True, timeout=120)
    except Exception:
        return jsonify({'error': 'agent drive injoignable'}), 502
    if up.status_code == 404:
        return jsonify({'error': 'fichier introuvable dans Mes fichiers'}), 404
    if up.status_code != 200:
        return jsonify({'error': 'lecture du fichier refusée par l\'agent (HTTP %d)' % up.status_code}), 502
    if int(up.headers.get('Content-Length') or 0) > MAX_DOCUMENT_BYTES:
        up.close()
        return jsonify({'error': 'Fichier trop volumineux', 'maxBytes': MAX_DOCUMENT_BYTES}), 413
    data = up.raw.read(MAX_DOCUMENT_BYTES + 1, decode_content=True)
    up.close()
    if not data:
        return jsonify({'error': 'fichier vide'}), 400
    if len(data) > MAX_DOCUMENT_BYTES:
        return jsonify({'error': 'Fichier trop volumineux', 'maxBytes': MAX_DOCUMENT_BYTES}), 413
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT count(*) AS n FROM pomeguac_document WHERE role = %s", (role['id'],))
        if cur.fetchone()['n'] >= MAX_DOCUMENTS:
            return jsonify({'error': 'Nombre maximal de documents atteint pour ce rôle (%d)'
                                     % MAX_DOCUMENTS}), 409
        cur.execute("INSERT INTO pomeguac_document (filename, size_bytes, data, uploaded_by, role) "
                    "VALUES (%s, %s, %s, %s, %s) "
                    "RETURNING id, filename, size_bytes, role, uploaded_by, uploaded_at",
                    (name, len(data), data, request.username, role['id']))
        row = cur.fetchone()
        conn.commit()
    finally:
        conn.close()
    logger.info("document AJOUTE '%s' (id=%d, %d octets, role %s) par %s",
                name, row['id'], len(data), role['id'], request.username)
    return jsonify(_meta(row)), 201
