#!/usr/bin/env python3
"""Routes policy : manifeste de politique (lecture) + proposition de modification.

Le manifeste (accessMatrix + topologie arch + chaine de regles HAProxy) est genere
par Ansible (role pomeguac_credentials_api, template policy-manifest.json.j2) depuis
pomeguac_access_matrix -> source unique de verite. L'API LIT le manifeste et, pour
les editions, produit une PROPOSITION (diff + snippet d'inventaire) : elle n'applique
JAMAIS de changement au reverse-proxy. Revue humaine + application via le flux GitOps
Ansible (hors UI). Reserve aux admins.
"""

import json
import logging
import re

from flask import Blueprint, request, jsonify

from auth import verify_user_header, ADMIN_GROUPS
from responses import error_response
from config import POLICY_MANIFEST_PATH
from db import get_db_connection
import roles

logger = logging.getLogger(__name__)

policy_bp = Blueprint('policy', __name__)

# Charset des noms : groupes AD (GG-...) et identifiants de service.
_GROUP_RE = re.compile(r'^[A-Za-z0-9_.\-]{1,128}$')
_SERVICE_RE = re.compile(r'^[a-z0-9_\-]{1,64}$')
# Nom de groupe tel que Keycloak le rend (groupes AD : espaces, accents,
# apostrophes). La virgule separe les groupes dans ?groups= et dans l'en-tete
# des groupes ; un nom n'est jamais interprete, seulement compare.
_KC_GROUP_RE = re.compile(r'^[^,\x00-\x1f\x7f]{1,256}$')


def _load_manifest():
    """Charge le manifeste. Retourne (manifest, None) ou (None, (msg, code))."""
    try:
        with open(POLICY_MANIFEST_PATH, 'r', encoding='utf-8') as fh:
            return json.load(fh), None
    except FileNotFoundError:
        logger.warning('Policy manifest introuvable: %s', POLICY_MANIFEST_PATH)
        return None, ('Manifeste de politique indisponible (non genere)', 503)
    except (json.JSONDecodeError, OSError) as exc:
        logger.error('Policy manifest illisible (%s): %s', POLICY_MANIFEST_PATH, exc)
        return None, ('Manifeste de politique illisible', 500)


@policy_bp.route('/api/policy/grafana-dashboards', methods=['GET'])
@verify_user_header
def grafana_dashboards():
    """Dashboards Grafana a integrer dans Surveillance (liste de l'inventaire, via le
    manifeste). Admin requis, comme la page Surveillance."""
    if not ADMIN_GROUPS.intersection(set(request.groups or [])):
        return jsonify({'error': 'Acces refuse'}), 403
    manifest, err = _load_manifest()
    if err:
        return error_response(err[0], err[1])
    return jsonify({'dashboards': manifest.get('grafanaDashboards') or []})


def _validate_access_matrix(m):
    """Valide une matrice d'acces proposee. Retourne un message d'erreur ou None."""
    if not isinstance(m, dict) or not m:
        return 'accessMatrix doit etre un objet non vide'
    for svc, entry in m.items():
        if not isinstance(svc, str) or not _SERVICE_RE.match(svc):
            return f'Identifiant de service invalide: {svc}'
        if not isinstance(entry, dict):
            return f'Entree invalide pour {svc}'
        if 'enforced' in entry and not isinstance(entry['enforced'], bool):
            return f'{svc}.enforced doit etre un booleen'
        for key in ('user_groups', 'admin_groups'):
            grps = entry.get(key, [])
            if not isinstance(grps, list):
                return f'{svc}.{key} doit etre une liste'
            for g in grps:
                if not isinstance(g, str) or not _GROUP_RE.match(g):
                    return f'Groupe invalide dans {svc}.{key}: {g}'
    return None


def _norm_entry(e):
    """Normalise une entree pour comparaison (ordre des groupes indifferent)."""
    return {
        'enforced': bool(e.get('enforced', False)),
        'user_groups': sorted(e.get('user_groups', []) or []),
        'admin_groups': sorted(e.get('admin_groups', []) or []),
    }


