#!/usr/bin/env python3
"""Déclaration d'anomalie par un correspondant → conversion en changelog.

Remplace l'ancien écran « Archive de journaux » (lien direct vers `api-v2`
`/api/logs/archive`, rien de stocké côté serveur) par un objet réel : un
correspondant décrit un problème, le serveur capture une FENÊTRE temporelle
(2h glissantes, comme l'ancien écran) — jamais les logs eux-mêmes, qui restent
dans le magasin rsyslog d'`api-v2` et sont régénérés à la demande
(`GET .../archive`). L'admin consulte, marque résolu, puis CONVERTIT en une
entrée de la vue `changelog` (réutilise le stockage de `routes/content.py`)
et l'anomalie disparaît (`DELETE` physique) — l'historique de la conversion
ou du rejet vit dans `session_trace`, pas une seconde fois en base.

Permissions : seuls les correspondants déclarent (pas les admins — décision
explicite : un admin a déjà l'accès direct). Tout le reste (lecture globale,
résolution, conversion, rejet) est réservé aux admins.

Routes (relayées par HAProxy sous /api/anomalies) :
  POST   /api/anomalies                  — déclarer (correspondant)
  GET    /api/anomalies                  — lister (admin: tout ; correspondant: les siennes)
  GET    /api/anomalies/<id>             — détail
  GET    /api/anomalies/<id>/archive     — logs de la fenêtre (proxy streamé api-v2, admin)
  PATCH  /api/anomalies/<id>             — marquer résolu (admin)
  POST   /api/anomalies/<id>/convert     — convertir en changelog (admin)
  DELETE /api/anomalies/<id>             — rejeter sans changelog (admin)
"""
import logging
from datetime import datetime, timedelta

import requests as http_requests
from flask import Blueprint, request, jsonify, Response, stream_with_context

from auth import verify_user_header, ADMIN_GROUPS
from db import get_db_connection
from config import PORTAL_CORRESPONDANTS_GROUP, API_V2_URL
from routes.content import _load, _save, _content_key, _normalize_page
import session_trace
import roles

logger = logging.getLogger(__name__)
anomalies_bp = Blueprint('anomalies', __name__)

_WINDOW_HOURS = 2  # meme fenetre que l'ancien ecran archive
_MAX_TITLE_LEN = 200
_MAX_DESC_LEN = 5000


def _is_admin():
    return bool(ADMIN_GROUPS.intersection(request.groups or []))


def _can_declare():
    """Declarer est reserve aux ROLES qui portent anomaly.declare, sans passe-droit
    admin : un admin a deja l'acces direct aux journaux."""
    return roles.role_has_capability('anomaly.declare')


def _row_to_dict(row):
    return {
        'id': row['id'],
        'title': row['title'],
        'description': row['description'],
        'reported_by': row['reported_by'],
        'window_from': row['window_from'].isoformat() if row['window_from'] else None,
        'window_to': row['window_to'].isoformat() if row['window_to'] else None,
        'status': row['status'],
        'created_at': row['created_at'].isoformat() if row['created_at'] else None,
        'resolved_at': row['resolved_at'].isoformat() if row['resolved_at'] else None,
        'resolved_by': row['resolved_by'],
    }


