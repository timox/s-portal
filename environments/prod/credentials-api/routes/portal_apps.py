#!/usr/bin/env python3
"""Routes absorbees de portal-api (Node, environments/prod/portal/api/server.js).

Port a l'IDENTIQUE des seules familles routees en prod par HAProxy
(ACL is_apps_list / is_portailui / is_haproxy_cfg /
is_app_state / is_users_groups) — memes chemins, memes cles JSON, memes
codes HTTP, memes messages d'erreur. Le front ne doit pas voir la difference.

Sources de donnees :
  - catalogue        : projection de l'INVENTAIRE (arch.catalogue du
                       policy-manifest, rendu par Ansible). Lecture seule : le
                       catalogue se change dans le YAML puis au deploiement.
  - haproxy.cfg      : HAPROXY_CFG_PATH (monte ro — plus de docker exec)
  - etat conteneurs  : relais vers api-v2 (API_V2_URL), les agents rapportent

Pas de fallback silencieux : dependance down = code d'erreur explicite
(502/503 + JSON {error, code}), comme le Node.
"""

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

from flask import Blueprint, jsonify, request
import requests as http_requests

from auth import verify_user_header, ADMIN_GROUPS
import roles
from config import (
    DOMAIN, PORTAL_ADMIN_GROUP, PORTAL_USER_GROUP, PORTAL_CORRESPONDANTS_GROUP,
    HAPROXY_CFG_PATH,
    API_V2_URL, CORE_AGENT_NAME, DNS_EXTERNAL_NS, DNS_INTERNAL_NS,
)

logger = logging.getLogger(__name__)

# Ordre des audiences : meme source que routes/content.py (inventaire).
from routes.content import VIEW_AUDIENCES  # noqa: E402

portal_apps_bp = Blueprint('portal_apps', __name__)

# Catalogue : projection de l'inventaire, lue dans le policy-manifest rendu par
# Ansible. Aucun fichier de donnees editable ici — ni applications.json, ni
# portal-apps-config.js : deux copies de plus de la meme declaration, que l'API
# pouvait reecrire par-dessus le rendu Ansible.


def _is_admin():
    """Gate admin du portail — meme mecanisme que le reste de credentials-api
    (ADMIN_GROUPS sur request.groups poses par verify_user_header)."""
    return bool(ADMIN_GROUPS.intersection(getattr(request, 'groups', []) or []))


def _admin_refused():
    """403 au format exact du Node (le front affiche ce message)."""
    return jsonify({'error': 'Acces refuse - groupe admin requis'}), 403


def _iso_now_ms():
    """Equivalent de Date.toISOString() : millisecondes + suffixe Z."""
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def _parse_authorized_groups(cfg):
    """Lit les groupes des ACL HAProxy exactes, avec compatibilité pré-bascule.

    Le rendu courant encode une liste CSV avec des frontières regex. Les
    antislashs ajoutés par ``regex_escape`` protègent HAProxy mais ne font pas
    partie du nom de groupe présenté dans la matrice. Le format historique
    ``-m sub`` reste lisible pendant une bascule où le cœur n'a pas encore été
    rechargé ; il ne doit plus être produit par le template.
    """
    groups = {}
    exact = re.compile(
        r'^\s*acl\s+(\w+)_authorized\s+var\([^)]+\)\s+-m\s+reg\s+'
        r'\(\^\|,\)\[\[:space:\]\]\*(.+?)\[\[:space:\]\]\*\(,\|\$\)\s*$',
        re.M,
    )
    for match in exact.finditer(cfg):
        group = re.sub(r'\\(.)', r'\1', match.group(2))
        groups.setdefault(match.group(1), []).append(group)

    legacy = re.compile(
        r'^\s*acl\s+(\w+)_authorized\s+var\([^)]+\)\s+-m\s+sub\s+(\S+)',
        re.M,
    )
    for match in legacy.finditer(cfg):
        groups.setdefault(match.group(1), []).append(match.group(2))
    return groups


