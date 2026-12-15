#!/usr/bin/env python3
"""Routes credentials (modele v3) : par-connexion, par-defaut, nommes + TTL admin.

Le STOCKAGE des credentials passe par credential_store (tables v3
credential_account + binding). Aucune ecriture du mot de passe dans la connexion
Guacamole : le launch injecte a la volee via JSON Auth token (cf README.md).
La logique Guacamole conservee ici = controle d'acces (anti-IDOR) et detection
des connexions partagees a variables (requires_clone).
"""

import logging
from datetime import timezone
import re as _re_mod

from flask import Blueprint, request, jsonify

from config import (
    CREDENTIALS_EXPIRY_HOURS,
    TTL_MIN_HOURS, TTL_MAX_HOURS,
)
from auth import verify_user_header, _require_admin
from db import (
    get_db_connection, find_db_for_connection,
    user_can_read_connection, _ensure_settings_table,
)
import credential_store as store
import roles

logger = logging.getLogger(__name__)

credentials_bp = Blueprint('credentials', __name__)

_NAMED_CRED_RE = _re_mod.compile(r'^[a-zA-Z0-9_.-]{1,100}$')


# ============================================
# API CREDENTIALS PAR CONNEXION
# ============================================

@credentials_bp.route('/api/users/me/credentials', methods=['GET'])
@verify_user_header
def list_credentials():
    """Liste les credentials par-connexion de l'utilisateur (toutes sources)."""
    username = request.username
    try:
        return jsonify({'credentials': store.list_connection_credentials(username)})
    except Exception:
        logger.exception("Erreur list_credentials")
        return jsonify({'error': 'Erreur interne du serveur'}), 500


@credentials_bp.route('/api/users/me/credentials/<int:connection_id>', methods=['GET'])
@verify_user_header
def get_credential(connection_id):
    """Recupere le credential pour une connexion specifique."""
    username = request.username
    source = request.args.get('source', 'local')
    try:
        cred = store.get_connection_credential(username, source, connection_id)
        if not cred:
            return jsonify({'has_credentials': False, 'connection_id': connection_id})
        return jsonify({'has_credentials': True, 'credential': cred})
    except Exception:
        logger.exception("Erreur get_credential")
        return jsonify({'error': 'Erreur interne du serveur'}), 500


@credentials_bp.route('/api/users/me/credentials/<int:connection_id>', methods=['POST'])
@verify_user_header
def save_credential(connection_id):
    """Sauvegarde un credential pour une connexion (compte + binding v3)."""
    data = request.get_json()
    if not data or 'password' not in data or 'login' not in data:
        return jsonify({'error': 'Login et mot de passe requis'}), 400

    password = data['password']
    ad_login = data['login']
    source = request.args.get('source', data.get('source', 'local'))
    username = request.username

    # Identifier la base contenant cette connexion (pour controle d'acces).
    try:
        db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400

    conn = None
    cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()

        cur.execute("SELECT connection_name FROM guacamole_connection WHERE connection_id = %s", (connection_id,))
        connection = cur.fetchone()
        if not connection:
            return jsonify({'error': 'Connexion non trouvee'}), 404

        # SECURITE (anti-IDOR) : l'utilisateur doit avoir READ sur cette connexion.
        if not user_can_read_connection(cur, username, connection_id):
            logger.warning(f"Acces refuse save_credential: user={username} conn={connection_id}")
            return jsonify({'error': 'Acces refuse a cette connexion'}), 403

        # Connexion partagee a variables Guacamole -> passer par le clonage
        # (le binding personnel reste possible mais l'UX privilegie un clone perso).
        cur.execute("""
            SELECT 1 FROM guacamole_connection_parameter
            WHERE connection_id = %s AND parameter_value LIKE '${GUAC_%%'
            LIMIT 1
        """, (connection_id,))
        if cur.fetchone():
            return jsonify({
                'error': 'Connexion partagee avec variables Guacamole. Utilisez le clonage.',
                'requires_clone': True,
                'connection_id': connection_id,
                'connection_name': connection['connection_name'],
            }), 409
    except Exception:
        logger.exception("Erreur controle save_credential")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

    # Stockage v3 (compte + binding) — pas d'ecriture Guacamole.
    try:
        ttl_hours = store.save_connection_credential(username, src_name, connection_id, ad_login, password)
    except Exception:
        logger.exception("Erreur stockage save_credential")
        return jsonify({'error': 'Erreur interne du serveur'}), 500

    return jsonify({
        'success': True,
        'message': f'Credentials enregistres pour {connection["connection_name"]}',
        'connection_id': connection_id,
        'source': src_name,
        'login': ad_login,
        'expires_in_hours': ttl_hours,
    })