@anomalies_bp.route('/api/anomalies', methods=['POST'])
@verify_user_header
def create_anomaly():
    """Déclare une anomalie. Rôles portant anomaly.declare uniquement (pas les admins)."""
    if not _can_declare():
        return jsonify({'error': 'Capacité requise : anomaly.declare',
                        'code': 'capability_required', 'capability': 'anomaly.declare'}), 403
    body = request.get_json(silent=True) or {}
    title = str(body.get('title') or '').strip()[:_MAX_TITLE_LEN]
    description = str(body.get('description') or '').strip()[:_MAX_DESC_LEN]
    if not title or not description:
        return jsonify({'error': 'title et description requis'}), 400

    now = datetime.now()
    window_from = now - timedelta(hours=_WINDOW_HOURS)
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO pomeguac_anomaly_report
                (reported_by, title, description, window_from, window_to, status)
            VALUES (%s, %s, %s, %s, %s, 'open')
            RETURNING id, title, description, reported_by, window_from, window_to,
                      status, created_at, resolved_at, resolved_by
            """,
            (request.username, title, description, window_from, now),
        )
        row = cur.fetchone()
        conn.commit()
    finally:
        conn.close()

    session_trace.record('anomaly_reported', username=request.username, client='portail',
                          detail={'id': row['id'], 'title': title}, app_name='anomalie-trace')
    return jsonify({'anomaly': _row_to_dict(row)}), 201


@anomalies_bp.route('/api/anomalies', methods=['GET'])
@verify_user_header
def list_anomalies():
    refus = roles.require_capability('anomaly.declare')
    if refus:
        return refus
    status_filter = (request.args.get('status') or '').strip()
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        clauses, params = [], []
        if not _is_admin():
            clauses.append('reported_by = %s')
            params.append(request.username)
        if status_filter in ('open', 'resolved'):
            clauses.append('status = %s')
            params.append(status_filter)
        where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''
        cur.execute(
            f"""
            SELECT id, title, description, reported_by, window_from, window_to,
                   status, created_at, resolved_at, resolved_by
            FROM pomeguac_anomaly_report
            {where}
            ORDER BY created_at DESC
            """,
            params,
        )
        rows = cur.fetchall()
    finally:
        conn.close()
    return jsonify({'anomalies': [_row_to_dict(r) for r in rows]})


def _fetch_anomaly(anomaly_id):
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, title, description, reported_by, window_from, window_to,
                   status, created_at, resolved_at, resolved_by
            FROM pomeguac_anomaly_report WHERE id = %s
            """,
            (anomaly_id,),
        )
        return cur.fetchone()
    finally:
        conn.close()


@anomalies_bp.route('/api/anomalies/<int:anomaly_id>', methods=['GET'])
@verify_user_header
def get_anomaly(anomaly_id):
    row = _fetch_anomaly(anomaly_id)
    if not row:
        return jsonify({'error': 'introuvable'}), 404
    if not _is_admin() and row['reported_by'] != request.username:
        # 404 uniforme : ne pas reveler l'existence d'une anomalie d'autrui.
        return jsonify({'error': 'introuvable'}), 404
    return jsonify({'anomaly': _row_to_dict(row)})


@anomalies_bp.route('/api/anomalies/<int:anomaly_id>/archive', methods=['GET'])
@verify_user_header
def download_anomaly_archive(anomaly_id):
    """Regenere l'archive de logs de la fenetre capturee, via api-v2. Rien n'est
    jamais duplique en base : la fenetre est la seule donnee stockee."""
    if not _is_admin():
        return jsonify({'error': 'reserve aux administrateurs'}), 403
    row = _fetch_anomaly(anomaly_id)
    if not row:
        return jsonify({'error': 'introuvable'}), 404
    stamp = lambda dt: dt.strftime('%Y-%m-%dT%H:%M')
    try:
        up = http_requests.get(
            f'{API_V2_URL}/api/logs/archive',
            params={'from': stamp(row['window_from']), 'to': stamp(row['window_to']),
                    'note': row['title']},
            headers={'X-Forwarded-User': request.headers.get('X-Forwarded-User', ''),
                     'X-Forwarded-Groups': request.headers.get('X-Forwarded-Groups', '')},
            stream=True, timeout=60,
        )
    except Exception:
        logger.error('anomaly %s: api-v2 injoignable', anomaly_id, exc_info=True)
        return jsonify({'error': 'api-v2 injoignable', 'code': 'upstream_unreachable'}), 502
    if up.status_code != 200:
        return jsonify({'error': f'api-v2 a repondu {up.status_code}', 'code': 'upstream_error'}), 502
    return Response(
        stream_with_context(up.iter_content(chunk_size=65536)),
        content_type=up.headers.get('Content-Type', 'application/gzip'),
        headers={'Content-Disposition': up.headers.get(
            'Content-Disposition', 'attachment; filename="journaux.tar.gz"')},
    )