def _inventory_apps():
    """Applications declarees par l'inventaire (arch.catalogue du policy-manifest).

    CE QUI EST AU MANIFESTE EST PUBLIE : aucun filtre ici. Un lien qui ne
    fonctionne pas se corrige dans l'inventaire, pas en le masquant a la lecture.
    Les groupes viennent de sportal_access_matrix, deja fusionnes au manifeste.

    Leve si le manifeste est absent/illisible : chaque route decide de son code
    d'erreur, aucun catalogue de repli n'est invente."""
    from config import POLICY_MANIFEST_PATH
    with open(POLICY_MANIFEST_PATH, encoding='utf-8') as f:
        manifest = json.load(f)
    out = []
    for a in ((manifest.get('arch') or {}).get('catalogue') or []):
        if not a.get('id') or not a.get('url'):
            continue
        out.append({
            'id': a['id'],
            'name': a.get('name') or a['id'],
            'url': a['url'],
            'icon': a.get('icon') or 'link',
            'description': a.get('description') or a.get('name') or a['id'],
            'order': a.get('order', 0),
            'category': 'proxysite' if a.get('type') == 'proxysite' else 'app',
            'groups': list(a.get('userGroups') or []) + list(a.get('adminGroups') or []),
        })
    out.sort(key=lambda x: (x.get('order') or 0, (x.get('name') or '').lower()))
    return out


def _visible_apps():
    """Applications de l'inventaire visibles de l'appelant : une application dont
    tous les groupes sont reserves n'est rendue qu'a sa population et aux roles
    qui la gerent (roles.app_visible). Admin : toutes."""
    return [a for a in _inventory_apps() if roles.app_visible(a['groups'])]


# ============================================
# /api/applications — catalogue inventaire
# ============================================

@portal_apps_bp.route('/api/applications', methods=['GET'])
@verify_user_header
def get_applications():
    """Liste des applications declarees par l'inventaire.

    LECTURE SEULE. Il n'y a plus de POST : le catalogue se modifie dans
    l'inventaire (sportal_portal_apps) puis au deploiement. Une ecriture ici
    reecrivait un fichier rendu par Ansible — perdue au deploiement suivant, et
    mensongere entre-temps."""
    try:
        return jsonify(_visible_apps())
    except Exception as e:
        logger.error(f'Erreur lecture catalogue inventaire: {e}')
        return jsonify({'error': "Catalogue indisponible : policy-manifest illisible. "
                                 "Verifier que deploy-core.yml a rendu le manifeste.",
                        'code': 'manifest_unavailable'}), 503


# ============================================
# /api/applications/portail-ui/* — config, categories, capabilities, dns-check
# ============================================

@portal_apps_bp.route('/api/applications/portail-ui/config', methods=['GET'])
@verify_user_header
def get_portal_config():
    """Configuration du portail (domaine, groupes, apps de l'inventaire), avec les
    ROLES de l'appelant et ses CAPACITES effectives : le front affiche une entree
    de navigation selon la capacite, jamais selon un nom de role."""
    porte = set(getattr(request, 'groups', []) or [])
    try:
        body = {
            'domain': DOMAIN,
            'groups': {
                'superAdmin': PORTAL_ADMIN_GROUP,
                'correspondants': PORTAL_CORRESPONDANTS_GROUP,
                'users': PORTAL_USER_GROUP,
            },
            # Audiences de l'affichage, DANS L'ORDRE declare a l'inventaire. Le
            # front s'en sert pour proposer la bascule de vue ; il ne connait
            # aucun nom de groupe en dur. Seules celles de l'appelant ou visibles
            # de l'un de ses roles (meme regle que la lecture par ?group=).
            'viewAudiences': [g for g in VIEW_AUDIENCES
                              if g in porte or roles.group_visible(g)],
            'applications': {a['id']: a for a in _visible_apps()},
            'roles': [roles.role_view(r) for r in roles.caller_roles()],
            'capabilities': roles.caller_capabilities(),
        }
        # Admin seul : tous les roles, pour designer un role emetteur. Un
        # non-admin ne les recoit pas (ils nomment les groupes reserves).
        if roles.is_admin():
            body['roleCatalogue'] = [roles.role_view(r) for r in roles.ROLES]
        return jsonify(body)
    except Exception as e:
        logger.error(f'Erreur recuperation config: {e}')
        # Meme contrat que /api/applications : la source est l'inventaire, une
        # source illisible se dit, elle ne se remplace pas par un catalogue vide.
        return jsonify({'error': "Catalogue indisponible : policy-manifest illisible. "
                                 "Verifier que deploy-core.yml a rendu le manifeste.",
                        'code': 'manifest_unavailable'}), 503


# Pas de routes /portail-ui/categories : elles lisaient et REECRIVAIENT
# applications.json (fichier rendu par Ansible), et aucun front ne les appelait.
# Une categorie d'affichage, si elle revient un jour, se declare dans
# l'inventaire comme le reste.


