#!/usr/bin/env python3
"""Cycle de vie des sessions : Keycloak dicte la duree, l'API l'observe et la force.

Principe :
  - Keycloak est l'AUTORITE. Les seuils viennent du realm (ssoSessionIdleTimeout,
    ssoSessionMaxLifespan), jamais d'une constante du portail.
  - L'API lit les sessions de l'utilisateur (start, lastAccess) et en deduit le
    temps restant avant expiration par inactivite et avant expiration absolue.
  - Le portail interroge cet etat, verrouille l'ecran et decompte.
  - A zero (ou sur ordre), l'API FORCE la deconnexion : elle demande a Keycloak de
    tuer TOUTES les sessions de l'utilisateur. Les clients (portail, Guacamole,
    LinShare...) perdent leur validite. Aucun backchannel n'est requis : la
    disparition de la session Keycloak est le signal commun.

Corollaire : une deconnexion constatee n'importe ou produit le meme effet, puisque
c'est la meme session Keycloak qui disparait.

Modele d'objets (une Session lie un User et une Application via un client Keycloak) :
  - Angle User :
      GET    /api/users/me/sessions         etat de MA session (poll IdleWarning)
      GET    /api/users/<username>/sessions sessions d'un user (admin ; self autorise)
      DELETE /api/users/<username>/sessions LA deconnexion (me = self ; autre = admin)
  - Angle Politique :
      GET/PUT /api/policy/session           seuils d'inactivite/verrou (admin)
  - Angle Application :
      GET /api/applications/<app>/sessions               sessions natives de l'app
      GET /api/applications/keycloak/clients/<c>/sessions sessions SSO d'un client KC

Le compte de service (client portal-api) porte `realm-admin` sur realm-management,
donc `manage-users` : il peut tuer les sessions. Verifie, pas suppose.
"""

import logging
import time

import re
import urllib.parse

from flask import Blueprint, jsonify, request, redirect, make_response
import requests as http_requests

from config import (KEYCLOAK_URL, KEYCLOAK_REALMS, FILESTASH_AGENT_URL,
                    FILESTASH_BASE_PATH, FILESTASH_COOKIE_MINUTES)
import credential_store
import openbao_store
from auth import verify_user_header, _require_admin, ADMIN_GROUPS
from db import get_db_connection, _ensure_settings_table
import session_trace
import roles

logger = logging.getLogger(__name__)

session_lifecycle_bp = Blueprint('session_lifecycle', __name__)

# Evenements CLIENT autorises a POST /api/session-events (telemetrie UI best-effort).
# Le serveur REFUSE tout event hors de cette liste blanche : le client ne dicte que
# le FAIT (une transition utile), jamais une identite, une provenance ni un type
# arbitraire. On ne journalise PAS l'activite DOM brute (fin de `activity`/`inactivity`) :
# seulement des transitions. Les evenements SERVEUR (forced_logout_server,
# policy_changed) sont emis directement par l'API, hors de cette liste.
_CLIENT_EVENT_TYPES = frozenset({
    'session_open', 'idle_warning', 'max_lifespan_warning', 'lock', 'unlock',
    'forced_logout', 'session_lost', 'logout_initiated', 'reconnect_initiated',
})

# Detail client borne : on ne fait pas du navigateur une source d'audit non
# controlee. Petit dict de scalaires courts (pas d'imbrication, pas de flood) ; les
# cles reservees (identite/provenance/horodatage, imposes serveur) sont refusees.
_DETAIL_MAX_KEYS = 12
_DETAIL_MAX_STR = 256
_DETAIL_RESERVED = frozenset({'username', 'ip', 'sessionid', 'provenance', 'timestamp',
                              'ts', 'message', 'source', 'client', 'event', 'type'})


