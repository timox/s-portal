#!/usr/bin/env python3
"""Routes admin : arborescence complète des connexions Guacamole."""

import logging
import re

import requests as http_requests
from flask import Blueprint, request, jsonify

from config import GUAC_AGENT_URL, GUAC_AGENT_TOKEN
from auth import verify_user_header, ADMIN_GROUPS, _require_admin
import rdweb
from db import get_db_connection, get_all_db_sources, find_db_for_connection
from guacamole import set_connection_params, delete_connection_params

# Parametres d'enregistrement geres par admin_configure_recording
_RECORDING_GRAPHICAL = (
    'recording-path', 'recording-name', 'create-recording-path',
    'recording-include-keys',
)
_RECORDING_TYPESCRIPT = (
    'typescript-path', 'typescript-name', 'create-typescript-path',
)
_RECORDING_ALL = _RECORDING_GRAPHICAL + _RECORDING_TYPESCRIPT
import credential_store as store

logger = logging.getLogger(__name__)

admin_bp = Blueprint('admin', __name__)


# NOTE : la vue admin globale des connexions Guacamole (arborescence complete,
# users_read, credentials, sessions actives, etats login/mdp) n'est PLUS une URL
# admin dediee. Elle est servie par GET /api/applications/guacamole-web/connections
# (routes/connections.py, _list_connections_admin) : « admin » est un DROIT qui
# enrichit la reponse de l'endpoint objet, pas un prefixe d'URL.


# ============================================
# RAPPORT DE SCAN (admin) : sas antivirus filetransfer
# ============================================
# Endpoint DÉDIÉ (lecture seule, ne se mélange pas aux autres). Lit la table
# filetransfer_scan_log alimentée par le scanner du sas (scan-airlock.sh) sur
# chaque base Guacamole, agrégée en multi-source -> extensible à plusieurs
# Guacamole. Tolère la table absente (source sans sas). Sert le volet ADMIN du
# rapport de scan (l'utilisateur, lui, voit l'état de SES fichiers via
# l'extension Guacamole).