@credentials_bp.route('/api/users/me/credentials/<int:connection_id>', methods=['DELETE'])
@verify_user_header
def delete_credential(connection_id):
    """Supprime le credential (binding) d'une connexion."""
    username = request.username
    source = request.args.get('source', 'local')

    try:
        _db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError:
        # Connexion disparue : on supprime quand meme le binding eventuel.
        src_name = source

    try:
        store.delete_connection_credential(username, src_name, connection_id)
        return jsonify({'success': True, 'message': 'Credential supprime', 'source': src_name})
    except Exception:
        logger.exception("Erreur delete_credential")
        return jsonify({'error': 'Erreur interne du serveur'}), 500


# ============================================
# CREDENTIAL PAR DEFAUT
# ============================================

def _utc_iso(d):
    """Colonnes `timestamp without time zone` ecrites en UTC (session PostgreSQL
    en UTC) : rendues en UTC explicite, sinon le navigateur les lit en heure
    locale."""
    if not d:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).isoformat()


def _default_credential_body(username):
    """Corps commun de GET .../credentials/default : metadonnees seules, jamais
    le secret. Leve si le magasin est injoignable."""
    acc = store.get_default(username)
    if not acc:
        return {'has_default': False}
    return {
        'has_default': True,
        'credential': {
            'id': acc['id'],
            'ad_login': acc['login'],
            'login': acc['login'],  # alias compat front
            'updated_at': _utc_iso(acc['updated_at']),
            'expires_in_hours': acc['expires_in_hours'],
            'expires_at': _utc_iso(acc['expires_at']),
            'is_valid': bool(acc['is_valid']) if acc['is_valid'] is not None else None,
        }
    }


@credentials_bp.route('/api/users/me/credentials/default', methods=['GET'])
@verify_user_header
def get_default_credential():
    """Recupere le credential par defaut de l'utilisateur."""
    try:
        return jsonify(_default_credential_body(request.username))
    except Exception:
        logger.exception("Erreur get_default_credential")
        return jsonify({'error': 'Erreur interne du serveur'}), 500


@credentials_bp.route('/api/users/<login>/credentials/default', methods=['GET'])
@verify_user_header
def get_user_default_credential(login):
    """Etat de l'identifiant principal d'un autre utilisateur (capacite
    users.search, cible dans le perimetre) : saisi ou non, perime ou non.
    Sert la validation d'un utilisateur. Metadonnees seules."""
    refus = roles.require_capability('users.search')
    if refus:
        return refus
    try:
        refus = roles.check_target(login)
    except roles.KeycloakUnavailable:
        return roles.kc_unavailable()
    if refus:
        return refus
    try:
        return jsonify(_default_credential_body(login))
    except Exception:
        logger.exception("Erreur get_user_default_credential %s", login)
        return jsonify({'error': 'Magasin des identifiants injoignable',
                        'code': 'store_unavailable'}), 503


@credentials_bp.route('/api/users/me/credentials/default', methods=['POST'])
@verify_user_header
def save_default_credential():
    """Cree/met a jour le credential par defaut. Body: {login, password, apply_to_all}."""
    data = request.get_json()
    if not data or 'login' not in data or 'password' not in data:
        return jsonify({'error': 'Login et mot de passe requis'}), 400

    ad_login = data['login'].strip()
    password = data['password']
    apply_to_all = data.get('apply_to_all', False)
    username = request.username

    if not ad_login:
        return jsonify({'error': 'Login ne peut pas etre vide'}), 400

    try:
        store.save_default(username, ad_login, password)
        applied = store.apply_default_to_all(username) if apply_to_all else 0
    except Exception:
        logger.exception("Erreur save_default_credential")
        return jsonify({'error': 'Erreur interne du serveur'}), 500

    return jsonify({
        'success': True,
        'message': 'Credential par defaut enregistre',
        'login': ad_login,
        'applied_to': applied,
    })


@credentials_bp.route('/api/users/me/credentials/default', methods=['DELETE'])
@verify_user_header
def delete_default_credential():
    """Supprime (soft-delete) le credential par defaut de l'utilisateur."""
    username = request.username
    try:
        touched = store.delete_default(username)
    except Exception:
        logger.exception("Erreur delete_default_credential")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    msg = 'Credential par defaut supprime' if touched else 'Aucun credential par defaut a supprimer'
    return jsonify({'success': True, 'message': msg})


# ============================================
# API ADMIN — POLITIQUE TTL CREDENTIALS
# ============================================