# Descripteur DYNAMIQUE des applis, derive des variables d'environnement (le
# store = .env rendu par Ansible depuis l'inventaire, charge via env_file).
# Convention <APP>_<PROP>. Secrets JAMAIS exposes (deny SECRET/PASSWORD/TOKEN
# et suffixes *_KEY/*_PASS).
# Matrice ACL : libelles affiches a la place d'une liste de groupes quand le
# proxy n'en exige aucun. Tout le reste est un nom de groupe, quelle que soit la
# convention de nommage de l'annuaire.
ACL_LABEL_OIDC = "Gere par l'app"
ACL_LABEL_ANY_USER = 'Tout authentifie'

CAP_PROPS = {
    'HOSTNAME': 'hostname', 'URL': 'url',
    'BACKEND_HOST': 'backendHost', 'BACKEND_PORT': 'backendPort',
    'OIDC_CLIENT_ID': 'oidcClientId', 'VERSION': 'version',
}
_SECRET_ENV_RE = re.compile(r'(SECRET|PASSWORD|TOKEN)', re.IGNORECASE)
_SECRET_SUFFIX_RE = re.compile(r'_(KEY|KEYS|PASS)$', re.IGNORECASE)


def _is_secret_env_key(key):
    return bool(_SECRET_ENV_RE.search(key) or _SECRET_SUFFIX_RE.search(key))


@portal_apps_bp.route('/api/applications/portail-ui/capabilities', methods=['GET'])
@verify_user_header
def get_capabilities():
    if not _is_admin():
        return _admin_refused()
    try:
        env = os.environ
        apps = {}
        # 1) Ancrer la liste sur les flags DEPLOY_<APP> : seul signal "c'est une
        #    appli deployable" (elimine le bruit des variables sans flag).
        for key, value in env.items():
            m = re.match(r'^DEPLOY_(.+)$', key)
            if m:
                app_id = m.group(1).lower()
                apps[app_id] = {'id': app_id, 'deployed': str(value).lower() == 'true'}
        # 2) Attacher les proprietes UNIQUEMENT aux applis connues (prefixe = app).
        for key, value in env.items():
            if _is_secret_env_key(key):
                continue
            for suffix, prop in CAP_PROPS.items():
                if key.endswith('_' + suffix):
                    app_id = key[:-(len(suffix) + 1)].lower()
                    if app_id in apps:
                        apps[app_id][prop] = value
                    break
        return jsonify({
            'generatedFrom': 'env',
            'domain': env.get('DOMAIN') or None,
            'keycloakIssuer': env.get('KEYCLOAK_ISSUER') or None,
            'apps': apps,
        })
    except Exception as e:
        logger.error(f'Erreur /api/capabilities: {e}')
        return jsonify({'error': 'Erreur serveur'}), 500


def _dns_resolve_with(hostname, ns_ip):
    """Resolution A via un NS impose (ns_ip) ou le resolveur systeme (None).
    Codes d'erreur alignes sur ceux de node:dns (le front les affiche)."""
    # Import paresseux : dnspython n'est requis que par cette route.
    import dns.exception
    import dns.resolver
    try:
        if ns_ip:
            resolver = dns.resolver.Resolver(configure=False)
            resolver.nameservers = [ns_ip]
        else:
            resolver = dns.resolver.Resolver()
        resolver.lifetime = 5
        answer = resolver.resolve(hostname, 'A')
        addresses = [r.address for r in answer]
        return {'ip': addresses[0] if addresses else None, 'error': None}
    except dns.resolver.NXDOMAIN:
        return {'ip': None, 'error': 'ENOTFOUND'}
    except dns.resolver.NoAnswer:
        return {'ip': None, 'error': 'ENODATA'}
    except dns.exception.Timeout:
        return {'ip': None, 'error': 'ETIMEOUT'}
    except Exception as e:
        return {'ip': None, 'error': str(e)}


@portal_apps_bp.route('/api/applications/portail-ui/dns-check', methods=['GET'])
@verify_user_header
def dns_check():
    """Verification d'exposition DNS : resolution externe vs interne."""
    hostname = (request.args.get('hostname') or '').strip()
    if not hostname or len(hostname) > 253:
        return jsonify({'error': 'hostname requis'}), 400
    if not re.match(r'^[a-zA-Z0-9._-]+$', hostname):
        return jsonify({'error': 'hostname invalide'}), 400

    try:
        results = {}

        ext = _dns_resolve_with(hostname, DNS_EXTERNAL_NS)
        results['external_ip'] = ext['ip']
        results['external_error'] = ext['error']
        results['external_ns'] = DNS_EXTERNAL_NS

        internal = _dns_resolve_with(hostname, DNS_INTERNAL_NS or None)
        results['internal_ip'] = internal['ip']
        results['internal_error'] = internal['error']

        results['hostname'] = hostname
        return jsonify(results)
    except Exception as e:
        return jsonify({'error': 'Erreur resolution DNS', 'details': str(e)}), 500