@admin_bp.route('/api/applications/guacamole-web/drives/scan-log', methods=['GET'])
@verify_user_header
def admin_filetransfer_scan_log():
    """Rapport des scans du sas filetransfer (admins uniquement).

    Query params (optionnels) :
      verdict     : CLEAN | INFECTED | ERROR (filtre la liste)
      since_hours : limite aux N dernières heures (0 = tout)
      limit       : nb max de lignes retournees (defaut 500, max 5000)

    Retour : { summary: {CLEAN, INFECTED, ERROR}, count, scans: [...] }.
    Le summary couvre TOUT l'historique (pas seulement la page filtree).
    """
    admin_err = _require_admin()
    if admin_err:
        return admin_err

    verdict = request.args.get('verdict')
    if verdict not in ('CLEAN', 'INFECTED', 'ERROR'):
        verdict = None
    try:
        since_hours = max(int(request.args.get('since_hours', 0)), 0)
    except (TypeError, ValueError):
        since_hours = 0
    try:
        limit = min(max(int(request.args.get('limit', 500)), 1), 5000)
    except (TypeError, ValueError):
        limit = 500

    items = []
    summary = {'CLEAN': 0, 'INFECTED': 0, 'ERROR': 0}
    errors = []

    for src in get_all_db_sources():
        conn = None
        cur = None
        try:
            conn = get_db_connection(src['db_info'])
            cur = conn.cursor()

            # Source sans la table (pas de sas) -> on saute sans erreur.
            cur.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.tables
                    WHERE table_name = 'filetransfer_scan_log'
                )
            """)
            if not cur.fetchone()['exists']:
                continue

            clauses = []
            params = []
            if verdict:
                clauses.append("verdict = %s")
                params.append(verdict)
            if since_hours > 0:
                clauses.append("scanned_at >= now() - (%s || ' hours')::interval")
                params.append(str(since_hours))
            where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
            params.append(limit)

            cur.execute(f"""
                SELECT scanned_at, zone, username, file_name, size_bytes,
                       verdict, action, threat
                FROM filetransfer_scan_log
                {where}
                ORDER BY scanned_at DESC
                LIMIT %s
            """, params)
            for row in cur.fetchall():
                items.append({
                    'scanned_at': row['scanned_at'].isoformat() if row['scanned_at'] else None,
                    'zone': row['zone'],
                    'username': row['username'],
                    'file_name': row['file_name'],
                    'size_bytes': row['size_bytes'],
                    'verdict': row['verdict'],
                    'action': row['action'],
                    'threat': row['threat'],
                    'source': src['name'],
                })

            # Resume global par verdict (tout l'historique de cette source).
            cur.execute("""
                SELECT verdict, count(*) AS n
                FROM filetransfer_scan_log
                GROUP BY verdict
            """)
            for r in cur.fetchall():
                if r['verdict'] in summary:
                    summary[r['verdict']] += r['n']

        except Exception as e:
            logger.error(f"Erreur admin_filetransfer_scan_log sur {src['name']}: {e}")
            errors.append(f"{src['name']}: {str(e)}")
        finally:
            if cur:
                cur.close()
            if conn:
                conn.close()

    # Tri global multi-source par date desc, puis cap a limit.
    items.sort(key=lambda x: x['scanned_at'] or '', reverse=True)
    items = items[:limit]

    result = {'summary': summary, 'count': len(items), 'scans': items}
    if errors:
        result['errors'] = errors
    return jsonify(result)


# ============================================
# CONFIG DE CONNEXION (admin) : lecteur + enregistrement
# ============================================
# Pose des parametres Guacamole EN DUR sur une connexion (valeurs toujours
# identiques). L'infra associee (mount /drive, /record, extensions) existe deja
# cote VM Guacamole ; ici on se contente d'ecrire les parametres dans la base.

@admin_bp.route('/api/applications/guacamole-web/connections/<int:connection_id>/drive', methods=['POST'])
@verify_user_header
def admin_configure_drive(connection_id):
    """Active le lecteur (drive) sur une connexion (admins uniquement).
    Pose enable-drive/drive-path/drive-name/create-drive-path en dur."""
    admin_err = _require_admin()
    if admin_err:
        return admin_err

    source = request.args.get('source')

    try:
        db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400

    conn = None
    cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()

        cur.execute(
            "SELECT connection_name FROM guacamole_connection WHERE connection_id = %s",
            (connection_id,)
        )
        connection = cur.fetchone()
        if not connection:
            return jsonify({'error': 'Connexion non trouvee'}), 404

        # drive-path : valeur fournie par l'admin (champ editable du portail) ou
        # defaut scope par utilisateur. Validation : non vide, chemin absolu,
        # longueur raisonnable (evite injection d'une valeur absurde).
        body = request.get_json(silent=True) or {}
        drive_path = (body.get('drive_path') or '').strip() or '/drive/${GUAC_USERNAME}'
        if not drive_path.startswith('/') or len(drive_path) > 256:
            return jsonify({'error': 'drive_path invalide (doit etre un chemin absolu)'}), 400

        set_connection_params(cur, connection_id, {
            'enable-drive': 'true',
            'drive-path': drive_path,
            'drive-name': 'Partage',
            'create-drive-path': 'true',
        })
        conn.commit()

        logger.info(f"Lecteur configure sur connexion {connection_id} par {request.username}")
        return jsonify({
            'success': True,
            'message': 'Lecteur configure',
            'connection_id': connection_id,
            'source': src_name,
        })

    except Exception:
        if conn:
            conn.rollback()
        logger.exception("Erreur admin_configure_drive")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@admin_bp.route('/api/applications/guacamole-web/connections/<int:connection_id>/auth-mode', methods=['POST'])
@verify_user_header
def admin_set_auth_mode(connection_id):
    """DEPRECIE — bascule le mode d'authentification RDP (admins uniquement).

    Body: {"mode": "kerberos"|"ntlm"}.
      - kerberos : security=nla + login UPN (user@realm) + domaine vidé.
      - ntlm     : security=rdp FORCÉ + login nu + domaine NetBIOS.

    Cette route est un SECOND MOTEUR D'ECRITURE : elle fait ce que l'editeur
    generique de parametres fait deja, avec son propre code. Il n'existe aucun
    etat « mode d'authentification » en base — l'etiquette affichee est deduite de
    `security` a la lecture. La bascule n'est donc qu'un prereglage de valeurs.

    A remplacer par un bouton de prereglage du formulaire generique, qui appelle
    PUT /connections/{id}. Conservee pour l'instant : la retirer avant que
    l'editeur couvre ces champs supprimerait une capacite d'exploitation sans
    remplacant."""
    admin_err = _require_admin()
    if admin_err:
        return admin_err

    body = request.get_json(silent=True) or {}
    mode = (body.get('mode') or '').strip().lower()
    if mode not in rdweb.AUTH_MODES:
        return jsonify({'error': "mode invalide (kerberos|ntlm)"}), 400
    logger.info("auth-mode: route depreciee (second moteur d'ecriture) — appel par %s sur %s",
                request.username, connection_id)

    source = request.args.get('source')
    try:
        db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400

    conn = None
    cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()
        cur.execute(
            "SELECT parameter_name, parameter_value FROM guacamole_connection_parameter "
            "WHERE connection_id = %s AND parameter_name = ANY(%s)",
            (connection_id, ['username', 'gateway-username', 'gateway-hostname']),
        )
        cur_params = {r['parameter_name']: r['parameter_value'] for r in cur.fetchall()}
        if not cur_params.get('username'):
            return jsonify({'error': 'Connexion sans login (username) - rien a basculer'}), 400

        new_params = rdweb.guac_auth_params(mode, cur_params['username'])
        if cur_params.get('gateway-hostname'):
            gw_login = cur_params.get('gateway-username') or cur_params['username']
            new_params.update(rdweb.guac_auth_params(mode, gw_login, gateway=True))

        set_connection_params(cur, connection_id, new_params)
        conn.commit()
        logger.info(f"Auth-mode {mode} sur connexion {connection_id} par {request.username}")
        return jsonify({
            'success': True,
            'mode': mode,
            'connection_id': connection_id,
            'params': new_params,
            'source': src_name,
        })
    except Exception:
        if conn:
            conn.rollback()
        logger.exception("Erreur admin_set_auth_mode")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@admin_bp.route('/api/applications/guacamole-web/connections/<int:connection_id>/recording', methods=['POST'])
@verify_user_header
def admin_configure_recording(connection_id):
    """Configure l'enregistrement de session sur une connexion (admins uniquement).

    Corps JSON (tout optionnel) :
      - enabled    : bool (defaut true). false => retire TOUS les params
                     d'enregistrement (graphique + typescript) = desactivation.
      - mode       : 'graphical' (defaut) ou 'typescript' (sessions SSH/terminal).
      - include_keys : bool (defaut false). Keylogging (frappes clavier) pour le
                     mode graphique uniquement. false => RGPD-friendly.

    Mode graphique : recording-path=${HISTORY_PATH}/${HISTORY_UUID} (dossier nomme
    par l'UUID, directement sous le search-path => relecture par l'extension
    guacamole-history-recording-storage) + recording-name=${GUAC_USERNAME} (le
    fichier porte l'identite de session). Les deux a la fois.

    Mode typescript : typescript-path=/record/${GUAC_USERNAME} +
    typescript-name=${HISTORY_UUID}.typescript (capture texte du terminal, rangee
    par utilisateur ; pas de relecture par l'extension graphique)."""
    admin_err = _require_admin()
    if admin_err:
        return admin_err

    source = request.args.get('source')

    try:
        db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400

    conn = None
    cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()

        cur.execute(
            "SELECT connection_name FROM guacamole_connection WHERE connection_id = %s",
            (connection_id,)
        )
        connection = cur.fetchone()
        if not connection:
            return jsonify({'error': 'Connexion non trouvee'}), 404

        body = request.get_json(silent=True) or {}
        enabled = body.get('enabled', True)
        mode = (body.get('mode') or 'graphical').lower()
        include_keys = bool(body.get('include_keys', False))
        if mode not in ('graphical', 'typescript'):
            return jsonify({'error': "mode invalide (graphical|typescript)"}), 400

        if not enabled:
            delete_connection_params(cur, connection_id, _RECORDING_ALL)
            conn.commit()
            logger.info(f"Enregistrement DESACTIVE sur connexion {connection_id} par {request.username}")
            return jsonify({
                'success': True, 'enabled': False,
                'message': 'Enregistrement desactive',
                'connection_id': connection_id, 'source': src_name,
            })

        if mode == 'typescript':
            # Capture texte du terminal (SSH) ; pas de relecture extension graphique.
            delete_connection_params(cur, connection_id, _RECORDING_GRAPHICAL)
            set_connection_params(cur, connection_id, {
                'typescript-path': '/record/${GUAC_USERNAME}',
                'typescript-name': '${HISTORY_UUID}.typescript',
                'create-typescript-path': 'true',
            })
        else:
            # Graphique : dossier nomme par l'UUID (relecture extension) +
            # fichier nomme par l'utilisateur de session.
            delete_connection_params(cur, connection_id, _RECORDING_TYPESCRIPT)
            set_connection_params(cur, connection_id, {
                'recording-path': '${HISTORY_PATH}/${HISTORY_UUID}',
                'recording-name': '${GUAC_USERNAME}',
                'create-recording-path': 'true',
                'recording-include-keys': 'true' if include_keys else 'false',
            })
        conn.commit()

        logger.info(
            f"Enregistrement ACTIVE ({mode}, keylog={include_keys}) sur connexion "
            f"{connection_id} par {request.username}"
        )
        return jsonify({
            'success': True, 'enabled': True, 'mode': mode,
            'include_keys': include_keys,
            'message': f'Enregistrement active ({mode})',
            'connection_id': connection_id, 'source': src_name,
        })

    except Exception:
        if conn:
            conn.rollback()
        logger.exception("Erreur admin_configure_recording")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@admin_bp.route('/api/applications/guacamole-web/connections/<int:connection_id>/recording', methods=['GET'])
@verify_user_header
def admin_get_recording(connection_id):
    """Etat de l'enregistrement d'une connexion (admins) : {enabled, mode, include_keys}."""
    admin_err = _require_admin()
    if admin_err:
        return admin_err

    source = request.args.get('source')
    try:
        db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400

    conn = None
    cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()
        cur.execute(
            "SELECT parameter_name, parameter_value FROM guacamole_connection_parameter "
            "WHERE connection_id = %s AND parameter_name = ANY(%s)",
            (connection_id, list(_RECORDING_ALL)),
        )
        params = {r['parameter_name']: r['parameter_value'] for r in cur.fetchall()}
        graphical = 'recording-path' in params
        typescript = 'typescript-path' in params
        return jsonify({
            'connection_id': connection_id,
            'source': src_name,
            'enabled': graphical or typescript,
            'mode': 'typescript' if (typescript and not graphical) else 'graphical',
            'include_keys': (params.get('recording-include-keys') == 'true'),
        })
    except Exception:
        logger.exception("Erreur admin_get_recording")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


# ---------------------------------------------------------------------------
# Drives Guacamole — proxy vers l'agent hote-Guacamole (operations cote disque).
# Les fichiers drive vivent sur l'hote Guacamole, pas sur le coeur : credentials-api
# ne touche jamais ce FS distant, il delegue list/purge a l'agent token-authentifie
# (role pomeguac_guac_agent). 503 si l'agent n'est pas configure/joignable.
# ---------------------------------------------------------------------------

def _guac_agent(method, path, **kw):
    """Appel authentifie a l'agent hote-Guacamole.
    Retourne (status_code, body) ou None si l'agent n'est pas configure."""
    if not GUAC_AGENT_URL or not GUAC_AGENT_TOKEN:
        return None
    url = GUAC_AGENT_URL.rstrip('/') + path
    headers = {'X-Guac-Agent-Token': GUAC_AGENT_TOKEN}
    r = http_requests.request(method, url, headers=headers, timeout=60, **kw)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {'error': 'reponse agent non-JSON'}


@admin_bp.route('/api/applications/guacamole-web/drives', methods=['GET'])
@verify_user_header
def admin_filetransfer_drives():
    """Liste les drives RDP (dossiers de redirection) via l'agent hote-Guacamole.
    Admins uniquement. 503 si l'agent n'est pas configure/joignable."""
    admin_err = _require_admin()
    if admin_err:
        return admin_err
    try:
        res = _guac_agent('GET', '/drives')
    except http_requests.RequestException as e:
        logger.error(f"agent drives injoignable: {e}")
        return jsonify({'error': 'Agent hote-Guacamole injoignable'}), 503
    if res is None:
        return jsonify({'error': 'Agent hote-Guacamole non configure'}), 503
    code, body = res
    return jsonify(body), code


@admin_bp.route('/api/applications/guacamole-web/drives/purge', methods=['POST'])
@verify_user_header
def admin_filetransfer_drives_purge():
    """Purge le contenu de drives (par 'names' liste, ou 'all': true).
    Admins uniquement. La suppression reelle est faite par l'agent (validation
    stricte des noms cote agent)."""
    admin_err = _require_admin()
    if admin_err:
        return admin_err
    data = request.get_json(silent=True) or {}
    payload = {}
    if data.get('all') is True:
        payload['all'] = True
    else:
        names = data.get('names')
        if not isinstance(names, list) or not names:
            return jsonify({'error': "Fournir 'names' (liste non vide) ou 'all': true"}), 400
        payload['names'] = [str(n) for n in names]
    try:
        res = _guac_agent('POST', '/drives/purge', json=payload)
    except http_requests.RequestException as e:
        logger.error(f"agent drives purge injoignable: {e}")
        return jsonify({'error': 'Agent hote-Guacamole injoignable'}), 503
    if res is None:
        return jsonify({'error': 'Agent hote-Guacamole non configure'}), 503
    code, body = res
    logger.info(f"Drive purge: admin={request.username} payload={payload}")
    return jsonify(body), code


@admin_bp.route('/api/sessions', methods=['GET'])
@verify_user_header
def admin_sessions_stats():
    """Projection admin des sessions = schema SessionsOverview (openapi-global.yaml).
    DEUX couches SEPAREES, jamais fusionnees, chacune avec sa provenance :
    - data.sso[]     : sessions SSO Keycloak (schema KeycloakLogin), UNE par
      session SSO (par poste/navigateur) -> distinctes par sessionId + ip.
    - data.tunnels[] : sessions natives Guacamole (schema Session : tunnel RDP/SSH).
    Aucune correlation SSO<->tunnel, aucun etat agrege : c'est une projection de
    lecture. Source non joignable -> data.sourceErrors, jamais un faux OK."""
    from datetime import datetime, timezone
    # Ouvert au NIVEAU 1 en plus des admins : « qui est connecte » est la vue de
    # base d'un correspondant. On elargit CETTE projection existante plutot que
    # d'en creer une seconde — deux vues des memes sessions divergeraient.
    import roles
    refus = roles.require_capability('sessions.view')
    if refus:
        return refus
    # Perimetre : seules les sessions d'utilisateurs visibles de l'appelant. Le
    # predicat se calcule AVANT la collecte : Keycloak indisponible = 503, jamais
    # une vue non filtree. Admin : tout, sans appel.
    try:
        visible = roles.login_visible_predicate()
    except roles.KeycloakUnavailable:
        return roles.kc_unavailable()
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    sso = []
    tunnels = []
    source_errors = []

    # --- Couche SSO : une KeycloakLogin PAR session SSO (cle = sessionId) ---
    try:
        from routes.keycloak import get_keycloak_service_token
        from config import KEYCLOAK_URL, KEYCLOAK_REALMS
        token = get_keycloak_service_token()
        if not token:
            source_errors.append({'source': 'keycloak:service-account', 'error': 'compte de service indisponible'})
        else:
            hdr = {'Authorization': f'Bearer {token}'}
            by_session = {}  # sessionId -> KeycloakLogin
            for realm in KEYCLOAK_REALMS:
                r = http_requests.get(
                    f"{KEYCLOAK_URL}/admin/realms/{realm}/client-session-stats",
                    headers=hdr, timeout=10)
                if not r.ok:
                    continue
                for c in r.json():
                    if int(c.get('active', 0) or 0) <= 0:
                        continue
                    client_id = c.get('clientId')
                    try:
                        cl = http_requests.get(f"{KEYCLOAK_URL}/admin/realms/{realm}/clients",
                                               params={'clientId': client_id}, headers=hdr, timeout=10)
                        if not (cl.ok and cl.json()):
                            continue
                        uuid = cl.json()[0]['id']
                        us = http_requests.get(f"{KEYCLOAK_URL}/admin/realms/{realm}/clients/{uuid}/user-sessions",
                                               headers=hdr, timeout=10)
                        for s in (us.json() if us.ok else []):
                            sid = s.get('id')
                            if not sid:
                                continue
                            last = s.get('lastAccess')
                            e = by_session.setdefault(sid, {
                                'sessionId': sid,
                                'username': s.get('username'),
                                'userId': s.get('userId'),
                                'realm': realm,
                                'ip': s.get('ipAddress'),
                                'start': int(s['start']) if str(s.get('start') or '').isdigit() else None,
                                'lastAccess': int(last) if str(last or '').isdigit() else None,
                                'inactivitySecs': ((now_ms - int(last)) // 1000) if str(last or '').isdigit() else None,
                                'remainingSecs': None,
                                'locked': False,
                                'clients': set(),
                            })
                            e['clients'].add(client_id)
                    except Exception:
                        logger.warning("sessions: user-sessions %s/%s indisponible", realm, client_id)
            for e in by_session.values():
                e['clients'] = sorted(e['clients'])
            sso = sorted(by_session.values(), key=lambda x: (x.get('username') or '', x.get('sessionId') or ''))
    except Exception:
        logger.exception("sessions: couche SSO Keycloak")
        source_errors.append({'source': 'keycloak:client-session-stats', 'error': 'erreur Keycloak'})

    # --- Couche tunnels : sessions natives Guacamole (schema Session) ---
    guac = guac_sessions_detail()
    if isinstance(guac, dict) and guac.get('error'):
        source_errors.append({'source': 'guacamole:activeSessions', 'error': guac['error']})
    elif isinstance(guac, dict) and guac.get('activeUnavailable'):
        # Couche tunnels NON constatee (compte de service Guacamole absent/injoignable) :
        # on le REMONTE comme indisponibilite, jamais comme « 0 tunnel » (honnetete).
        source_errors.append({'source': 'guacamole:activeSessions',
                              'error': 'indisponible — API activeConnections injoignable (compte de service)'})
    else:
        for a in (guac.get('activeSessions') or []):
            tunnels.append({
                'username': a.get('username'),
                'connection': a.get('connection'),
                'protocol': a.get('protocol'),
                'source': a.get('source'),
                'remote_host': None,
                'start': a.get('start'),
                'active': True,
                'url': None,
                'logout_mechanism': 'iframe-slo',
            })

    # Filtrage par login : SSO sur le username Keycloak, tunnels sur le login du
    # tunnel Guacamole (il peut differer du login Keycloak : un rôle a perimetre ne
    # voit pas un tunnel dont le login n'est membre d'aucun de ses groupes ; un
    # role sans perimetre le voit s'il n'est membre d'aucun groupe reserve).
    sso = [e for e in sso if visible(e.get('username'))]
    tunnels = [t for t in tunnels if visible(t.get('username'))]
    overview = {
        'generatedAt': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'source': {'type': 'credentials-api', 'mode': 'projection'},
        'data': {'sso': sso, 'tunnels': tunnels},
        # La provenance affichee doit dire VRAI : les tunnels viennent de
        # l'historique JDBC, pas de l'API activeConnections — qui est aveugle aux
        # sessions lancees depuis le portail (mesure du 2026-08-11). Un libelle
        # inexact a coute une regression : on nomme la source reelle.
        'provenance': {'sso': 'keycloak:client-session-stats',
                       'tunnels': 'guacamole:connection_history(end_date IS NULL)'},
    }
    if source_errors:
        overview['sourceErrors'] = source_errors
    return jsonify(overview)


def guac_sessions_detail():
    """Sessions Guacamole natives (RDP/SSH), agrégées sur toutes les sources DB.

    UNE seule implémentation de lecture des sessions guacd, réutilisée par
    admin_sessions_stats (KPI dashboard) et par les endpoints objet
    /api/applications/guacamole-web/sessions et /api/users/<u>/sessions
    (routes/session_lifecycle.py). Retourne un dict :
      {active, total, byProtocol, activeSessions[], recent[]}  ou  {error}.
    « active » = sessions avec end_date IS NULL dans l'historique JDBC, FIABILISE
    par la fermeture des orphelins au deploy (pomeguac_guacamole ferme les end_date
    NULL demarres avant le boot de guacd). On N'utilise PLUS activeConnections
    (in-memory) : elle rate les tunnels lances par le portail (JSON-auth) et renvoie
    {} meme avec un tunnel guacd LIVE. `total` et `recent` restent lus dans l'historique."""
    from datetime import datetime, timezone
    try:
        total = 0
        recent = []
        conn_meta = {}  # connection_id (str) -> {name, protocol, source}
        for src in get_all_db_sources():
            conn = get_db_connection(src['db_info'])
            try:
                cur = conn.cursor()
                cur.execute("SELECT COUNT(*) AS n FROM guacamole_connection_history")
                total += cur.fetchone()['n']
                cur.execute("""SELECT h.username AS un, c.connection_name AS cn,
                                      h.start_date AS sd, h.end_date AS ed
                               FROM guacamole_connection_history h
                               JOIN guacamole_connection c ON c.connection_id = h.connection_id
                               ORDER BY h.start_date DESC LIMIT 10""")
                for row in cur.fetchall():
                    recent.append({
                        'username': row['un'], 'connection': row['cn'],
                        'start': row['sd'].isoformat() if row['sd'] else None,
                        'active': row['ed'] is None, 'source': src['name'],
                    })
                # Metadonnees des connexions (nom/protocole) pour enrichir les
                # sessions actives, qui ne portent que connectionIdentifier.
                cur.execute("SELECT connection_id, connection_name, protocol FROM guacamole_connection")
                for row in cur.fetchall():
                    conn_meta[str(row['connection_id'])] = {
                        'name': row['connection_name'], 'protocol': row['protocol'],
                        'source': src['name']}
            finally:
                conn.close()
        recent.sort(key=lambda x: x['start'] or '', reverse=True)

        # --- ACTIF : source = HISTORIQUE end_date IS NULL (fiabilisee) ---
        # On N'utilise PLUS activeConnections (in-memory guacd) : elle RATE les tunnels
        # lances via le portail (token JSON-auth) et renvoie {} meme avec un tunnel
        # guacd LIVE (verifie : ss montre guacd->RDP:3389 etabli, activeConnections
        # vide). Les orphelins (tunnels morts au restart guacd, qui surcomptaient
        # l'historique) sont fermes au deploy (pomeguac_guacamole ferme les end_date
        # NULL demarres avant le boot de guacd) -> end_date IS NULL = tunnels vivants.
        active_sessions = []
        byproto = {}
        for src in get_all_db_sources():
            conn = get_db_connection(src['db_info'])
            try:
                cur = conn.cursor()
                # username + connection_name sont DENORMALISES dans l'historique
                # (toujours presents, survivent a la suppression de la connexion). On
                # LEFT JOIN guacamole_connection UNIQUEMENT pour le protocole (NULL si
                # la connexion a ete supprimee) -> ne DROP jamais une session active.
                cur.execute("""SELECT h.username AS un, h.connection_name AS cn,
                                      c.protocol AS proto, h.start_date AS sd
                               FROM guacamole_connection_history h
                               LEFT JOIN guacamole_connection c ON c.connection_id = h.connection_id
                               WHERE h.end_date IS NULL
                               ORDER BY h.start_date DESC""")
                for row in cur.fetchall():
                    proto = row['proto']
                    byproto[proto] = byproto.get(proto, 0) + 1
                    active_sessions.append({
                        'username': row['un'], 'connection': row['cn'],
                        'protocol': proto, 'source': src['name'],
                        'start': row['sd'].isoformat() if row['sd'] else None,
                        'remoteHost': None,
                    })
            finally:
                conn.close()
        active_sessions.sort(key=lambda x: x['start'] or '', reverse=True)
        return {'active': len(active_sessions), 'total': total, 'byProtocol': byproto,
                'activeSessions': active_sessions, 'recent': recent[:10]}
    except Exception:
        logger.exception("sessions guacamole")
        return {'error': 'erreur Guacamole DB'}


def _infra_load_map():
    """Charge la carte d'infra rendue par Ansible. (cmap|None)."""
    import json as _json
    from config import INFRA_MAP_PATH
    try:
        with open(INFRA_MAP_PATH) as f:
            return _json.load(f)
    except Exception:
        logger.warning("infra: carte introuvable")
        return None


def _infra_agent_base(vm):
    """URL de l'agent host d'une VM : cœur via nom docker, satellites via IP."""
    from config import HOST_AGENT_URL, AGENT_PORT
    if not vm.get('hasAgent'):
        return None
    if vm.get('role') == 'core':
        return HOST_AGENT_URL
    ip = vm.get('ip')
    return 'http://%s:%d' % (ip, AGENT_PORT) if ip else None


# NOTE : la carte d'infrastructure enrichie de métriques perf live (CPU%, RAM%,
# disque/`/data`, conteneurs) N'EST PLUS servie ici. L'inventaire des VMs est
# unifié sur GET /api/vms (api-v2, REGISTRY = hôtes avec agent) : chaque VM
# joignable y porte désormais un bloc `metrics` (mêmes champs cpuLoadPct/memUsedPct/
# maxDisk/dataDisk/containerList) obtenu depuis son agent ; `metrics: null` si
# l'agent est injoignable. Une VM sans agent n'est pas requêtable => absente du
# modèle. Aucune URL `admin` ne subsiste (« admin » est un droit, pas un préfixe).


@admin_bp.route('/api/vms/<host>', methods=['GET'])
@verify_user_header
def admin_infra_containers(host):
    """Stats live par conteneur d'une VM (admins) : CPU%, mémoire, taille des
    volumes persistants (/data). Appel À LA DEMANDE (coûteux : `du`) — déclenché
    quand on focalise une VM dans la carte. Délègue à l'agent host de la VM."""
    if not ADMIN_GROUPS.intersection(request.groups):
        return jsonify({'error': 'Acces refuse'}), 403
    cmap = _infra_load_map()
    if cmap is None:
        return jsonify({'host': host, 'containers': [], 'error': 'carte indisponible'}), 200
    vm = next((v for v in cmap.get('vms', []) if v.get('host') == host), None)
    if not vm:
        return jsonify({'error': 'VM inconnue'}), 404
    base = _infra_agent_base(vm)
    if not base:
        return jsonify({'host': host, 'containers': []})
    groups_header = request.headers.get('X-Forwarded-Groups', '')
    try:
        r = http_requests.get(base.rstrip('/') + '/api/vms/' + host + '/agent/container-stats',
                              headers={'X-Forwarded-Groups': groups_header or ''}, timeout=25)
        if not r.ok:
            return jsonify({'host': host, 'containers': [], 'error': 'agent injoignable'}), 200
        data = (r.json() or {}).get('data') or {}
        return jsonify({'host': host, 'containers': data.get('containers') or []})
    except Exception:
        logger.warning("infra containers: agent injoignable (%s)", base)
        return jsonify({'host': host, 'containers': [], 'error': 'agent injoignable'}), 200


# ============================================================================
# GROUPE DEDIE D'UN UTILISATEUR (admin) : lister / vider en masse
# ============================================================================

_LOGIN_RE = re.compile(r'^[A-Za-z0-9._@-]{1,255}$')


def _resolve_source_db(source):
    """(db_info, src_name) pour une source nommee, ou (None, None) si inconnue."""
    for src in get_all_db_sources():
        if src['name'] == source:
            return src['db_info'], src['name']
    return None, None


def _find_user_group_id(cur, login):
    """ID du dossier dedie (connection_group_name = login, ORGANIZATIONAL) sans le
    creer. None si l'utilisateur n'a pas encore de dossier."""
    cur.execute(
        "SELECT connection_group_id FROM guacamole_connection_group "
        "WHERE connection_group_name = %s AND type = 'ORGANIZATIONAL' LIMIT 1",
        (login,),
    )
    row = cur.fetchone()
    return row['connection_group_id'] if row else None


@admin_bp.route('/api/users/<login>/connections', methods=['GET'])
@verify_user_header
def admin_list_user_connections(login):
    """Liste les connexions du dossier dedie d'un utilisateur. ADMIN (n'importe quel
    login) OU l'utilisateur lui-meme (SON propre dossier, self-service) : sert a
    piloter la copie/suppression en masse cote UI. ?source=local par defaut."""
    if not ADMIN_GROUPS.intersection(request.groups) and (login or '').lower() != (request.username or '').lower():
        return jsonify({'error': 'Acces refuse'}), 403
    if not _LOGIN_RE.match(login or ''):
        return jsonify({'error': 'login invalide'}), 400
    source = request.args.get('source', 'local')
    db_info, src_name = _resolve_source_db(source)
    if src_name is None:
        return jsonify({'error': f'source inconnue: {source}'}), 404

    conn = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()
        gid = _find_user_group_id(cur, login)
        if gid is None:
            return jsonify({'login': login, 'source': src_name, 'groupId': None, 'connections': []})
        # #17 : lister TOUT le sous-arbre du dossier user (copies en sous-dossiers)
        # + le chemin RELATIF de chaque connexion (pour visualiser l'arborescence
        # côté Nettoyage). relpath vide = racine du dossier user.
        cur.execute("""
            WITH RECURSIVE subtree AS (
                SELECT connection_group_id, ''::text AS relpath
                FROM guacamole_connection_group WHERE connection_group_id = %s
                UNION ALL
                SELECT g.connection_group_id,
                       CASE WHEN s.relpath = '' THEN g.connection_group_name
                            ELSE s.relpath || ' / ' || g.connection_group_name END
                FROM guacamole_connection_group g
                JOIN subtree s ON g.parent_id = s.connection_group_id
            )
            SELECT c.connection_id, c.connection_name, c.protocol, st.relpath AS folder
            FROM guacamole_connection c
            JOIN subtree st ON c.parent_id = st.connection_group_id
            ORDER BY st.relpath, c.connection_name
        """, (gid,))
        conns = [{
            'connectionId': r['connection_id'],
            'name': r['connection_name'],
            'protocol': (r['protocol'] or '').upper(),
            'folder': r['folder'] or '',
        } for r in cur.fetchall()]
        return jsonify({'login': login, 'source': src_name, 'groupId': gid, 'connections': conns})
    except Exception:
        logger.exception("admin_list_user_connections")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if conn:
            conn.close()


@admin_bp.route('/api/users/<login>/connections', methods=['DELETE'])
@verify_user_header
def admin_delete_user_connections(login):
    """Supprime EN MASSE les connexions du dossier dedie d'un utilisateur (ADMIN).
    Body (optionnel) :
      connection_ids: [int]  -> ne supprime QUE ces connexions (et seulement si
                                elles sont bien dans le dossier de l'user) ; absent
                                -> TOUTES les connexions du dossier.
      remove_group: bool     -> supprime aussi le dossier s'il devient vide.
    Purge les bindings/ownership v3 lies. ?source=local par defaut.
    ADMIN (n'importe quel login) OU l'utilisateur lui-meme (SON dossier)."""
    if not ADMIN_GROUPS.intersection(request.groups) and (login or '').lower() != (request.username or '').lower():
        return jsonify({'error': 'Acces refuse'}), 403
    if not _LOGIN_RE.match(login or ''):
        return jsonify({'error': 'login invalide'}), 400
    source = request.args.get('source', 'local')
    db_info, src_name = _resolve_source_db(source)
    if src_name is None:
        return jsonify({'error': f'source inconnue: {source}'}), 404

    body = request.get_json(silent=True) or {}
    ids_filter = body.get('connection_ids')
    remove_group = bool(body.get('remove_group', False))
    if ids_filter is not None:
        if not isinstance(ids_filter, list):
            return jsonify({'error': '"connection_ids" doit etre une liste'}), 400
        try:
            ids_filter = {int(x) for x in ids_filter}
        except (TypeError, ValueError):
            return jsonify({'error': 'connection_ids invalides'}), 400

    conn = None
    removed = []
    group_removed = False
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()
        gid = _find_user_group_id(cur, login)
        if gid is None:
            return jsonify({'login': login, 'source': src_name, 'removed': [], 'count': 0, 'groupRemoved': False})

        # #17 : les copies vivent en SOUS-DOSSIERS (jdupont/RDWEB/…) -> cibler tout
        # le SOUS-ARBRE du dossier user, pas seulement les enfants directs (sinon la
        # purge ne trouvait rien à supprimer). Jamais hors du dossier de l'user.
        cur.execute("""
            WITH RECURSIVE subtree AS (
                SELECT connection_group_id FROM guacamole_connection_group WHERE connection_group_id = %s
                UNION ALL
                SELECT g.connection_group_id FROM guacamole_connection_group g
                JOIN subtree s ON g.parent_id = s.connection_group_id
            )
            SELECT connection_group_id FROM subtree
        """, (gid,))
        subtree_gids = [r['connection_group_id'] for r in cur.fetchall()]
        cur.execute("SELECT connection_id FROM guacamole_connection WHERE parent_id = ANY(%s)", (subtree_gids,))
        group_ids = [r['connection_id'] for r in cur.fetchall()]
        targets = [c for c in group_ids if (ids_filter is None or c in ids_filter)]

        for cid in targets:
            cur.execute("DELETE FROM guacamole_connection_permission WHERE connection_id = %s", (cid,))
            cur.execute("DELETE FROM guacamole_connection_parameter WHERE connection_id = %s", (cid,))
            cur.execute("DELETE FROM guacamole_connection WHERE connection_id = %s", (cid,))
            removed.append(cid)

        # Purge COMPLÈTE (pas de filtre d'ids) : retirer aussi les SOUS-DOSSIERS
        # devenus vides (feuilles d'abord = ordre inverse du sous-arbre), puis le
        # dossier user s'il ne reste plus rien.
        if remove_group and ids_filter is None:
            for g in reversed(subtree_gids):
                cur.execute("SELECT 1 FROM guacamole_connection WHERE parent_id = %s LIMIT 1", (g,))
                if cur.fetchone():
                    continue
                cur.execute("SELECT 1 FROM guacamole_connection_group WHERE parent_id = %s LIMIT 1", (g,))
                if cur.fetchone():
                    continue
                cur.execute("DELETE FROM guacamole_connection_group_permission WHERE connection_group_id = %s", (g,))
                cur.execute("DELETE FROM guacamole_connection_group WHERE connection_group_id = %s", (g,))
                if g == gid:
                    group_removed = True

        conn.commit()
    except Exception:
        if conn:
            conn.rollback()
        logger.exception("admin_delete_user_connections")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if conn:
            conn.close()

    # Purge des bindings/ownership v3 (base credentials), post-commit, idempotent.
    for cid in removed:
        try:
            store.purge_connection(src_name, cid)
        except Exception:
            logger.exception("purge_connection post bulk-delete")

    logger.info(f"admin bulk-delete dossier {login} par {request.username}: {len(removed)} supprimee(s), groupe_supprime={group_removed}")
    return jsonify({'login': login, 'source': src_name, 'removed': removed,
                    'count': len(removed), 'groupRemoved': group_removed})


# ============================================
# RETENTION DES SECRETS (admin) : purge des comptes echus
# ============================================

@admin_bp.route('/api/admin/credentials/purge-expired', methods=['POST'])
@verify_user_header
def admin_purge_expired_credentials():
    """Detruit le secret des credentials dont le TTL de retention est depasse.

    Le TTL d'un credential est une duree de RETENTION : passe ce delai, le
    portail ne doit plus detenir le mot de passe. OpenBao perime deja la version
    a l'echeance (delete_version_after pose a l'ecriture), ce qui la rend
    illisible ; cette purge va au bout en detruisant toutes les versions
    (DELETE metadata), operation irreversible.

    Le compte lui-meme (label, login, tags, bindings) est CONSERVE : seul le
    secret disparait. L'utilisateur ressaisit son mot de passe au prochain
    lancement (409 credential_no_password).

    Query : apply=true pour executer. Sans apply, simulation (liste seule).
    Appelee par le cron d'hote (role pomeguac_credentials_api).
    """
    admin_err = _require_admin()
    if admin_err:
        return admin_err

    apply = request.args.get('apply', '').lower() in ('1', 'true', 'yes')
    try:
        result = store.purge_expired_secrets(apply=apply)
    except Exception:
        logger.exception("admin_purge_expired_credentials")
        return jsonify({'error': 'Erreur interne du serveur'}), 500

    logger.info("purge retention par %s : apply=%s, %d compte(s), %d erreur(s)",
                request.username, apply, len(result['purged']), len(result['errors']))
    return jsonify(result)
