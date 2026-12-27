#!/usr/bin/env python3
"""Routes Keycloak : liste des clients OIDC marques visibles pour le portail."""

import logging
import re
from datetime import datetime, timedelta

from flask import Blueprint, jsonify, request
import requests as http_requests

from config import (
    KEYCLOAK_URL, KEYCLOAK_AUTH_REALM, KEYCLOAK_REALMS,
    KEYCLOAK_SERVICE_CLIENT_ID, KEYCLOAK_SERVICE_CLIENT_SECRET,
)
from auth import verify_user_header
from db import get_db_connection, get_all_db_sources
from routes.policy import _load_manifest
import roles

# La recherche d'utilisateurs, les groupes et leurs membres servent au
# provisionnement de niveau 1 : capacite users.search (admin ou role qui la porte).
_CAP = 'users.search'

logger = logging.getLogger(__name__)

keycloak_bp = Blueprint('keycloak', __name__)

# Cache token service account (eviter appels repetitifs)
_keycloak_token_cache = {'token': None, 'expires_at': None}


def get_keycloak_service_token():
    """Obtient un token service account pour l'API Admin Keycloak"""
    global _keycloak_token_cache

    # Verifier cache
    if _keycloak_token_cache['token'] and _keycloak_token_cache['expires_at']:
        if datetime.now() < _keycloak_token_cache['expires_at']:
            return _keycloak_token_cache['token']

    if not KEYCLOAK_URL or not KEYCLOAK_SERVICE_CLIENT_SECRET:
        logger.warning("Keycloak service account non configure")
        return None

    try:
        # Authentification via le realm master (ou auth_realm configure)
        token_url = f"{KEYCLOAK_URL}/realms/{KEYCLOAK_AUTH_REALM}/protocol/openid-connect/token"
        response = http_requests.post(
            token_url,
            data={
                'grant_type': 'client_credentials',
                'client_id': KEYCLOAK_SERVICE_CLIENT_ID,
                'client_secret': KEYCLOAK_SERVICE_CLIENT_SECRET
            },
            timeout=10
        )
        response.raise_for_status()
        data = response.json()

        # Mettre en cache avec marge de securite
        expires_in = data.get('expires_in', 300) - 30
        _keycloak_token_cache['token'] = data['access_token']
        _keycloak_token_cache['expires_at'] = datetime.now() + timedelta(seconds=expires_in)

        logger.info(f"Token service account Keycloak obtenu (realm: {KEYCLOAK_AUTH_REALM})")
        return data['access_token']

    except Exception as e:
        logger.error(f"Erreur obtention token Keycloak: {e}")
        return None


@keycloak_bp.route('/api/users/me', methods=['GET'])
@verify_user_header
def get_my_keycloak_profile():
    """Profil Keycloak REEL de la session courante, via le compte de service
    (API Admin, lecture seule).

    Securite : l'utilisateur interroge est TOUJOURS request.username (identite
    validee par oauth2-proxy et re-injectee par HAProxy ; les X-Forwarded-* du
    client sont strippes en amont) -> aucun parametre client, pas d'IDOR.
    """
    token = get_keycloak_service_token()
    if not token:
        return jsonify({'error': 'Keycloak API non configure (compte de service absent)'}), 503

    username = request.username
    headers = {'Authorization': f'Bearer {token}'}

    for realm in KEYCLOAK_REALMS:
        try:
            r = http_requests.get(
                f"{KEYCLOAK_URL}/admin/realms/{realm}/users",
                headers=headers, params={'username': username, 'exact': 'true'},
                timeout=10,
            )
            if r.status_code == 403:
                return jsonify({'error': "Le compte de service Keycloak n'a pas le role 'view-users'"}), 502
            r.raise_for_status()
            users = r.json()
            if not users:
                continue
            u = users[0]
            uid = u['id']

            groups = []
            gr = http_requests.get(
                f"{KEYCLOAK_URL}/admin/realms/{realm}/users/{uid}/groups",
                headers=headers, timeout=10,
            )
            if gr.ok:
                groups = [g.get('path') or g.get('name') for g in gr.json()]

            created = u.get('createdTimestamp')
            created_iso = None
            if created:
                try:
                    created_iso = datetime.utcfromtimestamp(created / 1000).strftime('%Y-%m-%d %H:%M:%S UTC')
                except (ValueError, OSError, TypeError):
                    created_iso = None

            issuer = f"{KEYCLOAK_URL}/realms/{realm}"
            return jsonify({
                'found': True,
                'realm': realm,
                'issuer': issuer,
                'account_url': f"{issuer}/account",
                'sub': uid,
                'username': u.get('username'),
                'email': u.get('email'),
                'email_verified': u.get('emailVerified'),
                'first_name': u.get('firstName'),
                'last_name': u.get('lastName'),
                'enabled': u.get('enabled'),
                'created_at': created_iso,
                'attributes': u.get('attributes', {}),
                'groups': groups,
            })
        except http_requests.exceptions.HTTPError as e:
            code = getattr(e.response, 'status_code', '?')
            logger.error(f"Keycloak /me realm {realm}: HTTP {code}")
            continue
        except Exception as e:
            logger.error(f"Keycloak /me realm {realm}: {e}")
            continue

    return jsonify({
        'found': False, 'username': username,
        'error': "Utilisateur introuvable dans Keycloak",
    }), 404