@credentials_bp.route('/api/applications/credentials-api/config', methods=['GET'])
@verify_user_header
def admin_get_credential_ttl():
    """Retourne la politique TTL credentials actuelle (admin uniquement)."""
    err = _require_admin()
    if err:
        return err
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        _ensure_settings_table(cur)
        conn.commit()
        cur.execute("""
            SELECT value, updated_at, updated_by
            FROM pomeguac_settings
            WHERE key = 'credential_ttl_hours'
        """)
        row = cur.fetchone()
        if not row:
            return jsonify({
                'ttl_hours': CREDENTIALS_EXPIRY_HOURS,
                'updated_at': None,
                'updated_by': None,
                'min': TTL_MIN_HOURS,
                'max': TTL_MAX_HOURS,
            })
        return jsonify({
            'ttl_hours': int(row['value']),
            'updated_at': row['updated_at'].isoformat() if row['updated_at'] else None,
            'updated_by': row['updated_by'],
            'min': TTL_MIN_HOURS,
            'max': TTL_MAX_HOURS,
        })
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@credentials_bp.route('/api/applications/credentials-api/config', methods=['PUT'])
@verify_user_header
def admin_set_credential_ttl():
    """Met a jour la politique TTL credentials (admin uniquement). Body: {ttl_hours}."""
    err = _require_admin()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    ttl_raw = data.get('ttl_hours')
    try:
        ttl = int(ttl_raw)
    except (TypeError, ValueError):
        return jsonify({'error': 'invalid_ttl', 'min': TTL_MIN_HOURS, 'max': TTL_MAX_HOURS}), 422
    if ttl < TTL_MIN_HOURS or ttl > TTL_MAX_HOURS:
        return jsonify({'error': 'invalid_ttl', 'min': TTL_MIN_HOURS, 'max': TTL_MAX_HOURS}), 422

    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        _ensure_settings_table(cur)
        cur.execute("""
            INSERT INTO pomeguac_settings (key, value, updated_at, updated_by)
            VALUES ('credential_ttl_hours', %s, CURRENT_TIMESTAMP, %s)
            ON CONFLICT (key) DO UPDATE
              SET value = EXCLUDED.value,
                  updated_at = EXCLUDED.updated_at,
                  updated_by = EXCLUDED.updated_by
        """, (str(ttl), request.username))
        conn.commit()
        logger.info(f"TTL credentials change a {ttl}h par {request.username}")
        return jsonify({
            'ttl_hours': ttl,
            'updated_by': request.username,
        })
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


# ============================================
# NAMED CREDENTIALS (admins only)
# ============================================

@credentials_bp.route('/api/users/me/credentials/named', methods=['GET'])
@verify_user_header
def list_named_credentials():
    """Liste les credentials nommes de l'utilisateur (admins uniquement)."""
    admin_err = _require_admin()
    if admin_err:
        return admin_err
    try:
        return jsonify({'credentials': store.list_named(request.username)})
    except Exception:
        logger.exception("Erreur list_named_credentials")
        return jsonify({'error': 'Erreur interne du serveur'}), 500


@credentials_bp.route('/api/users/me/credentials/named', methods=['POST'])
@verify_user_header
def save_named_credential():
    """Cree/met a jour un credential nomme (admins uniquement). Body: {name, login, password}."""
    admin_err = _require_admin()
    if admin_err:
        return admin_err

    data = request.get_json() or {}
    name = (data.get('name') or '').strip()
    login = (data.get('login') or '').strip()
    password = data.get('password') or ''

    if not name or not login or not password:
        return jsonify({'error': 'name, login et password requis'}), 400
    if not _NAMED_CRED_RE.match(name):
        return jsonify({'error': "Nom invalide (autorise: a-z A-Z 0-9 . _ -, 1-100 caracteres)"}), 400
    if name.startswith('connection-'):
        return jsonify({'error': "Nom reserve (prefixe 'connection-' interdit)"}), 400

    try:
        saved_id = store.save_named(request.username, name, login, password)
    except Exception:
        logger.exception("Erreur save_named_credential")
        return jsonify({'error': 'Impossible de sauvegarder le credential'}), 500

    logger.info(f"Credential nomme '{name}' sauvegarde pour {request.username} (id={saved_id})")
    return jsonify({'success': True, 'id': saved_id, 'name': name})


@credentials_bp.route('/api/users/me/credentials/named/<int:cred_id>', methods=['DELETE'])
@verify_user_header
def delete_named_credential(cred_id):
    """Supprime un credential nomme (admins uniquement)."""
    admin_err = _require_admin()
    if admin_err:
        return admin_err
    try:
        name = store.delete_named(request.username, cred_id)
    except Exception:
        logger.exception("Erreur delete_named_credential")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    if not name:
        return jsonify({'error': 'Credential nomme introuvable'}), 404
    logger.info(f"Credential nomme '{name}' supprime pour {request.username}")
    return jsonify({'success': True})