def _bounded_detail(raw):
    """Filtre le detail fourni par le client : dict de scalaires courts uniquement,
    cles reservees (imposees serveur) retirees, imbrication rejetee, nombre de cles
    plafonne. Best-effort : ce qui ne rentre pas est ignore silencieusement."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        if len(out) >= _DETAIL_MAX_KEYS:
            break
        if not isinstance(k, str) or not k or len(k) > 64:
            continue
        if k.lower() in _DETAIL_RESERVED:
            continue
        if isinstance(v, bool) or v is None or isinstance(v, (int, float)):
            out[k] = v
        elif isinstance(v, str):
            out[k] = v[:_DETAIL_MAX_STR]
        # dict/list ignores : pas d'imbrication
    return out


def _caller_ip():
    """IP d'origine de l'appelant : premier maillon de X-Forwarded-For (pose par
    Kemp/HAProxy), repli sur remote_addr. None si indeterminable."""
    xff = request.headers.get('X-Forwarded-For', '')
    if xff:
        first = xff.split(',')[0].strip()
        if first:
            return first
    return request.remote_addr or None

# Cache des seuils du realm : ils ne changent qu'a la main, cote Keycloak.
_realm_cache = {}          # realm -> {'idle': s, 'max': s, 'at': epoch}
_REALM_TTL = 300

# ---------------------------------------------------------------------------
# Seuils PORTAIL (distincts des timeouts Keycloak, plus agressifs).
# Keycloak reste l'autorite pour l'expiration absolue et « session morte
# ailleurs ». Le portail impose EN PLUS un verrou d'inactivite :
#   - inactivity_lock_secs : inactivite (temps depuis lastAccess) au-dela de
#     laquelle l'ecran se verrouille ;
#   - lock_countdown_secs  : duree du decompte affiche avant deconnexion forcee.
# Persistes dans pomeguac_settings (base portail), editables par l'admin.
# ---------------------------------------------------------------------------
_KEY_INACT = 'session_inactivity_lock_secs'
_KEY_COUNT = 'session_lock_countdown_secs'
_DEFAULT_INACT = 300     # 5 min
_DEFAULT_COUNT = 120     # 2 min
_INACT_MIN, _INACT_MAX = 60, 3600
_COUNT_MIN, _COUNT_MAX = 15, 600


def _get_session_config():
    """(inactivity_lock_secs, lock_countdown_secs, meta) depuis pomeguac_settings.
    meta = {'updated_at', 'updated_by'} de la cle la plus recemment modifiee."""
    conn = cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        _ensure_settings_table(cur)
        conn.commit()
        cur.execute("SELECT key, value, updated_at, updated_by FROM pomeguac_settings "
                    "WHERE key IN (%s, %s)", (_KEY_INACT, _KEY_COUNT))
        rows = {r['key']: r for r in cur.fetchall()}

        def _v(k, d):
            r = rows.get(k)
            try:
                return int(r['value']) if r else d
            except (TypeError, ValueError):
                return d

        inact = _v(_KEY_INACT, _DEFAULT_INACT)
        count = _v(_KEY_COUNT, _DEFAULT_COUNT)
        meta = {'updated_at': None, 'updated_by': None}
        newest = None
        for r in rows.values():
            ua = r.get('updated_at')
            if ua and (newest is None or ua > newest):
                newest = ua
                meta = {'updated_at': ua.isoformat(), 'updated_by': r.get('updated_by')}
        return inact, count, meta
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def _svc_headers():
    """En-tetes admin Keycloak. None si le compte de service est indisponible :
    on ne devine pas, l'appelant renvoie une erreur explicite."""
    from routes.keycloak import get_keycloak_service_token
    token = get_keycloak_service_token()
    return {'Authorization': f'Bearer {token}'} if token else None


def _realm_timeouts(realm, hdr):
    """(ssoSessionIdleTimeout, ssoSessionMaxLifespan) en secondes, depuis Keycloak.
    C'est Keycloak qui dicte la duree de session : aucune valeur par defaut ici."""
    c = _realm_cache.get(realm)
    if c and (time.time() - c['at']) < _REALM_TTL:
        return c['idle'], c['max']
    r = http_requests.get(f"{KEYCLOAK_URL}/admin/realms/{realm}", headers=hdr, timeout=10)
    if not r.ok:
        return None, None
    d = r.json()
    idle = d.get('ssoSessionIdleTimeout')
    mx = d.get('ssoSessionMaxLifespan')
    if idle is None or mx is None:
        return None, None
    _realm_cache[realm] = {'idle': int(idle), 'max': int(mx), 'at': time.time()}
    return int(idle), int(mx)


def _find_user(realm, username, hdr):
    """userId Keycloak d'un username exact. None si absent."""
    r = http_requests.get(f"{KEYCLOAK_URL}/admin/realms/{realm}/users",
                          headers=hdr, params={'username': username, 'exact': 'true'},
                          timeout=10)
    if not (r.ok and r.json()):
        return None
    return r.json()[0].get('id')


def _user_sessions(realm, user_id, hdr):
    """Sessions SSO d'un utilisateur : start et lastAccess en millisecondes."""
    r = http_requests.get(f"{KEYCLOAK_URL}/admin/realms/{realm}/users/{user_id}/sessions",
                          headers=hdr, timeout=10)
    return r.json() if r.ok else []


def _client_uuid(realm, client_id, hdr):
    r = http_requests.get(f"{KEYCLOAK_URL}/admin/realms/{realm}/clients",
                          headers=hdr, params={'clientId': client_id}, timeout=10)
    if not (r.ok and r.json()):
        return None
    return r.json()[0].get('id')