@keycloak_bp.route('/api/applications/keycloak/clients', methods=['GET'])
@verify_user_header
def get_keycloak_clients():
    """Liste les clients Keycloak marques portal.visible=true depuis tous les realms configures"""
    token = get_keycloak_service_token()
    if not token:
        return jsonify({'error': 'Keycloak API non configure'}), 503

    portal_apps = []
    errors = []

    # Interroger chaque realm configure
    for realm in KEYCLOAK_REALMS:
        try:
            clients_url = f"{KEYCLOAK_URL}/admin/realms/{realm}/clients"
            response = http_requests.get(
                clients_url,
                headers={'Authorization': f'Bearer {token}'},
                timeout=10
            )
            response.raise_for_status()
            clients = response.json()

            # Filtrer et formater pour le portail
            for client in clients:
                attrs = client.get('attributes', {})

                # Seulement les clients marques visibles dans le portail
                if attrs.get('portal.visible') != 'true':
                    continue

                # Construire l'app pour le portail
                app_data = {
                    'id': client['clientId'],
                    'name': client.get('name') or client['clientId'],
                    'description': client.get('description', ''),
                    'icon': attrs.get('portal.icon', client['clientId'][0].upper()),
                    'url': client.get('baseUrl', ''),
                    'groups': [g.strip() for g in attrs.get('portal.groups', '').split(',') if g.strip()] or ['tous'],
                    'order': int(attrs.get('portal.order', '99')),
                    'realm': realm,  # Indiquer le realm source
                    'oidc': {
                        'enabled': True,
                        'realm': realm,
                        'clientId': client['clientId'],
                        'redirectUri': client.get('baseUrl', ''),
                        'idpHint': attrs.get('portal.idp_hint', '')
                    }
                }
                portal_apps.append(app_data)

            logger.info(f"Realm {realm}: {len([a for a in portal_apps if a['realm'] == realm])} apps")

        except http_requests.exceptions.HTTPError as e:
            logger.error(f"Erreur HTTP Keycloak realm {realm}: {e.response.status_code}")
            errors.append(f"{realm}: HTTP {e.response.status_code}")
        except Exception as e:
            logger.error(f"Erreur API Keycloak realm {realm}: {e}")
            errors.append(f"{realm}: {str(e)}")

    # Trier par ordre
    portal_apps.sort(key=lambda x: x['order'])

    logger.info(f"Total: {len(portal_apps)} apps depuis {len(KEYCLOAK_REALMS)} realms")

    result = {'applications': portal_apps}
    if errors:
        result['errors'] = errors

    return jsonify(result)


