#!/usr/bin/env python3
"""Rôles de portail à périmètre : capacités et visibilité des cibles.

Source unique : PORTAL_ROLES (JSON rendu par Ansible depuis
sportal_portal_roles). Aucun nom de rôle ni de groupe n'est écrit ici : un
endpoint teste une CAPACITÉ (has_capability) ou la VISIBILITÉ d'une cible
(target_visible, group_visible, in_scope), jamais l'identifiant d'un rôle.

Règle de visibilité d'une cible (utilisateur ou groupe) pour un appelant
(spec 2026-10-20-roles-a-perimetre-design.md) :
  1. admin : visible ;
  2. rôle avec only_groups : visible si la cible est dans l'un de ces groupes ;
  3. rôle sans scope : visible si la cible n'est dans aucun groupe réservé
     (un groupe cité dans un only_groups) que l'appelant ne possède pas ;
  4. cible introuvable : refusée, pour tous les rôles.
Un appelant qui tient plusieurs rôles voit ce que voit l'un d'eux.
"""

import json
import logging
import os
import time

import requests as http_requests
from flask import jsonify, request

from auth import ADMIN_GROUPS

logger = logging.getLogger(__name__)

# Catalogue fermé : le même que sportal_portal_capabilities (inventaire) et que
# l'énumération du contrat openapi.yaml. Ansible refuse au rendu un rôle qui en
# cite une autre ; ici, une capacité inconnue est une erreur de programmation.
CAPABILITIES = frozenset({
    'users.search', 'sessions.view', 'sessions.terminate',
    'drive.provision', 'presentation.write', 'announce.publish', 'documents.manage',
    'anomaly.declare', 'bastion.manage', 'policy.read', 'logs.read', 'fleet.view',
})


def _load_roles(raw):
    """Lit et vérifie PORTAL_ROLES. Absent ou invalide = échec au démarrage :
    sans rôles, aucun filtrage ne serait possible."""
    if not raw:
        raise RuntimeError('PORTAL_ROLES absent : rendu par sportal_config (dot_env.j2)')
    roles = json.loads(raw)
    if not isinstance(roles, list):
        raise RuntimeError('PORTAL_ROLES : liste attendue')
    out = []
    for r in roles:
        caps = frozenset(r.get('capabilities') or [])
        unknown = caps - CAPABILITIES
        if not r.get('id') or not r.get('group') or unknown:
            raise RuntimeError('PORTAL_ROLES : rôle invalide %r (capacités inconnues %s)'
                               % (r.get('id'), sorted(unknown)))
        scope = (r.get('scope') or {}).get('only_groups')
        out.append({'id': r['id'], 'group': r['group'],
                    'nav_section': r.get('nav_section') or r['id'],
                    'capabilities': caps,
                    'only_groups': frozenset(scope) if scope else None})
    return out


ROLES = _load_roles(os.environ.get('PORTAL_ROLES'))
# Groupes réservés : cités dans le only_groups d'un rôle.
RESERVED_GROUPS = frozenset().union(*(r['only_groups'] for r in ROLES if r['only_groups']))


def _groups(groups=None):
    return set(groups if groups is not None else (getattr(request, 'groups', None) or []))


def is_admin(groups=None):
    return bool(ADMIN_GROUPS.intersection(_groups(groups)))


def caller_roles(groups=None):
    """Rôles tenus par l'appelant (ordre de la liste), hors admin."""
    g = _groups(groups)
    return [r for r in ROLES if r['group'] in g]


def _check_cap(cap):
    if cap not in CAPABILITIES:
        raise ValueError('capacité inconnue : %s' % cap)


def role_has_capability(cap, groups=None):
    """Vrai si l'un des RÔLES de l'appelant porte `cap`, sans passe-droit admin
    (pour les actions réservées aux rôles, comme déclarer une anomalie)."""
    _check_cap(cap)
    return any(cap in r['capabilities'] for r in caller_roles(groups))


def has_capability(cap, groups=None):
    """Vrai si l'appelant est admin ou tient un rôle qui porte `cap`."""
    _check_cap(cap)
    return is_admin(groups) or role_has_capability(cap, groups)