def _diff_matrix(current, proposed):
    """Liste des changements (added/removed/changed) entre matrice courante et proposee."""
    cur = current or {}
    changes = []
    for svc in sorted(set(cur) | set(proposed)):
        c, p = cur.get(svc), proposed.get(svc)
        if c is None:
            changes.append({'service': svc, 'type': 'added', 'to': p})
        elif p is None:
            changes.append({'service': svc, 'type': 'removed', 'from': c})
        elif _norm_entry(c) != _norm_entry(p):
            changes.append({'service': svc, 'type': 'changed', 'from': c, 'to': p})
    return changes


def _matrix_to_inventory_yaml(matrix):
    """Rend la matrice au format inventaire (pomeguac_access_matrix) pour revue/copie."""
    lines = ['pomeguac_access_matrix:']
    for svc in sorted(matrix):
        e = matrix[svc]
        enf = 'true' if e.get('enforced') else 'false'
        ug = '[' + ', '.join(e.get('user_groups', []) or []) + ']'
        ag = '[' + ', '.join(e.get('admin_groups', []) or []) + ']'
        lines.append(f'  {svc}: {{ enforced: {enf}, user_groups: {ug}, admin_groups: {ag} }}')
    return '\n'.join(lines) + '\n'


@policy_bp.route('/api/policy', methods=['GET'])
@verify_user_header
def policy_manifest():
    """Retourne le manifeste de politique genere par Ansible.

    503 si le fichier n'a pas encore ete genere (deploiement incomplet),
    500 s'il est illisible/corrompu, 403 si l'appelant n'est ni admin ni
    correspondant. Lecture seule ouverte aux correspondants (comprendre
    pourquoi un utilisateur ne voit pas une application, cf.
    docs/01-guide-admin/GROUPES-ACL.md) : la modification (POST ci-dessous)
    reste reservee aux admins.
    """
    import roles
    refus = roles.require_capability('policy.read')
    if refus:
        return refus
    manifest, err = _load_manifest()
    if err:
        return error_response(err[0], err[1])
    if not roles.is_admin():
        manifest = _filter_manifest(manifest)
    return jsonify(manifest)


def _filter_manifest(manifest):
    """Manifeste vu par un non-admin (regle de visibilite). Sont retires, sans
    indication d'omission :
      - les applications propres a une population qui n'est pas la sienne
        (roles.app_visible) : entree de accessMatrix, de arch.catalogue, service
        de arch.services, avec son noeud, ses aretes, son objet fqdn et sa regle
        de refus par groupe ;
      - partout ailleurs, tout groupe reserve hors de son perimetre
        (roles.reserved_hidden), y compris dans la chaine `authz` des services
        et les personas du simulateur qui le portent.
    Les groupes ordinaires restent : ils ne revelent aucune population."""
    import copy
    import roles
    m = copy.deepcopy(manifest)
    am = m.get('accessMatrix') or {}
    hidden_apps = {svc for svc, e in am.items()
                   if not roles.app_visible(list((e or {}).get('user_groups') or [])
                                            + list((e or {}).get('admin_groups') or []))}
    arch = m.get('arch') or {}
    for a in arch.get('catalogue') or []:
        if not roles.app_visible(list(a.get('userGroups') or []) + list(a.get('adminGroups') or [])):
            hidden_apps.add(a.get('id'))
    m['accessMatrix'] = {k: v for k, v in am.items() if k not in hidden_apps}
    if 'catalogue' in arch:
        arch['catalogue'] = [a for a in arch['catalogue'] if a.get('id') not in hidden_apps]
    hidden_backends = set()
    if 'services' in arch:
        kept = []
        for sv in arch['services']:
            if sv.get('id') in hidden_apps:
                hidden_backends.add(sv.get('backend'))
                continue
            kept.append(sv)
        arch['services'] = kept
    if 'nodes' in arch:
        arch['nodes'] = [n for n in arch['nodes'] if n.get('id') not in hidden_backends]
    if 'edges' in arch:
        arch['edges'] = [e for e in arch['edges']
                         if e.get('to') not in hidden_backends and e.get('from') not in hidden_backends]
    hidden_hosts = {'host_%s' % a for a in hidden_apps}
    for key in ('objects', 'policies'):
        for holder in (m, arch):
            if isinstance(holder.get(key), list):
                holder[key] = [o for o in holder[key]
                               if o.get('id') not in hidden_hosts
                               and not any(str(o.get('cond') or '').startswith(h + ' ')
                                           for h in hidden_hosts)]
    for holder in (m, arch):
        for key in ('simUsers', 'simusers'):
            if isinstance(holder.get(key), list):
                holder[key] = [u for u in holder[key]
                               if not any(roles.reserved_hidden(g) for g in (u.get('groups') or []))]

    def scrub(node):
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                if k == 'authz' and isinstance(v, str):
                    v = ' / '.join(g for g in v.split(' / ') if not roles.reserved_hidden(g))
                out[k] = scrub(v)
            return out
        if isinstance(node, list):
            return [scrub(x) for x in node
                    if not (isinstance(x, str) and roles.reserved_hidden(x))]
        return node
    return scrub(m)