# NB routage : /api/keycloak/* n'est PAS routé vers credentials-api par HAProxy
# (pas d'ACL). Le front doit donc appeler /api/groups/suggest (ACL is_groups ->
# bk_credentials_api). Les deux chemins partagent ce handler.
@keycloak_bp.route('/api/keycloak/groups', methods=['GET'])
@keycloak_bp.route('/api/groups/suggest', methods=['GET'])
@verify_user_header
def list_keycloak_groups():
    """Suggestions de groupes Keycloak (admin) — SÉLECTION d'existants, pas de
    création.

    Le realm compte des milliers de groupes (bien au-delà du plafond KC de 500) :
    un dump complet tronque ET rame. Avec `?q=<terme>` on délègue la recherche à
    Keycloak (param `search`) — comme /api/users — pour atteindre N'IMPORTE quel
    groupe à la frappe. Sans `q`, on renvoie une première page (amorce du picker),
    donc potentiellement partielle -> la saisie reste libre côté UI."""
    # Ouvert au NIVEAU 1 : publier une application aupres d'un groupe suppose de
    # pouvoir designer ce groupe. Lecture seule, et cette liste ne donne aucun
    # droit — elle nomme des groupes qui existent deja dans l'annuaire.
    refus = roles.require_capability(_CAP)
    if refus:
        return refus
    token = get_keycloak_service_token()
    if not token:
        return jsonify({'groups': [], 'error': 'compte de service indisponible'})
    q = (request.args.get('q') or '').strip()
    params = {'briefRepresentation': 'true', 'max': 100}
    if q:
        params['search'] = q
    names = set()
    for realm in KEYCLOAK_REALMS:
        try:
            r = http_requests.get(
                f"{KEYCLOAK_URL}/admin/realms/{realm}/groups",
                params=params,
                headers={'Authorization': f'Bearer {token}'}, timeout=10)
            if not r.ok:
                continue

            def _walk(gs):
                for g in gs:
                    if g.get('name'):
                        names.add(g['name'])
                    if g.get('subGroups'):
                        _walk(g['subGroups'])
            _walk(r.json())
        except Exception:
            logger.warning("keycloak groups (realm %s) indisponible", realm, exc_info=True)
    # Perimetre : un groupe hors de celui de l'appelant est absent, sans erreur.
    return jsonify({'groups': sorted(roles.visible_groups_filter(names))})


@keycloak_bp.route('/api/users', methods=['GET'])
@verify_user_header
def search_keycloak_users():
    """Recherche d'utilisateurs Keycloak (capacite users.search) — ?q=… (>=2 car.).

    Ouverte au niveau 1 : un correspondant doit pouvoir designer le user a
    provisionner. Lecture seule, ne donne aucun droit."""
    refus = roles.require_capability(_CAP)
    if refus:
        return refus
    q = (request.args.get('q') or '').strip()
    if len(q) < 2:
        return jsonify({'users': []})
    # Perimetre : les resultats hors de celui de l'appelant sont absents. Le
    # predicat lit les membres des groupes reserves : Keycloak indisponible =
    # 503, jamais une liste non filtree.
    try:
        visible = roles.login_visible_predicate()
    except roles.KeycloakUnavailable:
        return roles.kc_unavailable()
    token = get_keycloak_service_token()
    if not token:
        return roles.kc_unavailable()
    out = []
    headers = {'Authorization': f'Bearer {token}'}
    for realm in KEYCLOAK_REALMS:
        url = f"{KEYCLOAK_URL}/admin/realms/{realm}/users"
        try:
            for u in roles.iter_keycloak_users(url, headers, brief=True, search=q, page_size=100):
                if not visible(u.get('username')):
                    continue
                out.append({
                    'username': u.get('username'),
                    'name': ((u.get('firstName') or '') + ' ' + (u.get('lastName') or '')).strip(),
                    'email': u.get('email'),
                })
                if len(out) == 30:
                    return jsonify({'users': out})
        except roles.KeycloakUnavailable:
            return roles.kc_unavailable()
    return jsonify({'users': out})