# ============================================
# /api/applications/haproxy/config — matrice ACL parsee du haproxy.cfg rendu
# ============================================

@portal_apps_bp.route('/api/applications/haproxy/config', methods=['GET'])
@verify_user_header
def get_haproxy_config():
    """Parse le haproxy.cfg RENDU (monte ro) et retourne la matrice ACL.
    Extrait host_<name>, is_oidc_native, acl <name>_authorized + deny rules.
    Meme parsing et meme projection que le portal-api Node."""
    if not _is_admin():
        return _admin_refused()

    try:
        with open(HAPROXY_CFG_PATH, encoding='utf-8') as f:
            cfg = f.read()
    except Exception as e:
        return jsonify({'error': 'Lecture haproxy.cfg impossible', 'detail': str(e)}), 500

    # host_<name> hdr(host) -i <fqdn>
    hosts = {}
    for m in re.finditer(r'^\s*acl\s+host_(\S+)\s+hdr\(host\)\s+-i\s+(\S+)', cfg, re.M):
        hosts[m.group(1)] = m.group(2)

    # is_oidc_native hdr(host) -i <f1> <f2> ...
    oidc_match = re.search(r'^\s*acl\s+is_oidc_native\s+hdr\(host\)\s+-i\s+(.+)$', cfg, re.M)
    oidc_hosts = set(oidc_match.group(1).strip().split()) if oidc_match else set()

    # <name>_authorized : une ACL exacte par groupe, plusieurs lignes = OU.
    groups_by_name = _parse_authorized_groups(cfg)

    # deny rules : deny 403 if host_<name> ... !<name>_authorized
    denied_names = set()
    for m in re.finditer(r'http-request\s+deny\s+deny_status\s+403\s+if\s+host_(\S+)[^\n]*?!(\w+)_authorized', cfg):
        denied_names.add(m.group(1))

    # use_backend bk_<x> if host_<y>
    backends = {}
    for m in re.finditer(r'^\s*use_backend\s+(bk_\S+)\s+if\s+host_(\S+)', cfg, re.M):
        backends[m.group(2)] = m.group(1)

    rows = []
    for name, fqdn in hosts.items():
        is_oidc = fqdn in oidc_hosts
        has_gate = name in denied_names
        if is_oidc:
            enforcement = 'OIDC natif (bypass)'
        elif has_gate:
            enforcement = 'oauth2-proxy + groupes'
        else:
            enforcement = 'oauth2-proxy'
        rows.append({
            'service': name,
            'host': fqdn,
            'enforcement': enforcement,
            'groups': (groups_by_name.get(name) or []) if has_gate
                      else [ACL_LABEL_OIDC if is_oidc else ACL_LABEL_ANY_USER],
            'backend': backends.get(name, '-'),
            'note': '',
        })

    # Rules path-based (pas d'hostname specifique) — MSS et admin APIs
    if re.search(r'use_backend\s+bk_anssi_', cfg):
        rows.append({
            'service': 'mss', 'host': '/mss/*', 'enforcement': 'oauth2-proxy + groupes',
            'groups': [PORTAL_ADMIN_GROUP], 'backend': 'bk_anssi_*',
            'note': 'Sous-chemin du portail',
        })
    if re.search(r'http-request\s+deny\s+deny_status\s+403\s+if\s+is_admin_api[^\n]*?!is_portal_admin', cfg):
        rows.append({
            'service': 'APIs admin', 'host': '/api/{docker,tailscale,authz,keycloak,dns-check}/*',
            'enforcement': 'HAProxy + portal-api', 'groups': [PORTAL_ADMIN_GROUP],
            'backend': 'bk_portal_api', 'note': 'Double verification (HAProxy + backend)',
        })

    # Toutes les routes use_backend (pas que host-based)
    routes = []
    for m in re.finditer(r'^\s*use_backend\s+(\S+)\s+if\s+(.+?)$', cfg, re.M):
        routes.append({'backend': m.group(1), 'condition': m.group(2).strip()})

    # Backends + servers (parser par bloc backend)
    backend_blocks = {}
    for bm in re.finditer(
            r'^backend\s+(\S+)([\s\S]*?)(?=^(?:backend|frontend|listen|defaults|global)\s|\Z)',
            cfg, re.M):
        servers = []
        for sm in re.finditer(r'^\s*server\s+(\S+)\s+(\S+)', bm.group(2), re.M):
            servers.append({'name': sm.group(1), 'target': sm.group(2)})
        backend_blocks[bm.group(1)] = servers

    # Regles auth/deny (http-request deny / lua auth-request)
    auth_rules = [m.group(1).strip() for m in re.finditer(
        r'^\s*(http-request\s+(?:deny|lua\.auth-request|redirect)[^\n]+)', cfg, re.M)]

    # Rate limiting (stick-table + sc_inc / sc_clr / track-sc)
    rate_rules = [m.group(1).strip() for m in re.finditer(
        r'^(stick-table[^\n]+|.*track-sc\d+\s+\S+\s*[^\n]*|.*sc_inc_gpc\d+[^\n]*|.*sc_http_req_rate[^\n]*)',
        cfg, re.M)]

    # Synthese
    groups_used = set()
    for r in rows:
        for g in r['groups']:
            if g not in (ACL_LABEL_OIDC, ACL_LABEL_ANY_USER):
                groups_used.add(g)
    by_enforcement = {}
    for r in rows:
        by_enforcement[r['enforcement']] = by_enforcement.get(r['enforcement'], 0) + 1

    summary = {
        'services_count': len(rows),
        'backends_count': len(backend_blocks),
        'backends_total_servers': sum(len(s) for s in backend_blocks.values()),
        'routes_count': len(routes),
        'oidc_native_count': len(oidc_hosts),
        'group_gated_count': len(denied_names),
        'auth_rules_count': len(auth_rules),
        'rate_rules_count': len(rate_rules),
        'unique_groups': sorted(groups_used),
        'by_enforcement': by_enforcement,
        'cfg_lines': len(cfg.split('\n')),
        'cfg_bytes': len(cfg),
    }

    return jsonify({
        'rows': rows,
        'summary': summary,
        'cfg': cfg,
        'routes': routes,
        'backends': backend_blocks,
        'auth_rules': auth_rules,
        'rate_rules': rate_rules,
        'parsedAt': _iso_now_ms(),
    })