@policy_bp.route('/api/policy', methods=['POST'])
@verify_user_header
def policy_proposal():
    """Genere une PROPOSITION de modification de la matrice d'acces.

    N'APPLIQUE RIEN (pas de reload du reverse-proxy) : retourne un diff vs l'etat
    courant + un snippet d'inventaire (pomeguac_access_matrix) a reviser puis
    appliquer via le flux GitOps Ansible (deploy-core), hors UI.
    Admin only. Portee v1 : accessMatrix (groupes par service).
    """
    if not ADMIN_GROUPS.intersection(request.groups):
        return jsonify({'error': 'Acces refuse'}), 403
    data = request.get_json() or {}
    proposed = data.get('accessMatrix')
    err_msg = _validate_access_matrix(proposed)
    if err_msg:
        return jsonify({'error': err_msg}), 400

    manifest, load_err = _load_manifest()
    if load_err:
        return error_response(load_err[0], load_err[1])
    current = manifest.get('accessMatrix', {})
    changes = _diff_matrix(current, proposed)

    return jsonify({
        'proposal': True,
        'applied': False,
        'note': ("Proposition NON appliquee. A reviser puis appliquer via l'inventaire "
                 "Ansible (pomeguac_access_matrix) + deploy-core. Aucun reload direct "
                 "du reverse-proxy."),
        'changeCount': len(changes),
        'changes': changes,
        'inventoryYaml': _matrix_to_inventory_yaml(proposed),
        'current': current,
        'proposed': proposed,
        'proposedBy': request.username,
    })


# =============================================================================
# Onglets de ConfigConsole visibles par ROLE (pomeguac_portal_roles) — PAS
# pomeguac_access_matrix : ceci ne gate rien, chaque endpoint refuse deja pour
# son compte (admin, capacite, perimetre). C'est un filtre d'AFFICHAGE, donc
# editable en direct par un admin, sans passer par l'inventaire.
# Un reglage par role : cle 'console:role_tabs:<role>' de pomeguac_settings.
# =============================================================================
ROLE_TABS_KEY_PREFIX = 'console:role_tabs:'
_ALL_TABS = ['session', 'security', 'access', 'display', 'content', 'links', 'infra', 'containers']
_DEFAULT_ROLE_TABS = ['display', 'infra', 'access']


def _unknown_role():
    return jsonify({'error': 'Rôle inconnu', 'code': 'unknown_role'}), 404


def _db_unavailable():
    return jsonify({'error': 'Base du portail indisponible', 'code': 'db_unavailable'}), 503


@policy_bp.route('/api/policy/role-tabs/<role>', methods=['GET'])
@verify_user_header
def role_tabs_get(role):
    """Onglets de ConfigConsole visibles d'un titulaire du role. Lecture ouverte
    a tout utilisateur authentifie : le front en a besoin pour calculer sa barre
    d'onglets, et la liste n'est pas sensible (identifiants d'ecran). Jamais
    configure : onglets par defaut. Base injoignable : 503, jamais le defaut."""
    if roles.role_by_id(role) is None:
        return _unknown_role()
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT value, updated_by, updated_at FROM pomeguac_settings WHERE key = %s",
                    (ROLE_TABS_KEY_PREFIX + role,))
        row = cur.fetchone()
    except Exception:
        logger.error("policy: lecture des onglets du role %s impossible", role, exc_info=True)
        return _db_unavailable()
    finally:
        if conn:
            conn.close()
    tabs, by, at = list(_DEFAULT_ROLE_TABS), None, None
    if row and row['value']:
        stored = json.loads(row['value'])
        tabs = [t for t in stored if t in _ALL_TABS]
        by, at = row.get('updated_by'), str(row.get('updated_at') or '') or None
    return jsonify({'role': role, 'tabs': tabs, 'allTabs': _ALL_TABS,
                    'updatedBy': by, 'updatedAt': at})