def _compute_portal_access(groups):
    """Croise les groupes d'un utilisateur avec accessMatrix (policy-manifest.json,
    source sportal_access_matrix). Pur diagnostic en lecture : dit ce que les
    groupes ACTUELS donnent comme droit, par application. Ne modifie rien —
    l'affectation reste une decision annuaire (cf CLAUDE.md, Regles de Travail)."""
    manifest, err = _load_manifest()
    if err:
        return []
    matrix = manifest.get('accessMatrix', {}) or {}
    gset = set(groups or [])
    out = []
    for app_id, entry in sorted(matrix.items()):
        admin_groups = set((entry or {}).get('admin_groups') or [])
        user_groups = set((entry or {}).get('user_groups') or [])
        if not roles.app_visible(admin_groups | user_groups):
            continue
        if gset & admin_groups:
            level = 'admin'
        elif gset & user_groups:
            level = 'user'
        else:
            level = 'none'
        out.append({'app': app_id, 'level': level})
    return out


def _keycloak_ldap_sync():
    """Declenche un sync 'changed users' sur chaque fournisseur LDAP configure.

    Lecture seule cote AD : Keycloak importe les changements DEPUIS l'annuaire,
    rien n'est jamais ecrit dans AD par ce chemin (edit_mode LDAP = READ_ONLY,
    cf ansible/roles/sportal_keycloak/tasks/ldap.yml). Retourne (ok, detail)."""
    token = get_keycloak_service_token()
    if not token:
        return False, 'kc_service_unavailable'
    ok_any = False
    detail = []
    for realm in KEYCLOAK_REALMS:
        try:
            comps = http_requests.get(
                f"{KEYCLOAK_URL}/admin/realms/{realm}/components",
                params={'type': 'org.keycloak.storage.UserStorageProvider'},
                headers={'Authorization': f'Bearer {token}'}, timeout=10)
            if not comps.ok:
                continue
            for c in comps.json():
                if (c.get('providerId') or '').lower() != 'ldap':
                    continue
                r = http_requests.post(
                    f"{KEYCLOAK_URL}/admin/realms/{realm}/user-storage/{c['id']}/sync",
                    params={'action': 'triggerChangedUsersSync'},
                    headers={'Authorization': f'Bearer {token}'}, timeout=30)
                detail.append({'realm': realm, 'component': c.get('name'), 'status': r.status_code})
                ok_any = ok_any or r.ok
        except Exception:
            logger.warning("sync LDAP indisponible (realm %s)", realm, exc_info=True)
    return ok_any, detail


@keycloak_bp.route('/api/users/<login>/sync-ldap', methods=['POST'])
@verify_user_header
def sync_ldap_and_refresh(login):
    """Declenche la synchro AD -> Keycloak (changed users) puis renvoie l'etat
    frais de `login` (meme forme que GET .../groups). Aucun droit requis cote
    AD : c'est Keycloak qui relit l'annuaire, pas l'inverse. Capacite users.search."""
    refus = roles.require_capability(_CAP)
    if refus:
        return refus
    login = (login or '').strip()
    if not login:
        return jsonify({'error': 'login requis'}), 400
    # Perimetre evalue AVANT la synchronisation. Un utilisateur encore absent de
    # Keycloak est justement ce que la synchronisation doit faire apparaitre :
    # elle a lieu, et la reponse suit GET .../groups (decision du 06/11/2026).
    if not roles.is_admin():
        try:
            cible = roles.resolve_user(login)
        except roles.KeycloakUnavailable:
            return roles.kc_unavailable()
        if cible is not None and not roles.target_visible(cible['groups']):
            return roles.out_of_scope()
    ok, detail = _keycloak_ldap_sync()
    if not ok:
        return jsonify({'error': 'Synchronisation LDAP indisponible', 'detail': detail,
                        'code': 'ldap_sync_unavailable'}), 503
    return user_groups(login)