def require_capability(cap):
    """None si autorisé, sinon une réponse 403."""
    if has_capability(cap):
        return None
    return jsonify({'error': 'Capacité requise : %s' % cap, 'code': 'capability_required',
                    'capability': cap}), 403


def target_not_found():
    """Règle 4 : cible introuvable, refusée pour tous les rôles."""
    return jsonify({'error': 'Cible introuvable', 'code': 'target_not_found'}), 404


def out_of_scope():
    """Réponse explicite pour une cible hors du périmètre de l'appelant
    (décision du 03/11/2026 : pas un 404 uniforme)."""
    return jsonify({'error': 'Hors périmètre', 'code': 'out_of_scope'}), 403


def target_visible(target_groups, groups=None):
    """Règle 1 à 3 pour une cible dont on connaît les groupes."""
    g = _groups(groups)
    if is_admin(g):
        return True
    tg = set(target_groups or [])
    for r in caller_roles(g):
        if r['only_groups'] is not None:
            if tg & r['only_groups']:
                return True
        elif not (tg & (RESERVED_GROUPS - g)):
            return True
    return False


def group_visible(name, groups=None):
    """Visibilité d'un GROUPE (désigner un groupe, lire ses membres, publier vers lui)."""
    return target_visible({name}, groups)


def visible_groups_filter(names, groups=None):
    """Filtre une liste de noms de groupes."""
    return [n for n in names if group_visible(n, groups)]


# --- Groupes d'une cible : une seule résolution Keycloak -----------------------

class KeycloakUnavailable(Exception):
    """Compte de service Keycloak indisponible : erreur fermée, jamais « aucun groupe »."""


def _svc_headers():
    from routes.keycloak import get_keycloak_service_token
    token = get_keycloak_service_token()
    if not token:
        raise KeycloakUnavailable()
    return {'Authorization': f'Bearer {token}'}


def _kc_get(url, hdr, params=None):
    """GET sur l'API admin Keycloak. Une panne reseau est une indisponibilite
    (KeycloakUnavailable), jamais une reponse vide."""
    try:
        return http_requests.get(url, params=params, headers=hdr, timeout=10)
    except http_requests.RequestException as exc:
        raise KeycloakUnavailable() from exc


def iter_keycloak_users(url, headers, *, brief, search=None, page_size=500):
    """Pagination Keycloak commune aux périmètres, recherches et listes de membres."""
    params = {'briefRepresentation': 'true' if brief else 'false',
              'first': 0, 'max': page_size}
    if search is not None:
        params['search'] = search
    while True:
        response = _kc_get(url, headers, params=params.copy())
        if not response.ok:
            raise KeycloakUnavailable()
        try:
            batch = response.json()
        except ValueError as exc:
            raise KeycloakUnavailable() from exc
        if not isinstance(batch, list):
            raise KeycloakUnavailable()
        yield from batch
        if len(batch) < page_size:
            return
        params['first'] += len(batch)


def resolve_user(login):
    """Utilisateur Keycloak et ses groupes, premier realm où il existe.

    Retourne {'user': <représentation>, 'realm': ..., 'groups': set} ou None si
    introuvable. Lève KeycloakUnavailable si le compte de service manque."""
    from config import KEYCLOAK_URL, KEYCLOAK_REALMS
    hdr = _svc_headers()
    for realm in KEYCLOAK_REALMS:
        u = _kc_get(f"{KEYCLOAK_URL}/admin/realms/{realm}/users", hdr,
                    params={'username': login, 'exact': 'true', 'briefRepresentation': 'true'})
        if not u.ok:
            raise KeycloakUnavailable()
        if not u.json():
            continue
        user = u.json()[0]
        gr = _kc_get(f"{KEYCLOAK_URL}/admin/realms/{realm}/users/{user.get('id')}/groups", hdr)
        if not gr.ok:
            raise KeycloakUnavailable()
        return {'user': user, 'realm': realm,
                'groups': {g.get('name') for g in gr.json() if g.get('name')}}
    return None