@policy_bp.route('/api/policy/role-tabs/<role>', methods=['PUT'])
@verify_user_header
def role_tabs_set(role):
    """Admin seul : quels onglets un titulaire du role voit. Ne modifie AUCUN
    droit reel (chaque endpoint garde son propre controle)."""
    if not ADMIN_GROUPS.intersection(request.groups or []):
        return jsonify({'error': 'Acces refuse'}), 403
    if roles.role_by_id(role) is None:
        return _unknown_role()
    body = request.get_json(silent=True) or {}
    tabs = body.get('tabs')
    if not isinstance(tabs, list) or not all(isinstance(t, str) for t in tabs):
        return jsonify({'error': 'tabs doit etre une liste de chaines'}), 400
    inconnu = [t for t in tabs if t not in _ALL_TABS]
    if inconnu:
        return jsonify({'error': 'onglet(s) inconnu(s) : ' + ', '.join(inconnu), 'allTabs': _ALL_TABS}), 400
    tabs = sorted(set(tabs))
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO pomeguac_settings (key, value, updated_by, updated_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (key) DO UPDATE
              SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by,
                  updated_at = CURRENT_TIMESTAMP
            """,
            (ROLE_TABS_KEY_PREFIX + role, json.dumps(tabs, ensure_ascii=False), request.username),
        )
        conn.commit()
    except Exception:
        logger.error("policy: ecriture des onglets du role %s impossible", role, exc_info=True)
        return _db_unavailable()
    finally:
        if conn:
            conn.close()
    return jsonify({'ok': True, 'role': role, 'tabs': tabs})


# ---------------------------------------------------------------------------
# Vision reelle : acces + affichage d'une population
# ---------------------------------------------------------------------------
# Projection en lecture seule, rien n'est stocke. Chaque source est lue la ou elle
# fait foi : l'acces dans le haproxy.cfg RENDU (ce que fait le proxy), l'entree du
# portail dans la matrice (oauth2-proxy allowed_groups), le droit de lancement
# d'une publication dans Guacamole, l'affichage dans le catalogue et le masquage
# de l'audience. Une source illisible fait echouer la requete : un diagnostic
# partiel ferait croire a un etat qui n'est pas le bon.

def _tile_verdict(entry, displayed, decision):
    """Ce que la population voit, et si le clic aboutit. Un droit ouvert sans tuile
    affichee se juge dans les droits, pas ici."""
    if not entry:
        return 'entry_refused'
    if not displayed:
        return 'not_displayed'
    if decision == 'granted':
        return 'ok'
    if decision in ('denied', 'not_deployed'):
        return 'tile_without_access'
    if decision == 'unknown':
        return 'unknown'
    return 'app_decides'


def _right_verdict(entry, decision, consumers):
    """Un droit n'exige pas de tuile : il exige un consommateur."""
    if not entry:
        return 'entry_refused'
    if decision == 'unknown':
        return 'unknown'
    reachable = any(c['reachable'] for c in consumers)
    if decision == 'granted':
        if not consumers:
            return 'right_without_consumer'
        return 'ok' if reachable else 'granted_unused'
    if decision in ('denied', 'not_deployed'):
        return 'consumer_without_access' if reachable else 'ok'
    return 'app_decides' if consumers else 'right_without_consumer'


def _link_targets(url, right_id, right_url):
    """Un lien libre consomme un droit s'il pointe vers l'adresse de l'application ou
    vers une route /api/applications/<id>/ (lanceur)."""
    from urllib.parse import urlparse
    if not url:
        return False
    if urlparse(url).path.startswith('/api/applications/%s/' % right_id):
        return True
    return bool(right_url) and url.rstrip('/').startswith(right_url.rstrip('/'))


@policy_bp.route('/api/policy/effective', methods=['GET'])
@verify_user_header
def effective_access():
    """Vision reelle d'une population : acces et affichage de chaque tuile."""
    import db
    from config import (HAPROXY_CFG_PATH, BASTION_SELFSERVICE_ENABLED,
                        BASTION_SELFSERVICE_GROUP, PORTAL_ADMIN_GROUP)
    from haproxy_access import HaproxyAccess
    from routes.app_links import (_projection, _free_as_catalogue, publication_tile,
                                  served_to)
    from routes.content import VIEW_AUDIENCES, _presentation_key, _presentation
    from routes.links import STORE_KEY, _clean_stored
    from routes.publications import parse_groups

    if not roles.is_admin():
        return jsonify({'error': 'Reserve aux administrateurs', 'code': 'admin_required'}), 403
    groups = [g.strip() for g in (request.args.get('groups') or '').split(',') if g.strip()]
    if not groups or not all(_KC_GROUP_RE.match(g) for g in groups):
        return jsonify({'error': 'Parametre "groups" requis (noms de groupes, virgules)',
                        'code': 'bad_request'}), 400
    groups = list(dict.fromkeys(groups))

    try:
        proxy = HaproxyAccess.from_file(HAPROXY_CFG_PATH)
    except OSError:
        logger.exception("vision reelle : haproxy.cfg illisible (%s)", HAPROXY_CFG_PATH)
        return jsonify({'error': 'haproxy.cfg rendu illisible',
                        'code': 'haproxy_config_unavailable'}), 503
    manifest, err = _load_manifest()
    if err:
        return jsonify({'error': err[0], 'code': 'manifest_unavailable'}), 503
    rights_decl = manifest.get('rights')
    if not isinstance(rights_decl, list):
        return jsonify({'error': 'Manifeste sans liste des droits (rendu anterieur au contrat)',
                        'code': 'manifest_unavailable'}), 503
    try:
        apps = _projection()
    except Exception:
        logger.exception("vision reelle : manifeste illisible")
        return jsonify({'error': 'Manifeste illisible', 'code': 'manifest_unavailable'}), 503
    deployed = {a.get('id'): a.get('deployed', True)
                for a in ((manifest.get('arch') or {}).get('catalogue') or [])}

    audience = next((g for g in VIEW_AUDIENCES if g in groups), None)
    keys = [STORE_KEY] + ([_presentation_key('applications', audience)] if audience else [])
    try:
        settings = db.read_settings(keys)
    except Exception:
        logger.exception("vision reelle : base du portail injoignable")
        return jsonify({'error': 'Base du portail injoignable', 'code': 'store_unavailable'}), 502
    stored = settings.get(STORE_KEY)
    links = [_clean_stored(l) for l in (stored if isinstance(stored, list) else [])
             if isinstance(l, dict) and l.get('id')]
    pres = _presentation(settings.get(keys[-1], {}) if audience else {})
    hidden = set(pres['hidden'])

    conn = None
    try:
        conn = db.get_guacamole_connection('local')
        cur = conn.cursor()
        rows = db.published_connections(cur)
        read = db.connection_read_groups(cur, [r['connection_id'] for r in rows])
    except Exception:
        logger.exception("vision reelle : base Guacamole injoignable")
        return jsonify({'error': 'Base Guacamole injoignable',
                        'code': 'guacamole_db_unreachable'}), 502
    finally:
        if conn:
            conn.close()

    am = manifest.get('accessMatrix') or {}
    portal = am.get('portal') or {}
    entry_groups = list(portal.get('user_groups') or []) + list(portal.get('admin_groups') or [])
    entry = bool(set(groups) & set(entry_groups))

    guac_app = next((a for a in apps if a['id'] == 'guacamole'), None)
    guac_access = proxy.check(guac_app['url'], groups) if guac_app else None

    items = []
    for a in apps + _free_as_catalogue(apps, links):
        kind = 'link' if a['type'] == 'link' else 'application'
        if a['type'] == 'bastion':
            # Tuile lancee par credentials-api (self-launch), pas par son URL.
            ok = BASTION_SELFSERVICE_ENABLED and (
                not BASTION_SELFSERVICE_GROUP or BASTION_SELFSERVICE_GROUP in groups)
            allowed = [BASTION_SELFSERVICE_GROUP] if BASTION_SELFSERVICE_GROUP else []
            access = {'decision': 'granted' if ok else 'denied', 'allowedGroups': allowed,
                      'grantedBy': [g for g in groups if g in allowed], 'rule': None,
                      'source': 'navigateur-confine'}
        elif deployed.get(a['id']) is False:
            access = {'decision': 'not_deployed', 'allowedGroups': [], 'grantedBy': [],
                      'rule': None, 'source': 'inventaire'}
        else:
            access = dict(proxy.check(a['url'], groups), source='haproxy')
        items.append((a, kind, access))
    for r in rows:
        targets = parse_groups(r['groups'])
        if not targets:
            continue
        tile = publication_tile(r, targets)
        holders = read.get(r['connection_id'], [])
        launch = [g for g in groups if g in holders]
        if guac_access is None:
            access = {'decision': 'unknown', 'allowedGroups': holders, 'grantedBy': launch,
                      'rule': "application 'guacamole' absente du catalogue", 'source': 'guacamole'}
        elif guac_access['decision'] != 'granted':
            access = dict(guac_access, source='haproxy')
        else:
            access = {'decision': 'granted' if launch else 'denied', 'allowedGroups': holders,
                      'grantedBy': launch, 'rule': None, 'source': 'guacamole'}
        items.append((tile, 'publication', access))

    # Ordre de l'accueil : celui du catalogue (/api/catalogue), puis l'ordre de la vue
    # (un id absent de `order` passe apres, cf. AppsHome.jsx).
    items.sort(key=lambda t: (t[0].get('order') or 0, (t[0].get('label') or '').lower()))
    rank = {i: n for n, i in enumerate(pres['order'])}
    items.sort(key=lambda t: rank.get(t[0]['id'], len(rank)))
    out = []
    for a, kind, access in items:
        served = served_to(a, groups)
        masked = a['id'] in hidden
        out.append({'id': a['id'], 'label': a['label'], 'kind': kind, 'type': a['type'],
                    'icon': a.get('icon') or 'link',
                    'displayLabel': pres['labels'].get(a['id']) or a['label'],
                    'url': a['url'], 'displayGroups': a['groups'], 'served': served,
                    'masked': masked, 'displayed': served and not masked,
                    'access': access})
    for i in out:
        i['verdict'] = _tile_verdict(entry, i['displayed'], i['access']['decision'])

    # Droits : une ligne par entree de la matrice, tuile ou non (manifeste, rights).
    tiles = {i['id']: i for i in out if i['kind'] != 'publication'}
    links = [i for i in out if i['kind'] == 'link']
    pubs = [i for i in out if i['kind'] == 'publication']
    admin = PORTAL_ADMIN_GROUP in groups
    rights = []
    for d in rights_decl:
        rid, url = d['id'], d.get('url')
        consumers = []
        if rid in tiles:
            consumers.append({'kind': 'tile', 'ref': rid, 'reachable': tiles[rid]['displayed']})
        consumers += [{'kind': 'tile', 'ref': l['id'], 'reachable': l['displayed']}
                      for l in links if l['id'] != rid and _link_targets(l['url'], rid, url)]
        # Lancer une publication passe par l'adresse de Guacamole (routes/launch.py).
        if rid == 'guacamole':
            consumers += [{'kind': 'publication', 'ref': p['id'], 'reachable': p['displayed']}
                          for p in pubs]
        # Routes de pilotage : garde admin d'api-v2 (_proxy_app).
        consumers += [{'kind': 'api', 'ref': r, 'reachable': admin} for r in d.get('apiRoutes') or []]
        if rid in tiles:
            access = tiles[rid]['access']
        elif url:
            access = dict(proxy.check(url, groups), source='haproxy')
        elif d.get('apiRoutes'):
            access = {'decision': 'granted' if admin else 'denied',
                      'allowedGroups': [PORTAL_ADMIN_GROUP],
                      'grantedBy': [PORTAL_ADMIN_GROUP] if admin else [], 'rule': None,
                      'source': 'api-v2'}
        else:
            access = {'decision': 'unknown', 'allowedGroups': [], 'grantedBy': [],
                      'rule': "droit sans adresse ni route d'API", 'source': 'inventaire'}
        rights.append({'id': rid, 'url': url, 'launch': d.get('launch'), 'access': access,
                       'consumers': consumers,
                       'verdict': _right_verdict(entry, access['decision'], consumers)})
    return jsonify({'groups': groups,
                    'portalEntry': {'allowed': entry, 'groups': entry_groups},
                    'audience': audience, 'items': out, 'rights': rights})