def _guacamole_status(login):
    """Etat Guacamole d'un login, tous instances (`get_all_db_sources`) confondues.

    Distingue explicitement l'entity Guacamole SANS ligne guacamole_user :
    c'est l'incoherence vue sur digard.stephane (permission deja accordee,
    mais aucun login OIDC n'a encore declenche postgresql-auto-create-accounts).
    Lecture seule, best-effort par source : une source injoignable est ignoree,
    jamais fatale pour ce diagnostic."""
    status = 'absent'  # absent | orphan_entity | disabled | ok
    disabled = None
    group_count = 0
    permission_count = 0
    for src in get_all_db_sources():
        conn = None
        try:
            conn = get_db_connection(src['db_info'])
            cur = conn.cursor()
            cur.execute(
                "SELECT entity_id FROM guacamole_entity WHERE name = %s AND type = 'USER'",
                (login,))
            ent = cur.fetchone()
            if not ent:
                continue
            entity_id = ent['entity_id']
            cur.execute(
                "SELECT disabled FROM guacamole_user WHERE entity_id = %s", (entity_id,))
            u = cur.fetchone()
            status = 'orphan_entity' if u is None else ('disabled' if u['disabled'] else 'ok')
            disabled = None if u is None else bool(u['disabled'])
            cur.execute(
                "SELECT count(*) AS n FROM guacamole_user_group_member WHERE member_entity_id = %s",
                (entity_id,))
            group_count = cur.fetchone()['n']
            cur.execute(
                "SELECT count(*) AS n FROM guacamole_connection_permission WHERE entity_id = %s",
                (entity_id,))
            permission_count = cur.fetchone()['n']
            break
        except Exception:
            logger.warning("etat guacamole indisponible pour %s (source %s)",
                            login, src['name'], exc_info=True)
        finally:
            if conn:
                conn.close()
    return {'status': status, 'disabled': disabled,
            'group_count': group_count, 'permission_count': permission_count}


@keycloak_bp.route('/api/users/<login>/groups', methods=['GET'])
@verify_user_header
def user_groups(login):
    """Groupes Keycloak d'un utilisateur donne (capacite users.search).

    Appel d'API propre (facade sur l'API admin Keycloak) : `username`->uid puis
    lecture des groupes. Sert au provisionnement niveau 1 (verifier l'appartenance
    a example-user-portail) et au front pour l'afficher. Lecture seule.

    Inclut aussi `guacamole` : etat du compte Guacamole (JDBC) pour ce login,
    pour detecter une incoherence Keycloak/Guacamole (cf digard.stephane,
    2026-09-29) sans attendre qu'elle se manifeste en 403.

    404 si l'utilisateur est introuvable ; 503 si le compte de service Keycloak
    est indisponible (erreur fermee, pas de repli en « aucun groupe »)."""
    refus = roles.require_capability(_CAP)
    if refus:
        return refus
    login = (login or '').strip()
    if not login:
        return jsonify({'error': 'login requis'}), 400
    try:
        found = roles.resolve_user(login)
    except roles.KeycloakUnavailable:
        return roles.kc_unavailable()
    if found is not None:
        if not roles.target_visible(found['groups']):
            return roles.out_of_scope()
        # Ne rendre que ce que l'appelant peut voir : un groupe reserve hors de
        # son perimetre est absent, comme l'acces a une application propre a une
        # population qui n'est pas la sienne.
        groups = sorted(g for g in found['groups'] if not roles.reserved_hidden(g))
        return jsonify({'login': login, 'exists': True,
                        'enabled': bool(found['user'].get('enabled')), 'groups': groups,
                        'access': _compute_portal_access(groups),
                        'guacamole': _guacamole_status(login)})
    # Absent de tous les realms : 200 avec exists=false (c'est un resultat de
    # controle pour la validation, pas une erreur d'appel). L'etat Guacamole est
    # quand meme rendu : une entity Guacamole sans pendant Keycloak EST l'incoherence.
    return jsonify({'login': login, 'exists': False, 'enabled': False, 'groups': [],
                    'access': [], 'guacamole': _guacamole_status(login)})


_COMPAGNIE_RE = re.compile(r'^[^/]+/_COMPAGNIES/(\d+)(?:/|$)')