def target_status(login, groups=None):
    """Verdict pour un utilisateur désigné par son login : 'visible',
    'not_found' (règle 4) ou 'out_of_scope'. Admin : visible sans appel à
    Keycloak."""
    if is_admin(groups):
        return 'visible'
    found = resolve_user(login)
    if found is None:
        return 'not_found'
    return 'visible' if target_visible(found['groups'], groups) else 'out_of_scope'


def in_scope(login, groups=None):
    """Règles 1 à 4 : vrai si la cible existe et est visible."""
    return target_status(login, groups) == 'visible'


def check_target(login, groups=None):
    """None si la cible est visible, sinon la réponse du contrat :
    404 target_not_found ou 403 out_of_scope."""
    status = target_status(login, groups)
    if status == 'visible':
        return None
    return target_not_found() if status == 'not_found' else out_of_scope()


# --- Membres des groupes, pour filtrer des LISTES -----------------------------
# Filtrer une liste (sessions, résultats de recherche) cible par cible coûterait
# un appel Keycloak par ligne. On lit une fois les membres des groupes utiles,
# page par page, avec un cache court.

_MEMBERS_TTL = 60
_members_cache = {}


def group_member_logins(name):
    """Logins (minuscules) des membres directs d'un groupe, toutes pages. Groupe
    introuvable : ensemble vide."""
    now = time.time()
    hit = _members_cache.get(name)
    if hit and now - hit[0] < _MEMBERS_TTL:
        return hit[1]
    from config import KEYCLOAK_URL, KEYCLOAK_REALMS
    hdr = _svc_headers()
    logins = set()
    for realm in KEYCLOAK_REALMS:
        g = _kc_get(f"{KEYCLOAK_URL}/admin/realms/{realm}/groups", hdr,
                    params={'search': name, 'exact': 'true', 'briefRepresentation': 'true'})
        if not g.ok:
            raise KeycloakUnavailable()
        group = next((x for x in g.json() if x.get('name') == name), None)
        if not group:
            continue
        url = f"{KEYCLOAK_URL}/admin/realms/{realm}/groups/{group['id']}/members"
        logins.update(u['username'].lower() for u in iter_keycloak_users(url, hdr, brief=True)
                      if u.get('username'))
    _members_cache[name] = (now, logins)
    return logins


def login_visible_predicate(groups=None):
    """Prédicat login -> bool, équivalent de la règle de visibilité, calculé à
    partir des membres des groupes (pour filtrer une liste). Admin : tout."""
    g = _groups(groups)
    if is_admin(g):
        return lambda login: True
    allowed, excluded_by_ordinary = set(), None
    ordinary = False
    for r in caller_roles(g):
        if r['only_groups'] is not None:
            for name in r['only_groups']:
                allowed |= group_member_logins(name)
        else:
            ordinary = True
    if ordinary:
        excluded_by_ordinary = set()
        for name in RESERVED_GROUPS - g:
            excluded_by_ordinary |= group_member_logins(name)

    def visible(login):
        lo = (login or '').lower()
        if lo in allowed:
            return True
        return ordinary and lo not in excluded_by_ordinary
    return visible


# --- Capacités et rôles de l'appelant, pour l'interface ------------------------

def caller_capabilities(groups=None):
    """Capacités effectives : toutes pour un admin, sinon l'union de ses rôles."""
    if is_admin(groups):
        return sorted(CAPABILITIES)
    caps = set()
    for r in caller_roles(groups):
        caps |= r['capabilities']
    return sorted(caps)


def role_view(r):
    """Représentation d'un rôle pour le contrat (schéma PortalRole)."""
    return {'id': r['id'], 'group': r['group'], 'navSection': r['nav_section'],
            'capabilities': sorted(r['capabilities']),
            'onlyGroups': sorted(r['only_groups']) if r['only_groups'] is not None else None}


def role_by_id(role_id):
    return next((r for r in ROLES if r['id'] == role_id), None)