@anomalies_bp.route('/api/anomalies/<int:anomaly_id>', methods=['PATCH'])
@verify_user_header
def resolve_anomaly(anomaly_id):
    if not _is_admin():
        return jsonify({'error': 'reserve aux administrateurs'}), 403
    body = request.get_json(silent=True) or {}
    if body.get('status') != 'resolved':
        return jsonify({'error': 'seule la transition vers "resolved" est supportee'}), 400
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE pomeguac_anomaly_report
            SET status = 'resolved', resolved_at = CURRENT_TIMESTAMP, resolved_by = %s
            WHERE id = %s AND status = 'open'
            RETURNING id
            """,
            (request.username, anomaly_id),
        )
        updated = cur.fetchone()
        conn.commit()
    finally:
        conn.close()
    if not updated:
        existing = _fetch_anomaly(anomaly_id)
        if not existing:
            return jsonify({'error': 'introuvable'}), 404
        return jsonify({'error': 'deja resolue'}), 409
    session_trace.record('anomaly_resolved', username=request.username, client='portail',
                          detail={'id': anomaly_id}, app_name='anomalie-trace')
    return jsonify({'ok': True})


@anomalies_bp.route('/api/anomalies/<int:anomaly_id>/convert', methods=['POST'])
@verify_user_header
def convert_anomaly(anomaly_id):
    """Cree une page dans la vue changelog PUIS supprime l'anomalie. Deux
    ecritures separees (pomeguac_settings puis DELETE SQL) : pas de
    transaction commune possible avec le stockage JSON de content.py. Si la
    creation de la page reussit mais la suppression echoue, l'anomalie reste
    visible mais toute nouvelle tentative echoue proprement en 409 (slug deja
    utilise) plutot que de dupliquer le changelog.

    Pas de verrou sur le blob JSON de content.py : deux conversions concurrentes
    (deux admins) peuvent se marcher dessus en dernier-ecrivain-gagne, comme
    toute ecriture concurrente sur pomeguac_settings dans ce module (meme limite
    deja presente sur create_page/update_page). Risque accepte : conversion
    admin-only, non concurrente en pratique."""
    if not _is_admin():
        return jsonify({'error': 'reserve aux administrateurs'}), 403
    row = _fetch_anomaly(anomaly_id)
    if not row:
        return jsonify({'error': 'introuvable'}), 404
    body = request.get_json(silent=True) or {}
    page = _normalize_page({
        'slug': body.get('slug'),
        'title': body.get('title'),
        'body_md': body.get('body_md'),
        'groups': body.get('groups') or [PORTAL_CORRESPONDANTS_GROUP],
        'order': 0,
        'enabled': True,
    })
    if not page:
        return jsonify({'error': 'slug ([a-z0-9-]) et title requis'}), 400

    content = _load(_content_key('changelog'), {})
    pages = content.get('helpPages', [])
    if not isinstance(pages, list):
        pages = []
    if any(isinstance(x, dict) and x.get('slug') == page['slug'] for x in pages):
        return jsonify({'error': 'slug deja utilise'}), 409
    pages.append(page)
    content['helpPages'] = pages
    _save(_content_key('changelog'), content, request.username)

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM pomeguac_anomaly_report WHERE id = %s", (anomaly_id,))
        conn.commit()
    finally:
        conn.close()

    session_trace.record('anomaly_converted', username=request.username, client='portail',
                          detail={'anomaly_id': anomaly_id, 'slug': page['slug']},
                          app_name='anomalie-trace')
    return jsonify({'page': page}), 201


@anomalies_bp.route('/api/anomalies/<int:anomaly_id>', methods=['DELETE'])
@verify_user_header
def reject_anomaly(anomaly_id):
    """Rejette une declaration invalide (doublon, test, hors-sujet) sans
    produire de changelog. Trace conservee dans session_trace avant la
    suppression physique de la ligne."""
    if not _is_admin():
        return jsonify({'error': 'reserve aux administrateurs'}), 403
    row = _fetch_anomaly(anomaly_id)
    if not row:
        return jsonify({'error': 'introuvable'}), 404
    session_trace.record('anomaly_rejected', username=request.username, client='portail',
                          detail={'id': anomaly_id, 'title': row['title']}, app_name='anomalie-trace')
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM pomeguac_anomaly_report WHERE id = %s", (anomaly_id,))
        conn.commit()
    finally:
        conn.close()
    return jsonify({'ok': True})