def _compagnie_of(user):
    """Numero de compagnie tire de l'attribut AD canonicalName
    (« example.lan/_COMPAGNIES/XX/... » -> « XX »). Vide si l'attribut est
    absent ou n'a pas cette forme : jamais deduit d'ailleurs."""
    cn = ((user.get('attributes') or {}).get('canonicalName') or [''])[0]
    m = _COMPAGNIE_RE.match(cn or '')
    return m.group(1) if m else ''


@keycloak_bp.route('/api/groups/<name>/members', methods=['GET'])
@verify_user_header
def group_members(name):
    """Membres d'un groupe Keycloak, par nom exact (capacite users.search).

    Cote inverse de GET /api/users/<login>/groups : ici on part du groupe pour
    voir qui y est, utile pour verifier l'appartenance aux groupes principaux
    du portail (example-user-portail, example-correspondants-portail, example-admin-portail)
    sans devoir connaitre le login a l'avance. Lecture seule.

    404 si le groupe est introuvable dans tous les realms ; 503 si le compte
    de service Keycloak est indisponible."""
    refus = roles.require_capability(_CAP)
    if refus:
        return refus
    page = request.args.get('page', type=int)
    if 'page' in request.args and (page is None or page < 1):
        return jsonify({'error': 'Page invalide'}), 400
    query = request.args.get('q', '').strip().casefold()
    # Sans page, préserver la forme historique pour les autres consommateurs.
    limit = 50 if page else 500
    skip = ((page or 1) - 1) * limit
    name = (name or '').strip()
    if not name:
        return jsonify({'error': 'nom de groupe requis'}), 400
    # Perimetre : le groupe designe doit etre visible ; ses membres hors du
    # perimetre de l'appelant sont absents (Keycloak indisponible = 503).
    if not roles.group_visible(name):
        return roles.out_of_scope()
    try:
        visible = roles.login_visible_predicate()
    except roles.KeycloakUnavailable:
        return roles.kc_unavailable()
    token = get_keycloak_service_token()
    if not token:
        return jsonify({'error': 'Compte de service Keycloak indisponible',
                        'code': 'kc_service_unavailable'}), 503
    for realm in KEYCLOAK_REALMS:
        try:
            g = http_requests.get(
                f"{KEYCLOAK_URL}/admin/realms/{realm}/groups",
                params={'search': name, 'exact': 'true', 'briefRepresentation': 'true'},
                headers={'Authorization': f'Bearer {token}'}, timeout=10)
            if not g.ok:
                return roles.kc_unavailable()
            if not g.json():
                continue
            group = next((x for x in g.json() if x.get('name') == name), None)
            if not group:
                continue
            gid = group.get('id')
            url = f"{KEYCLOAK_URL}/admin/realms/{realm}/groups/{gid}/members"
            headers = {'Authorization': f'Bearer {token}'}
            members = []
            # Le décalage et la suite portent uniquement sur les résultats visibles.
            for u in roles.iter_keycloak_users(url, headers, brief=False, page_size=100):
                if not visible(u.get('username')):
                    continue
                attrs = u.get('attributes') or {}
                member = {
                    'username': u.get('username'), 'givenName': u.get('firstName') or '',
                    'sn': u.get('lastName') or '', 'mail': u.get('email') or '',
                    'department': (attrs.get('department') or [''])[0],
                    'compagnie': _compagnie_of(u), 'enabled': bool(u.get('enabled')),
                }
                if query and query not in ' '.join(v for v in member.values()
                                                  if isinstance(v, str)).casefold():
                    continue
                if skip:
                    skip -= 1
                    continue
                members.append(member)
                if len(members) > limit:
                    break
            result = members[:limit]
            if page is None:
                result.sort(key=lambda u: (u['username'] or '').lower())
            return jsonify({'group': name, 'exists': True, 'members': result,
                            'hasMore': len(members) > limit})
        except (roles.KeycloakUnavailable, http_requests.RequestException, ValueError):
            return roles.kc_unavailable()
    return jsonify({'group': name, 'exists': False, 'members': [],
                    'error': 'Cible introuvable', 'code': 'target_not_found'}), 404