def portal_access_groups():
    """Groupes qui donnent accès au portail : même dérivation que
    sportal_access_matrix.portal.user_groups dans l'inventaire (groupe des
    utilisateurs, groupe de chaque rôle, groupes de périmètre)."""
    from config import PORTAL_USER_GROUP
    out = {PORTAL_USER_GROUP} if PORTAL_USER_GROUP else set()
    for r in ROLES:
        out.add(r['group'])
        if r['only_groups']:
            out |= r['only_groups']
    return frozenset(out)


def reserved_hidden(name, groups=None):
    """Vrai pour un groupe RÉSERVÉ que l'appelant ne voit pas. Sert à expurger
    une réponse (politique, groupes d'un utilisateur) sans retirer les groupes
    ordinaires, qui ne révèlent aucune population."""
    return name in RESERVED_GROUPS and not group_visible(name, groups)


def app_visible(app_groups, groups=None):
    """Application propre à une population (tous ses groupes réservés) : visible
    de cette population et des rôles qui la gèrent seulement. Autres
    applications : visibles comme avant. Admin : tout."""
    ag = set(app_groups or [])
    if not ag or not ag <= RESERVED_GROUPS:
        return True
    g = _groups(groups)
    if is_admin(g) or ag & g:
        return True
    return any(r['only_groups'] and ag & r['only_groups'] for r in caller_roles(g))


def in_population(role, groups=None):
    """Vrai si l'appelant appartient à la population du rôle `role` (élément
    publié par ce rôle : annonce, document). Rôle à périmètre : membre de l'un
    de ses only_groups ; rôle sans périmètre : membre d'aucun groupe réservé.
    Admin : toute population."""
    g = _groups(groups)
    if is_admin(g):
        return True
    if role['only_groups'] is not None:
        return bool(g & role['only_groups'])
    return not (g & RESERVED_GROUPS)


def kc_unavailable():
    """503 explicite : Keycloak indisponible, jamais lu comme « aucun groupe »."""
    return jsonify({'error': 'Compte de service Keycloak indisponible',
                    'code': 'kc_service_unavailable'}), 503


def issuing_role(cap, requested, groups=None):
    """Rôle émetteur d'une publication (annonce, document).

    Admin : `requested` obligatoire (il voit tout, il désigne la population).
    Autre appelant : `requested` facultatif s'il ne tient qu'un rôle portant
    `cap`, obligatoire s'il en tient plusieurs ; il ne désigne qu'un rôle qu'il
    tient et qui porte `cap`. Retourne (rôle, None) ou (None, réponse)."""
    _check_cap(cap)
    requested = (requested or '').strip()
    if requested:
        role = role_by_id(requested)
        if role is None:
            return None, (jsonify({'error': 'Rôle inconnu', 'code': 'unknown_role'}), 404)
        if is_admin(groups):
            return role, None
        held = caller_roles(groups)
        if role in held and cap in role['capabilities']:
            return role, None
        return None, (jsonify({'error': 'Rôle non détenu', 'code': 'role_not_held'}), 403)
    if is_admin(groups):
        return None, (jsonify({'error': 'Rôle émetteur requis', 'code': 'role_required'}), 400)
    candidates = [r for r in caller_roles(groups) if cap in r['capabilities']]
    if len(candidates) == 1:
        return candidates[0], None
    return None, (jsonify({'error': 'Rôle émetteur requis', 'code': 'role_required'}), 400)


def group_exists(name):
    """Vrai si un groupe de ce nom existe dans l'un des realms. Lève
    KeycloakUnavailable si le compte de service manque ou si Keycloak répond en
    erreur : l'existence n'est jamais supposée."""
    from config import KEYCLOAK_URL, KEYCLOAK_REALMS
    hdr = _svc_headers()
    for realm in KEYCLOAK_REALMS:
        g = _kc_get(f"{KEYCLOAK_URL}/admin/realms/{realm}/groups", hdr,
                    params={'search': name, 'exact': 'true', 'briefRepresentation': 'true'})
        if not g.ok:
            raise KeycloakUnavailable()
        if any(x.get('name') == name for x in g.json()):
            return True
    return False