def _enrich_kc_session(s, realm, mx, budget, lock_count, now_ms):
    """Enrichit une session KC brute (start/lastAccess ms) en objet Session portail :
    inactivite, temps restant (min du budget d'inactivite et de l'expiration
    absolue), etat verrou. Forme commune a toutes les vues de sessions SSO."""
    start = int(s.get('start') or 0)
    last = int(s.get('lastAccess') or 0)
    inactivity = (now_ms - last) // 1000 if last else None
    inact_left = (budget - inactivity) if inactivity is not None else None
    max_left = (mx - (now_ms - start) // 1000) if (mx and start) else None
    remaining = None
    if inact_left is not None and max_left is not None:
        remaining = min(inact_left, max_left)
    elif inact_left is not None:
        remaining = inact_left
    return {
        'username': s.get('username'), 'userId': s.get('userId'),
        'sessionId': s.get('id'), 'realm': realm,
        'start': start, 'lastAccess': last,
        'ipAddress': s.get('ipAddress'),
        'inactivitySecs': inactivity, 'remainingSecs': remaining,
        'locked': (remaining is not None and remaining <= lock_count),
        'clients': sorted(set((s.get('clients') or {}).values())),
    }


def _expiry_for(username):
    """Temps restant avant deconnexion, pour l'utilisateur donne.

    Renvoie (payload, http_status). Le restant est celui de la session qui EXPIRE
    LE PLUS TOT (min des restants) : verrou conservateur cote portail. Pour une
    session donnee, deux bornes se combinent (on prend la plus proche) :
      - INACTIVITE PORTAIL : budget = inactivity_lock_secs + lock_countdown_secs ;
        `remainingSecs` decroit avec le temps depuis lastAccess et remonte des que
        Keycloak voit une activite (le verrou se leve alors seul) ;
      - EXPIRATION ABSOLUE Keycloak (ssoSessionMaxLifespan).
    Le front verrouille quand remainingSecs <= lockCountdownSecs.
    """
    hdr = _svc_headers()
    if not hdr:
        return {'error': 'compte de service Keycloak indisponible',
                'code': 'keycloak_unavailable'}, 503

    inact_lock, lock_count, _meta = _get_session_config()
    inact_budget = inact_lock + lock_count

    now_ms = int(time.time() * 1000)
    best = None
    for realm in KEYCLOAK_REALMS:
        idle, mx = _realm_timeouts(realm, hdr)
        if idle is None:
            continue
        uid = _find_user(realm, username, hdr)
        if not uid:
            continue
        for s in _user_sessions(realm, uid, hdr):
            start = int(s.get('start') or 0)
            last = int(s.get('lastAccess') or 0)
            if not start or not last:
                continue
            inactivity = (now_ms - last) // 1000
            inact_left = inact_budget - inactivity
            max_left = mx - (now_ms - start) // 1000
            left = min(inact_left, max_left)
            cand = {
                'sessionId': s.get('id'), 'realm': realm, 'userId': uid,
                'inactivitySecs': inactivity,
                'inactivityRemainingSecs': inact_left, 'maxRemainingSecs': max_left,
                'remainingSecs': left,
                'inactivityLockSecs': inact_lock, 'lockCountdownSecs': lock_count,
                'maxLifespanSecs': mx,
                # Apps OIDC attachees a cette session SSO (guacamole, vaultwarden,
                # linshare...) : « sur quelles applis suis-je connecte ».
                'clients': sorted(set((s.get('clients') or {}).values())),
            }
            if best is None or cand['remainingSecs'] < best['remainingSecs']:
                best = cand

    if best is None:
        # Aucune session Keycloak : elle a expire, ou l'utilisateur s'est deconnecte
        # depuis une autre application. Le portail doit se verrouiller et forcer.
        return {'username': username, 'active': False, 'remainingSecs': 0,
                'inactivityRemainingSecs': 0, 'maxRemainingSecs': 0,
                'inactivityLockSecs': inact_lock, 'lockCountdownSecs': lock_count}, 200

    best.update({'username': username, 'active': True})
    # Sessions ACTIVES de l'utilisateur : une session ouverte = activite REELLE.
    # Le verrou d'inactivite du portail (IdleWarning) rearme son timer tant que
    # activeTunnels > 0 -> plus de deconnexion pendant qu'on travaille ailleurs que
    # dans l'onglet du portail. Deux portes, deux sources DISTINCTES :
    #   - Guacamole local : activeConnections (etat in-memory de guacamole-web) ;
    #   - navigateur ephemere : le carnet du portail, seul a les connaitre (le
    #     Guacamole du bastion est en json-auth, sans compte admin a interroger).
    # Best-effort : une source indisponible n'annule pas l'autre ; si AUCUNE ne
    # repond, le champ est omis et le front retombe sur l'inactivite DOM.
    total = None
    try:
        from guacamole import count_user_tunnels
        n = count_user_tunnels(username)
        if n is not None:
            total = n
    except Exception:
        pass
    try:
        import db as _db
        total = (total or 0) + _db.bastion_selfservice_count(username)
    except Exception:
        pass
    if total is not None:
        best['activeTunnels'] = total
    return best, 200


def revoke_filestash(username):
    """Couche Filestash de la cascade : revoque les sessions de `username` via l'agent de
    la VM Filestash (capability app-proxy, route du plugin de session). Autorisation par
    liste d'IP de l'agent, comme l'agent acme : le coeur ne joint jamais Filestash en
    direct. Retourne None si Filestash n'est pas configure (couche absente), sinon
    {'assessed', 'revoked'} ; injoignable ou reponse inattendue = assessed False, jamais
    « 0 revoquee » suppose."""
    if not FILESTASH_AGENT_URL:
        return None
    url = FILESTASH_AGENT_URL + '/api/applications/filestash/api/internal/revoke'
    try:
        r = http_requests.post(url, json={'login': username}, timeout=4)
        if r.status_code == 200 and (r.json() or {}).get('status') == 'ok':
            return {'assessed': True, 'revoked': True}
    except Exception:
        logger.warning("cascade filestash %s: agent injoignable", username, exc_info=True)
    return {'assessed': False, 'revoked': False}


_FS_LABEL_RE = re.compile(r'^[A-Za-z0-9_. -]{1,40}$')
_FS_COOKIE_CHUNK = 3800  # token.COOKIE_MAX_SIZE de Filestash : un jeton long est coupe en auth, auth1, ...


def _fs_path(raw):
    """Chemin relatif au partage : '/a/b/' ; None si invalide (traversee, controle, trop long).
    Les segments vides et '.' sont ignores ('.' et './' valent la racine)."""
    raw = raw or '/'
    if len(raw) > 1024 or '\\' in raw or any(ord(c) < 32 for c in raw):
        return None
    parts = [x for x in raw.split('/') if x not in ('', '.')]
    if '..' in parts:
        return None
    return '/' + '/'.join(parts) + ('/' if parts else '')


@session_lifecycle_bp.route('/api/applications/filestash/open/<label>', defaults={'rest': ''}, methods=['GET'])
@session_lifecycle_bp.route('/api/applications/filestash/open/<label>/<path:rest>', methods=['GET'])
@verify_user_header
def open_filestash_session(label, rest):
    """Ouvre la session Filestash de l'utilisateur sur un partage puis redirige vers le dossier.
    URL : /api/applications/filestash/open/<connexion>/<dossier...> (le dossier est dans le chemin,
    pas dans la query : un WAF prend un chemin de fichier en parametre pour une traversee).
    Contrat : openapi.yaml, openFilestashSession. Aucun repli : chaque indisponibilite est un code
    explicite. Le mot de passe n'est jamais journalise."""
    if not FILESTASH_AGENT_URL:
        return jsonify({'error': 'Filestash non configure', 'code': 'not_configured'}), 503
    path = _fs_path(rest)
    if not _FS_LABEL_RE.match(label) or path is None:
        return jsonify({'error': 'connexion ou chemin invalide', 'code': 'bad_request'}), 400
    username = request.username
    try:
        login, password = credential_store.get_default_decrypted(username)
    except openbao_store.OpenBaoError as e:
        logger.error("filestash open %s: coffre indisponible: %s", username, e)
        return jsonify({'error': 'Coffre indisponible', 'code': 'vault_unavailable'}), 503
    if not login or not password:
        return jsonify({'error': 'Aucun credential AD depose', 'code': 'no_credential'}), 404
    # Le domaine est fige par la connexion : on ne garde que le nom de compte (DOMAINE\\x ou x@domaine).
    login = login.split('\\')[-1].split('@')[0]

    url = FILESTASH_AGENT_URL + '/api/applications/filestash/api/internal/open'
    try:
        r = http_requests.post(url, json={'connection': label, 'username': login, 'password': password,
                                          'path': path}, timeout=20)
    except Exception:
        logger.warning("filestash open %s: agent injoignable", username, exc_info=True)
        session_trace.record('filestash_open_unavailable', username=username, client='oauth2-proxy',
                             ip=_caller_ip(), detail={'connection': label})
        return jsonify({'error': 'Filestash injoignable', 'code': 'upstream_unreachable'}), 503
    try:
        body = r.json() or {}
    except ValueError:
        body = {}
    token = ((body.get('result') or {}).get('authorization')
             if r.status_code == 200 and body.get('status') == 'ok' else None)
    if not token:
        logger.info("filestash open %s: refus HTTP %s", username, r.status_code)
        session_trace.record('filestash_open_refused', username=username, client='oauth2-proxy',
                             ip=_caller_ip(), detail={'connection': label, 'status': r.status_code})
        return jsonify({'error': "Filestash a refuse l'ouverture (identifiants ou droits)",
                        'code': 'filestash_refused'}), 403

    resp = make_response(redirect(FILESTASH_BASE_PATH + '/files' + urllib.parse.quote(path), code=302))
    for i in range(0, len(token), _FS_COOKIE_CHUNK):
        n = i // _FS_COOKIE_CHUNK
        resp.set_cookie('auth' if n == 0 else 'auth%d' % n, token[i:i + _FS_COOKIE_CHUNK],
                        max_age=FILESTASH_COOKIE_MINUTES * 60, path=FILESTASH_BASE_PATH + '/api/',
                        secure=True, httponly=True, samesite='Strict')
    session_trace.record('filestash_session_opened', username=username, client='oauth2-proxy',
                         ip=_caller_ip(), detail={'connection': label})
    return resp


def _do_force_logout(username, hdr):
    """Tue TOUTES les sessions SSO Keycloak de `username` (users/{id}/logout).
    Capture AVANT le kill les clients OIDC attaches (apps ou l'utilisateur avait une
    session : guacamole, vaultwarden, linshare...) pour la trace/le rapport — apres
    le kill ils ne sont plus lisibles. Renvoie (killed_list, apps:list, err_or_None,
    session_start_ms|None). NB : tuer la session SSO coupe l'AUTHENTIFICATION de ces
    apps ; leur session LOCALE (token Guacamole, cookie Vaultwarden/LinShare) peut
    survivre jusqu'a revalidation — on ne pretend donc pas les avoir closes,
    seulement le SSO."""
    killed = []
    apps = set()
    # Le plus recent `start` (ms) toutes sessions/realms confondus, capture AVANT le
    # kill (comme les clients) — sert a calculer la duree de session au logout,
    # meme mecanisme que _maybe_record_login au login.
    youngest_start = None
    for realm in KEYCLOAK_REALMS:
        uid = _find_user(realm, username, hdr)
        if not uid:
            continue
        # Clients attaches AVANT le kill (sinon plus rien a lire apres).
        try:
            for s in _user_sessions(realm, uid, hdr):
                for c in (s.get('clients') or {}).values():
                    if c:
                        apps.add(c)
                start = int(s.get('start') or 0)
                if start and (youngest_start is None or start > youngest_start):
                    youngest_start = start
        except Exception:
            pass
        r = http_requests.post(f"{KEYCLOAK_URL}/admin/realms/{realm}/users/{uid}/logout",
                               headers=hdr, timeout=10)
        if r.ok or r.status_code == 204:
            killed.append({'realm': realm, 'userId': uid})
        else:
            logger.error("logout force %s@%s -> HTTP %s", username, realm, r.status_code)
            return killed, sorted(apps), ({'error': f'Keycloak a refuse la deconnexion (HTTP {r.status_code})',
                             'code': 'keycloak_refused'}, 502), None
    # Trace : deconnexion forcee cote serveur (SSO tue), avec les apps couvertes.
    _by = None
    try:
        _by = getattr(request, 'username', None)
    except Exception:
        _by = None
    # Fermer le navigateur jetable de l'utilisateur : sinon, sur un poste partagé,
    # le suivant retombe sur la session laissée ouverte (usurpation). Best-effort,
    # ne bloque jamais la déconnexion.
    _kiosk = None
    try:
        from routes.bastion import close_self_bastion
        _kiosk = close_self_bastion(username)
    except Exception:
        logger.warning("force_logout: fermeture du navigateur jetable impossible pour %s", username, exc_info=True)
    session_trace.record('forced_logout_server', username=username, client='oauth2-proxy',
                         ip=_caller_ip(),
                         detail={'via': 'api', 'realms': len(killed), 'apps': sorted(apps),
                                 'by': _by, 'kioskClosed': _kiosk, 'sessionStart': youngest_start})
    return killed, sorted(apps), None, youngest_start


def _client_user_sessions(client_id):
    """(payload, status) : sessions SSO portees par un client Keycloak (tous users).

    Parcourt les user-sessions du client (pagine), chacune enrichie en objet
    Session portail. `client_id` inconnu d'un realm => ce realm est ignore
    (liste vide, pas d'erreur : une app sans client OIDC connu n'a pas de session).
    """
    hdr = _svc_headers()
    if not hdr:
        return {'error': 'compte de service Keycloak indisponible',
                'code': 'keycloak_unavailable'}, 503
    inact_lock, lock_count, _meta = _get_session_config()
    budget = inact_lock + lock_count
    now_ms = int(time.time() * 1000)
    out = []
    for realm in KEYCLOAK_REALMS:
        _idle, mx = _realm_timeouts(realm, hdr)
        cu = _client_uuid(realm, client_id, hdr)
        if not cu:
            continue
        first = 0
        while True:
            r = http_requests.get(
                f"{KEYCLOAK_URL}/admin/realms/{realm}/clients/{cu}/user-sessions",
                headers=hdr, params={'first': first, 'max': 100}, timeout=10)
            if not r.ok:
                break
            batch = r.json()
            if not batch:
                break
            for s in batch:
                out.append(_enrich_kc_session(s, realm, mx, budget, lock_count, now_ms))
            if len(batch) < 100:
                break
            first += 100
    out.sort(key=lambda x: (x['remainingSecs'] if x['remainingSecs'] is not None else 1 << 30))
    return {'client': client_id, 'sessions': out,
            'config': {'inactivity_lock_secs': inact_lock, 'lock_countdown_secs': lock_count}}, 200


# ===========================================================================
# ANGLE USER
# ===========================================================================

@session_lifecycle_bp.route('/api/users/me/sessions', methods=['GET'])
@verify_user_header
def my_sessions():
    """Etat de MA session SSO (poll IdleWarning). Combien de temps a-t-elle encore
    a vivre ? `active: false` = la session Keycloak n'existe plus : le portail doit
    verrouiller et forcer, quelle que soit la cause (inactivite, expiration, logout
    depuis une autre app)."""
    payload, status = _expiry_for(request.username)
    return jsonify(payload), status


@session_lifecycle_bp.route('/api/users/<username>/sessions', methods=['GET'])
@verify_user_header
def user_sessions_view(username):
    """Sessions actives d'un utilisateur (admin ; self autorise) :
    - SSO : sessions Keycloak, avec les clients (= applications ou il est connecte),
      inactivite, restant, etat verrou ;
    - Guacamole : sessions RDP/SSH natives en cours pour ce username.
    Un appelant non-admin ne peut interroger que son propre username (403 sinon)."""
    username = (username or '').strip()
    if username == 'me':
        username = request.username
    if not username:
        return jsonify({'error': 'username requis'}), 400
    is_admin = bool(ADMIN_GROUPS.intersection(request.groups))
    if not is_admin and username.lower() != (request.username or '').lower():
        return jsonify({'error': 'Acces refuse'}), 403
    hdr = _svc_headers()
    if not hdr:
        return jsonify({'error': 'compte de service Keycloak indisponible',
                        'code': 'keycloak_unavailable'}), 503
    inact_lock, lock_count, _meta = _get_session_config()
    budget = inact_lock + lock_count
    now_ms = int(time.time() * 1000)
    sso = []
    for realm in KEYCLOAK_REALMS:
        _idle, mx = _realm_timeouts(realm, hdr)
        uid = _find_user(realm, username, hdr)
        if not uid:
            continue
        for s in _user_sessions(realm, uid, hdr):
            e = _enrich_kc_session(s, realm, mx, budget, lock_count, now_ms)
            e['username'] = e['username'] or username
            e['userId'] = uid  # /users/{id}/sessions n'inclut pas userId
            sso.append(e)
    sso.sort(key=lambda x: (x['remainingSecs'] if x['remainingSecs'] is not None else 1 << 30))
    # Sessions RDP/SSH Guacamole de cet utilisateur (memes sources, filtre username).
    from routes.admin import guac_sessions_detail
    guac_all = guac_sessions_detail()
    guac = [s for s in guac_all.get('activeSessions', [])
            if (s.get('username') or '').lower() == username.lower()]
    return jsonify({'username': username, 'active': bool(sso or guac),
                    'sso': sso, 'guacamole': guac,
                    'config': {'inactivity_lock_secs': inact_lock,
                               'lock_countdown_secs': lock_count}}), 200


@session_lifecycle_bp.route('/api/users/<username>/sessions', methods=['DELETE'])
@verify_user_header
def user_sessions_delete(username):
    """DECONNEXION — l'unique voie. Tue TOUTES les sessions SSO Keycloak de
    `username` (donc tous les clients OIDC : portail, Guacamole, LinShare,
    Vaultwarden...). Aucun backchannel : la disparition de la session KC suffit.

    `me` autorise pour soi (tout utilisateur authentifie) ; l'admin deconnecte
    n'importe qui ; un titulaire de sessions.terminate peut deconnecter un tiers
    UNIQUEMENT si la cible n'est pas elle-meme admin (verifie via ses groupes
    Keycloak reels, pas ceux de l'appelant). Le nettoyage navigateur (token Guacamole, cookie
    oauth2-proxy) se fera a la prochaine requete, invalidee faute de session.
    Action journalisee."""
    username = (username or '').strip()
    if username == 'me':
        username = request.username
    if not username:
        return jsonify({'error': 'username requis'}), 400
    is_self = (username.lower() == (request.username or '').lower())
    is_admin = bool(ADMIN_GROUPS.intersection(request.groups))
    if not is_self and not is_admin:
        refus = roles.require_capability('sessions.terminate')
        if refus:
            return refus
    hdr = _svc_headers()
    if not hdr:
        return jsonify({'error': 'compte de service Keycloak indisponible',
                        'code': 'keycloak_unavailable'}), 503
    if not is_self and not is_admin:
        try:
            cible = roles.resolve_user(username)
        except roles.KeycloakUnavailable:
            return jsonify({'error': 'compte de service Keycloak indisponible',
                            'code': 'keycloak_unavailable'}), 503
        # Perimetre (regle de visibilite) : introuvable = 404, hors perimetre =
        # 403 out_of_scope ; aucune session n'est alors touchee.
        if cible is None:
            return roles.target_not_found()
        if not roles.target_visible(cible['groups']):
            return roles.out_of_scope()
        if ADMIN_GROUPS.intersection(cible['groups']):
            return jsonify({'error': "Reserve a l'admin pour deconnecter un compte administrateur",
                            'code': 'forbidden'}), 403
    killed, apps, err, session_start = _do_force_logout(username, hdr)
    if err:
        logger.warning("logout %s -> %s par %s (ECHEC)", username,
                       err[0].get('code'), request.username)
        return jsonify(err[0]), err[1]

    # Couche 2 de la cascade : fermeture des TUNNELS guacd de l'utilisateur (le kill
    # SSO ne coupe pas le tunnel deja ouvert). FRONTIERE : on ferme le tunnel guacd,
    # PAS la session RDS en aval (serveur RDS). API admin indispo -> tunnels non
    # rapportes fermes (pas de supposition).
    tunnels = {'closed': 0, 'failed': [], 'assessed': False}
    try:
        from guacamole import close_user_tunnels
        res = close_user_tunnels(username)
        if res is None:
            # API admin Guacamole indisponible : on NE SAIT PAS si des tunnels
            # vivent encore. On le TRACE au lieu de supposer "0 fermé".
            session_trace.record('tunnel_close_unavailable', username=username,
                                 client='oauth2-proxy', ip=_caller_ip(),
                                 detail={'reason': 'guac_admin_unavailable'})
        else:
            closed, failed = res
            tunnels = {'closed': closed, 'failed': failed, 'assessed': True}
            for _ in range(closed):
                session_trace.record('tunnel_closed', username=username, client='oauth2-proxy',
                                     ip=_caller_ip(), detail={'via': 'logout_cascade'})
            for uid in failed:
                session_trace.record('tunnel_close_failed', username=username,
                                     client='oauth2-proxy', ip=_caller_ip(),
                                     detail={'tunnel': uid})
    except Exception:
        logger.warning("cascade tunnels %s: echec", username, exc_info=True)

    # Couche 3 : sessions Filestash (cookie chiffre sans etat serveur : le kill SSO ne
    # l'invalide pas). Absente si Filestash n'est pas configure.
    filestash = revoke_filestash(username)
    if filestash is not None:
        session_trace.record('filestash_session_revoked' if filestash['revoked']
                             else 'filestash_revoke_unavailable',
                             username=username, client='oauth2-proxy', ip=_caller_ip(),
                             detail={'via': 'logout_cascade'})

    # Fin de cascade : etat autoritatif de la cloture en Log (pas un agregat objet).
    session_trace.record('logout_completed', username=username, client='oauth2-proxy',
                         ip=_caller_ip(),
                         detail={'sso_realms': len(killed), 'tunnels_closed': tunnels['closed'],
                                 'by': (None if is_self else request.username),
                                 'sessionStart': session_start})
    if is_self:
        logger.info("logout force %s (self) : %d realm(s), %d tunnel(s)",
                    username, len(killed), tunnels['closed'])
    else:
        logger.info("ADMIN logout : %s a deconnecte %s (%d realm(s), %d tunnel(s))",
                    request.username, username, len(killed), tunnels['closed'])
    # Compte-rendu de MUTATION conforme au contrat (openapi-global terminateMySession) :
    # sso + tunnels (couche portail) + rds hors perimetre. PAS un objet Session agrege.
    out = {'sso': {'killed': len(killed), 'realms': len(killed), 'clients': apps},
           'tunnels': tunnels, 'rds': 'out_of_scope'}
    if filestash is not None:
        out['filestash'] = filestash
    return jsonify(out), 200


# ===========================================================================
# ANGLE POLITIQUE (seuils d'inactivite/verrou)
# ===========================================================================

@session_lifecycle_bp.route('/api/policy/session', methods=['GET'])
@verify_user_header
def policy_session_get():
    """Seuils portail d'inactivite/verrou (admin). Expose aussi les seuils Keycloak
    (idle/max du realm) a titre indicatif, plus les bornes de validation."""
    deny = _require_admin()
    if deny:
        return deny
    inact, count, meta = _get_session_config()
    kc = {}
    hdr = _svc_headers()
    if hdr and KEYCLOAK_REALMS:
        idle, mx = _realm_timeouts(KEYCLOAK_REALMS[0], hdr)
        kc = {'realm': KEYCLOAK_REALMS[0], 'idleTimeoutSecs': idle, 'maxLifespanSecs': mx}
    return jsonify({
        'inactivity_lock_secs': inact, 'lock_countdown_secs': count,
        'updated_at': meta['updated_at'], 'updated_by': meta['updated_by'],
        'bounds': {'inactivity': [_INACT_MIN, _INACT_MAX], 'countdown': [_COUNT_MIN, _COUNT_MAX]},
        'keycloak': kc,
    })


@session_lifecycle_bp.route('/api/policy/session', methods=['PUT'])
@verify_user_header
def policy_session_set():
    """Met a jour les seuils portail (admin). Body: {inactivity_lock_secs, lock_countdown_secs}."""
    deny = _require_admin()
    if deny:
        return deny
    body = request.get_json(silent=True) or {}
    updates = []
    for key, field, lo, hi in ((_KEY_INACT, 'inactivity_lock_secs', _INACT_MIN, _INACT_MAX),
                               (_KEY_COUNT, 'lock_countdown_secs', _COUNT_MIN, _COUNT_MAX)):
        if field not in body:
            continue
        try:
            v = int(body[field])
        except (TypeError, ValueError):
            return jsonify({'error': f'{field} invalide (entier attendu)'}), 422
        if v < lo or v > hi:
            return jsonify({'error': f'{field} hors bornes [{lo}, {hi}]'}), 422
        updates.append((key, v))
    if not updates:
        return jsonify({'error': 'aucun parametre valide fourni'}), 400
    conn = cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        _ensure_settings_table(cur)
        for key, v in updates:
            cur.execute("""INSERT INTO pomeguac_settings (key, value, updated_at, updated_by)
                           VALUES (%s, %s, CURRENT_TIMESTAMP, %s)
                           ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value,
                             updated_at = EXCLUDED.updated_at, updated_by = EXCLUDED.updated_by""",
                        (key, str(v), request.username))
        conn.commit()
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
    logger.info("config sessions maj par %s : %s", request.username,
                ', '.join(f'{k}={v}' for k, v in updates))
    inact, count, meta = _get_session_config()
    # Trace : changement de politique d'inactivite/verrou (nouvelles valeurs).
    session_trace.record('policy_changed', username=request.username, client='portal',
                         ip=_caller_ip(),
                         detail={'inactivity_lock_secs': inact, 'lock_countdown_secs': count})
    return jsonify({'inactivity_lock_secs': inact, 'lock_countdown_secs': count,
                    'updated_at': meta['updated_at'], 'updated_by': meta['updated_by']})


# ===========================================================================
# ANGLE APPLICATION
# ===========================================================================

@session_lifecycle_bp.route('/api/applications/<app>/sessions', methods=['GET'])
@verify_user_header
def app_sessions(app):
    """Sessions natives d'une application (admin).
    - `guacamole-web` : sessions RDP/SSH guacd (via guac_sessions_detail) ;
    - autres apps : sessions SSO portees par le client Keycloak de meme nom si
      resolvable, liste vide sinon."""
    deny = _require_admin()
    if deny:
        return deny
    if app == 'guacamole-web':
        from routes.admin import guac_sessions_detail
        return jsonify({'app': app, **guac_sessions_detail()}), 200
    payload, status = _client_user_sessions(app)
    payload['app'] = app
    return jsonify(payload), status


@session_lifecycle_bp.route('/api/applications/keycloak/clients/<client>/sessions', methods=['GET'])
@verify_user_header
def kc_client_sessions(client):
    """Sessions SSO portees par un client Keycloak donne (admin), tous utilisateurs.
    C'est la vue « qui est connecte » d'une porte OIDC : pour le client d'auth du
    portail (oauth2-proxy), c'est l'ensemble des sessions du portail."""
    deny = _require_admin()
    if deny:
        return deny
    payload, status = _client_user_sessions(client)
    return jsonify(payload), status


# ===========================================================================
# TRACE DES EVENEMENTS DE SESSION (telemetrie UI -> ligne de log rsyslog)
# La LECTURE se fait via GET /api/logs?category=session (api-v2), pas ici.
# ===========================================================================

# En deça de ce seuil, une session Keycloak est consideree comme un LOGIN reel
# (et non un rechargement de page sur une session preexistante).
_LOGIN_FRESH_SECS = 150


def _maybe_record_login(username, ip):
    """Journalise un `login` SERVEUR-AUTORITATIF si l'utilisateur a une session
    Keycloak demarree tres recemment. Distinct de `session_open` (montage de page
    cote client, emis a CHAQUE chargement — y compris un rechargement zombie sans
    ré-auth). Le navigateur ne peut ni fabriquer ni simuler ce `login` : il derive
    du `start` reel de la session KC lu via le compte de service. Best-effort,
    silencieux si KC est indisponible ou si aucune session fraiche n'existe."""
    try:
        hdr = _svc_headers()
        if not hdr:
            return
        now_ms = int(time.time() * 1000)
        youngest = None
        youngest_clients = []
        for realm in KEYCLOAK_REALMS:
            uid = _find_user(realm, username, hdr)
            if not uid:
                continue
            for s in _user_sessions(realm, uid, hdr):
                start = int(s.get('start') or 0)
                if start and (youngest is None or start > youngest):
                    youngest = start
                    youngest_clients = sorted(set((s.get('clients') or {}).values()))
        if youngest is None:
            return
        age = (now_ms - youngest) // 1000
        if 0 <= age <= _LOGIN_FRESH_SECS:
            # clients = apps OIDC attachees a la connexion (« sur quelles applis »).
            session_trace.record('login', username=username, client='oauth2-proxy', ip=ip,
                                 detail={'sessionStart': youngest, 'ageSecs': age,
                                         'clients': youngest_clients})
    except Exception:
        logger.debug("maybe_record_login %s : échec silencieux", username, exc_info=True)


@session_lifecycle_bp.route('/api/session-events', methods=['POST'])
@verify_user_header
def session_events_post():
    """Ingestion de TELEMETRIE UI best-effort : le navigateur signale une transition
    de session, le serveur l'emet comme une ligne de log (category=session) vers
    rsyslog. PAS une ressource, PAS un stockage.

    Le client ne fournit que `event` (liste blanche _CLIENT_EVENT_TYPES) et un
    `detail` BORNE (scalaires courts, cles reservees retirees). Le serveur IMPOSE
    l'identite et la provenance : `username` = X-Forwarded-User, `ip` deduite de
    X-Forwarded-For, provenance = 'client-dom' (origine navigateur, non-autoritative
    pour l'audit). Le navigateur ne peut donc ni usurper une identite ni marquer un
    evenement comme serveur. Best-effort : ne conditionne aucun flux (400 si event
    hors liste)."""
    body = request.get_json(silent=True) or {}
    event = body.get('event')
    if not isinstance(event, str) or not event.strip():
        return jsonify({'error': 'event requis (chaine non vide)'}), 400
    event = event.strip()
    if event not in _CLIENT_EVENT_TYPES:
        return jsonify({'error': f'event non autorise: {event}'}), 400
    ip = _caller_ip()
    session_trace.record(event, username=request.username, client='client-dom',
                         ip=ip, detail=_bounded_detail(body.get('detail')))
    # `session_open` = montage de page (non-autoritatif). On le double, quand c'est
    # justifié, d'un `login` serveur derive du start REEL de la session Keycloak :
    # ainsi un session_open SANS login proche = rechargement/zombie, avec login =
    # vraie connexion. Best-effort, n'altere pas la reponse.
    if event == 'session_open':
        _maybe_record_login(request.username, ip)
    return jsonify({'ok': True}), 200