# ============================================
# /api/applications/{id}/state — relais api-v2 (agents de flotte)
# ============================================

@portal_apps_bp.route('/api/applications/<app_id>/state', methods=['GET'])
@verify_user_header
def get_application_state(app_id):
    """Conteneurs de la VM qui heberge l'application. api-v2 agrege la flotte
    (GET /api/vms) en interrogeant l'agent de chaque VM : on lit un fait
    rapporte, on ne lance aucune commande. Une VM injoignable n'est pas une
    VM vide -> erreur explicite, pas de repli."""
    if not _is_admin():
        return _admin_refused()

    app_id = str(app_id or '')
    if not re.match(r'^[A-Za-z0-9_.-]+$', app_id):
        return jsonify({'error': 'Identifiant d application invalide'}), 400

    try:
        r = http_requests.get(
            f'{API_V2_URL}/api/vms',
            headers={
                'X-Forwarded-User': request.headers.get('X-Forwarded-User', ''),
                'X-Forwarded-Groups': request.headers.get('X-Forwarded-Groups', ''),
            },
            timeout=10,
        )
        if not r.ok:
            return jsonify({'error': f'api-v2 a repondu {r.status_code}',
                            'code': 'upstream_error'}), 502
        agents = (r.json().get('data') or {}).get('agents') or {}

        # Quel agent heberge cette application ? Le registre nomme chaque
        # satellite d'apres son service ; sans satellite dedie -> le coeur.
        host = app_id if app_id in agents else CORE_AGENT_NAME
        agent = agents.get(host)
        if not agent:
            return jsonify({'error': f'aucun agent pour {host}', 'code': 'not_found'}), 404
        if not agent.get('reachable'):
            return jsonify({'error': f'agent {host} injoignable',
                            'code': 'agent_unreachable'}), 503

        container_list = (agent.get('metrics') or {}).get('containerList') or []
        # Cles absentes omises (comme JSON.stringify avec undefined cote Node).
        containers = sorted(
            [{k: c.get(k) for k in ('name', 'status', 'health', 'image', 'tag', 'conformance')
              if k in c} for c in container_list],
            key=lambda c: c.get('name') or '',
        )
        return jsonify(containers)
    except Exception as e:
        logger.error(f'state {app_id}: {e}')
        return jsonify({'error': 'api-v2 injoignable', 'code': 'upstream_unreachable'}), 502

