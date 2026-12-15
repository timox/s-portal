#!/usr/bin/env python3
"""api-v2 — instance dédiée au traitement des demandes (cf AGENT-API-DESIGN D1).

DISTINCTE des agents : api-v2 est le « cœur » qui rassemble le DÉCLARÉ (inventaire)
et l'OBSERVÉ (agents), calcule un verdict factuel, fait la DÉCOUVERTE entre pairs
(S13b) et lit les LOGS du cœur (rsyslog agrégé, D3). Ne tranche jamais quelle valeur
est « la bonne » (CAPABILITIES §5). Même enveloppe S3 que les agents (kind:"core").

Endpoints (URL par objet, spec figé) :
  GET /api/vms                              -> flotte : objets Agent (santé + capabilities)
  GET /api/vms/{host}/agent                 -> un agent (properties live, proxy)
  GET /api/vms/{host}/agent/capabilities    -> capabilities d'un agent (proxy)
  GET /api/vms/fleet/capabilities           -> DÉCOUVERTE : capability -> agents qui la détiennent
  GET /api/logs                             -> objet Log (rsyslog du cœur) ; query params :
                                               (aucun)=hôtes source ; ?host==fichiers de l'hôte ;
                                               ?host=&file= (ou &container=) [&tail=N]=tail du flux
  GET /api/vms/fleet/healthz                -> vivacité (public)
  *   /api/applications/{id}/api/{subpath}  -> proxy générique vers l'API d'une app (cred OpenBao)

Note : api-v2 PROXIFIE l'agent natif. Un SEUL modèle object-URL de bout en bout :
api-v2 appelle l'agent sur `/api/vms/<host>/agent/*` (l'agent, local à sa VM,
ignore la valeur <host>) — mêmes URL que celles exposées, zéro traduction.

Modèle : pas de token (D2) ; allowlist IP ; gate oauth2+admin en amont (HAProxy),
X-Forwarded-Groups propagé (et re-propagé aux agents) ; pas de cache (S9) ;
agent injoignable = `agent_unreachable` remonté, jamais masqué.

Config (env) :
  AGENTS          registre CSV "host=url" (ex: "portail-ansible=http://agent-test:9099")
                  -> en prod, rendu depuis l'inventaire par Ansible.
  AGENT_EXPECTED_VERSION  version attendue (def 1.0) pour le verdict version-skew
  SYSLOG_DIR      racine des logs agrégés sur le cœur (def /syslog-logs)
  API_V2_PORT     def 9100
  ALLOWLIST / PORTAL_ADMIN_GROUP : idem agent
  PORTAL_ROLES    roles de portail (JSON) : gate par capacite logs.read / fleet.view
"""
import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get('API_V2_PORT', '9100'))
EXPECTED_VERSION = os.environ.get('AGENT_EXPECTED_VERSION', '1.0')
# Tag attendu des 11 images du lot (= pomeguac_release_version, rendu dans .env
# par pomeguac_config). Sert à qualifier chaque conteneur observé : sans lui, une
# dérive comme guacamole-web resté en v3.9.0 face à un lot v3.12.0 reste invisible.
# Vide -> conformance='unknown' (on ne devine pas, cf. « jamais de fallback »).
EXPECTED_IMAGE_TAG = os.environ.get('POMEGUAC_IMAGE_TAG', '')
# Namespace des images du lot. Tout le reste (haproxy, postgres, oauth2-proxy,
# anssi-*) est légitimement hors lot et n'est PAS évalué.
BUNDLE_PREFIX = os.environ.get('POMEGUAC_IMAGE_PREFIX', f"ghcr.io/{os.environ.get('POMEGUAC_GITHUB_OWNER', '')}/pomeguac/")
SYSLOG_DIR = os.path.realpath(os.environ.get('SYSLOG_DIR', '/syslog-logs'))
ALLOWLIST = [ip.strip() for ip in os.environ.get('ALLOWLIST', '').split(',') if ip.strip()]
# Obligatoire, sans repli : le nom vient de l'inventaire, jamais du code.
ADMIN_GROUP = os.environ.get('PORTAL_ADMIN_GROUP')
if not ADMIN_GROUP:
    raise RuntimeError('PORTAL_ADMIN_GROUP absent : rendu par pomeguac_config (dot_env.j2)')
# Plafond commun sur les corps de requete (A4-01) : Content-Length n'etait pas
# borne avant lecture, un appelant du reseau plat pouvait faire tenter une
# allocation arbitraire (aucune limite memoire cote conteneur non plus).
# Large par defaut (10 Mo) : les corps legitimes de cette API font quelques Ko.
MAX_BODY_SIZE = int(os.environ.get('API_V2_MAX_BODY_SIZE', str(10 * 1024 * 1024)))
# Roles de portail a perimetre (PORTAL_ROLES, JSON rendu par Ansible depuis
# pomeguac_portal_roles). api-v2 ne teste qu'une CAPACITE, jamais un role ni un
# groupe ecrit dans le code : `logs.read` ouvre /api/logs et /api/logs/archive,
# `fleet.view` ouvre GET /api/vms. Ni les logs ni la flotte ne sont filtres par
# population : un role a perimetre ne recoit simplement pas ces capacites.
# Catalogue ferme : le meme que credentials-api (roles.py) et que l'enumeration
# du contrat openapi.yaml.
CAPABILITIES = frozenset({
    'users.search', 'sessions.view', 'sessions.terminate',
    'drive.provision', 'presentation.write', 'announce.publish', 'documents.manage',
    'anomaly.declare', 'bastion.manage', 'policy.read', 'logs.read', 'fleet.view',
})


def load_role_capabilities(raw):
    """PORTAL_ROLES -> {groupe du role: capacites}. Absent ou invalide = echec au
    demarrage, comme credentials-api : sans roles, aucun gate n'est decidable."""
    if not raw:
        raise RuntimeError('PORTAL_ROLES absent : rendu par pomeguac_config (dot_env.j2)')
    roles = json.loads(raw)
    if not isinstance(roles, list):
        raise RuntimeError('PORTAL_ROLES : liste attendue')
    out = {}
    for r in roles:
        if not isinstance(r, dict):
            raise RuntimeError('PORTAL_ROLES : role invalide %r' % (r,))
        caps = frozenset(r.get('capabilities') or [])
        unknown = caps - CAPABILITIES
        if not r.get('id') or not r.get('group') or unknown:
            raise RuntimeError('PORTAL_ROLES : role invalide %r (capacites inconnues %s)'
                               % (r.get('id'), sorted(unknown)))
        out[r['group']] = out.get(r['group'], frozenset()) | caps
    return out


ROLE_CAPABILITIES = load_role_capabilities(os.environ.get('PORTAL_ROLES'))


def has_capability(cap, groups):
    """Vrai si `groups` (liste de noms) contient le groupe admin, ou le groupe
    d'un role qui porte `cap`."""
    if cap not in CAPABILITIES:
        raise ValueError('capacite inconnue : %s' % cap)
    if ADMIN_GROUP in groups:
        return True
    return any(cap in ROLE_CAPABILITIES.get(g, ()) for g in groups)


# Categories de logs structurees lisibles via GET /api/logs?category=<c>.
# Mapping category -> PROGRAMNAME (syslogtag) dans le store rsyslog du coeur.
# Une entree renvoyee est une LIGNE DE LOG parsee (LogEntry), pas un objet metier :
# on lit/filtre le store, on ne cree ni stockage ni source parallele.
LOG_CATEGORY_PROGRAM = {
    'session': 'session-trace',
    # Publications d'un correspondant : « untel a publie telle application aupres
    # de tel groupe », ajout comme retrait. Categorie DISTINCTE de session : ce
    # n'est pas un evenement de cycle de vie, et ca doit se filtrer seul.
    'affectation': 'affectation-trace',
}


def parse_structured_log_line(raw, host, program, category):
    """'TIMESTAMP HOST PROG {json}' -> LogEntry (dict) ou None si non parsable.

    Le JSON emis par credentials-api (session_trace) porte aujourd'hui
    {ts,type,username,client,ip,detail}. On mappe vers la forme LogEntry
    generique ; les cles cibles (timestamp/category/event/provenance/sessionId)
    sont aussi lues directement si une emission future les fournit deja
    (forward-compatible). Les champs de session sont des metadonnees optionnelles
    d'une ligne de log, pas un second modele reserve a category=session."""
    i = raw.find('{')
    if i < 0:
        return None
    try:
        payload = json.loads(raw[i:])
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    detail = payload.get('detail') if isinstance(payload.get('detail'), dict) else {}
    return {
        'timestamp': payload.get('timestamp') or payload.get('ts'),
        'host': host,
        'program': program,
        'message': payload.get('message') or detail.get('message'),
        'category': payload.get('category') or category,
        'event': payload.get('event') or payload.get('type'),
        'username': payload.get('username'),
        'sessionId': payload.get('sessionId') or detail.get('sessionId'),
        'provenance': payload.get('provenance') or payload.get('client'),
        'ip': payload.get('ip'),
        # detail complet (raison d'un forced_logout, ageSecs d'un login, realms
        # tues, status HTTP...) : metadonnee optionnelle exposee telle quelle pour
        # que la vue Surveillance affiche le pourquoi, pas seulement le quoi.
        'detail': detail or None,
    }


# Proxy générique /applications/{id}/api/* (AGENT-API-DESIGN : proxy à secret = cœur).
# Gate = le même admin que le reste (GG-ADMIN-PORTAIL) ; pas de groupe dédié (YAGNI).
# id=host:port,... des backends d'apps, rendu depuis l'inventaire (pomeguac_<app>_backend_*).
APP_BACKENDS = {}
for _it in os.environ.get('APP_BACKENDS', '').split(','):
    if '=' in _it:
        _k, _v = _it.split('=', 1)
        APP_BACKENDS[_k.strip()] = _v.strip().rstrip('/')
# OpenBao (KV v2) : source UNIQUE des creds admin d'app. Rien en env/hardcodé.
# Auth = AppRole (role_id/secret_id -> token court), pas de token statique.
OPENBAO_ADDR = os.environ.get('OPENBAO_ADDR', '').rstrip('/')
OPENBAO_ROLE_ID = os.environ.get('OPENBAO_ROLE_ID', '')
OPENBAO_SECRET_ID = os.environ.get('OPENBAO_SECRET_ID', '')
OPENBAO_MOUNT = os.environ.get('OPENBAO_MOUNT', 'secret')      # mount KV v2 existant
OPENBAO_PREFIX = os.environ.get('OPENBAO_PREFIX', 'apps/')     # secret/data/apps/<id>
# Listener OpenBao en TLS wildcard (CN != IP) -> skip-verify pour l'accès interne
# par IP (10.0.1.84), comme le bootstrap en loopback. Contexte dédié, non global.
_BAO_CTX = ssl.create_default_context()
_BAO_CTX.check_hostname = False
_BAO_CTX.verify_mode = ssl.CERT_NONE
_bao_token = {'value': None, 'exp': 0.0}  # cache token AppRole (login paresseux)
HOSTNAME = socket.gethostname()
NAME_RE = re.compile(r'^[A-Za-z0-9_.-]+$')


def parse_registry():
    reg = {}
    for item in os.environ.get('AGENTS', '').split(','):
        item = item.strip()
        if '=' in item:
            h, u = item.split('=', 1)
            reg[h.strip()] = u.strip().rstrip('/')
    return reg


REGISTRY = parse_registry()

# IP de la VM par agent (colonne « Conteneurs déployés »). L'endpoint d'un
# satellite porte son IP (http://10.0.1.86:9099) ; celui du cœur est un nom
# Docker (http://agent:9099) -> on retombe sur CORE_IP (IP hôte du cœur, injectée
# depuis l'inventaire via .env). Rien à déduire côté front : l'IP vient de l'API.
CORE_IP = os.environ.get('CORE_IP', '')


def agent_ip(base):
    import re as _re
    m = _re.search(r'//(\d+\.\d+\.\d+\.\d+)[:/]', base or '')
    return m.group(1) if m else (CORE_IP or None)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def envelope(data):
    return {'schemaVersion': '1.0', 'generatedAt': now_iso(),
            'source': {'kind': 'core', 'host': HOSTNAME, 'agentVersion': None},
            'data': data}


def agent_get(url, groups, timeout=5):
    """Appel d'un agent en propageant le groupe admin (S14b). Renvoie (ok, payload)."""
    req = urllib.request.Request(url, headers={'X-Forwarded-Groups': groups or ''})
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
        return True, json.loads(r.read())
    except Exception as e:
        return False, str(e)


def agent_health(host, base, groups):
    """Santé observée d'un agent : reachable + version réelle -> status.
    Object-URL /api/vms/<host>/agent/* (l'agent ignore <host>, c'est lui la cible)."""
    okh, _ = agent_get(base + '/api/vms/' + host + '/agent/healthz', groups, timeout=3)
    if not okh:
        return {'reachable': False, 'status': 'unreachable', 'version': None,
                'capabilities': [], 'checks': []}
    okc, cap = agent_get(base + '/api/vms/' + host + '/agent/capabilities', groups)
    data = cap.get('data', {}) if okc and isinstance(cap, dict) else {}
    ver = data.get('agentVersion')
    # `capabilities` = ce que l'agent SAIT faire (identique partout, meme image).
    # `checks`       = ce qui est DECLENCHABLE sur CETTE VM (ce que le deploiement
    #                  y a pose). Un agent sans socket HAProxy sait faire
    #                  haproxy-runtime, il ne peut simplement pas l'executer ici.
    capabilities = data.get('capabilities', [])
    checks = data.get('checks', [])
    status = 'ok' if ver == EXPECTED_VERSION else ('version-skew' if ver else 'unreachable')
    return {'reachable': True, 'status': status, 'version': ver,
            'expectedVersion': EXPECTED_VERSION,
            'capabilities': capabilities, 'checks': checks}


def agent_hostname(host, base, groups):
    """Hostname REEL de la VM (commande `hostname` cote agent, cf.
    agent.py:real_hostname() -- sonde `checks/hostname`, ajoutee le 19/09/2026
    expressement pour ce regroupement, jamais branchee ici jusqu'ici). None si
    injoignable/absent -- l'appelant retombe alors sur un nom de registre."""
    ok, payload = agent_get(base + '/api/vms/' + host + '/agent/checks/hostname', groups, timeout=3)
    data = payload.get('data', {}) if ok and isinstance(payload, dict) else {}
    return data.get('hostname') or None


def split_image_ref(ref):
    """Découpe une référence d'image en (repository, tag). Formes gérées :
      repo:tag  ·  repo@sha256:...  ·  repo (tag implicite `latest`, comme Docker).
    Le ':' du port d'un registre (`host:5000/img`) n'est PAS un séparateur de tag :
    on ne coupe que sur le dernier ':' situé après le dernier '/'."""
    if not ref or not isinstance(ref, str):
        return None, None
    if '@' in ref:                       # repo@sha256:... -> pas de tag
        return ref.split('@', 1)[0], None
    slash = ref.rfind('/')
    colon = ref.rfind(':')
    if colon > slash:
        return ref[:colon], ref[colon + 1:]
    return ref, 'latest'


def describe_container(c):
    """Un conteneur observé -> objet homogène + VERDICT de conformité au lot.

    `imageId` est l'identifiant LOCAL de l'image (Docker `.Image`), pas le digest
    du registre : il identifie le binaire en service, il ne se compare pas à ghcr.
    Le tag est donc le seul discriminant de dérive.

      local    : tag `local` -> BUILD SUR LA VM oublie en prod (le cas a attraper)
      bundle   : image du lot, tag == EXPECTED_IMAGE_TAG
      drift    : image du lot, tag != EXPECTED_IMAGE_TAG  (le cas .86 en v3.9.0)
      external : image amont (haproxy, postgres, anssi-*) -> non evaluee
      unknown  : image illisible, ou tag attendu non configure -> on ne devine pas
    """
    image = c.get('image')
    repository, tag = split_image_ref(image)
    if not repository:
        conformance = 'unknown'
    elif tag == 'local':
        # BUILD LOCAL OUBLIE : image construite sur la VM, jamais poussee, non
        # tracable a un commit. Teste AVANT le prefixe, car un tag `:local`
        # (ex. `guacamole-drive-scanner:local`) ne porte pas le namespace ghcr et
        # passerait pour une image amont.
        conformance = 'local'
    elif not repository.startswith(BUNDLE_PREFIX):
        conformance = 'external'
    elif not EXPECTED_IMAGE_TAG:
        conformance = 'unknown'
    else:
        conformance = 'bundle' if tag == EXPECTED_IMAGE_TAG else 'drift'
    return {
        'name': c.get('name'),
        'status': c.get('status'),
        'health': c.get('health'),
        'image': image,
        'repository': repository,
        'tag': tag,
        'imageId': c.get('digest'),
        'conformance': conformance,
        # Regroupement en Application : label natif com.docker.compose.project,
        # deja pose par l'agent (list_containers), pas recalcule ici. Une
        # Application = les conteneurs qui partagent ce 'project'. null pour un
        # conteneur hors compose.
        'project': c.get('project'),
        'service': c.get('service'),
    }


def agent_metrics(host, base, groups):
    """Métriques perf live d'un agent (CPU%, RAM%, disque le plus rempli + /data,
    conteneurs) dérivées de /api/vms/<host>/agent/properties (même appel proxifié
    par /api/vms/{host}/agent). Renvoie un dict ou None si injoignable/illisible.
    Champs identiques à l'ancien handler credentials-api admin_infra (source unique)."""
    ok, payload = agent_get(base + '/api/vms/' + host + '/agent/properties', groups, timeout=6)
    if not ok or not isinstance(payload, dict):
        return None
    data = payload.get('data') or {}
    h = data.get('host') or {}
    ncpu = h.get('ncpu')
    load = h.get('loadavg') or {}
    memtot = h.get('memTotalBytes')
    memavail = h.get('memAvailableBytes')
    mem_used_pct = None
    if memtot and memavail is not None:
        mem_used_pct = round((memtot - memavail) * 100.0 / memtot, 1)
    cpu_load_pct = None
    if ncpu and load.get('1m') is not None:
        cpu_load_pct = round(load['1m'] * 100.0 / ncpu, 1)
    # Disques : montage le plus rempli + la partition /data (volumes persistants).
    disks = h.get('disks') or []
    max_disk = None
    data_disk = None

    def _norm(d):
        try:
            pct = int(str(d.get('usePct', '0')).rstrip('%'))
        except (ValueError, TypeError):
            return None
        return {'mount': d.get('mount'), 'usePct': pct,
                'size': d.get('size'), 'used': d.get('used'), 'avail': d.get('avail')}

    for d in disks:
        nd = _norm(d)
        if nd is None:
            continue
        if max_disk is None or nd['usePct'] > max_disk['usePct']:
            max_disk = nd
        if d.get('mount') == '/data':
            data_disk = nd
    # Détail par conteneur : image/tag/imageId + verdict de conformité au lot.
    clist = [describe_container(c) for c in (data.get('containers') or [])]
    return {
        'hostname': h.get('hostname'), 'os': h.get('os'), 'uptime': h.get('uptime'),
        'ncpu': ncpu, 'loadavg': load or None, 'cpuLoadPct': cpu_load_pct,
        'memTotalBytes': memtot, 'memAvailableBytes': memavail, 'memUsedPct': mem_used_pct,
        'disks': disks, 'maxDisk': max_disk, 'dataDisk': data_disk,
        'containers': h.get('containers'), 'containersRunning': h.get('containersRunning'),
        'containerList': clist,
    }


def _bao_login():
    """Login AppRole -> token court mis en cache. Renvoie (ok, token|err).
    Même mécanisme d'accès pour TOUT consommateur (uniforme)."""
    now = time.time()
    if _bao_token['value'] and now < _bao_token['exp']:
        return True, _bao_token['value']
    if not (OPENBAO_ADDR and OPENBAO_ROLE_ID and OPENBAO_SECRET_ID):
        return False, 'openbao_not_configured'
    body = json.dumps({'role_id': OPENBAO_ROLE_ID, 'secret_id': OPENBAO_SECRET_ID}).encode()
    req = urllib.request.Request(OPENBAO_ADDR + '/v1/auth/approle/login', data=body,
                                 headers={'Content-Type': 'application/json'})
    try:
        auth = json.loads(urllib.request.urlopen(req, timeout=5, context=_BAO_CTX).read()).get('auth', {})
        tok, ttl = auth.get('client_token'), auth.get('lease_duration', 300)
        if not tok:
            return False, 'no client_token'
        _bao_token['value'], _bao_token['exp'] = tok, now + max(30, ttl - 15)
        return True, tok
    except Exception as e:
        return False, str(e)


def openbao_secret(app_id):
    """Lit les secrets d'une app : KV v2 <mount>/data/<prefix><id> (uniforme).
    Auth AppRole. Source UNIQUE des secrets. Renvoie (ok, obj|err)."""
    ok, tok = _bao_login()
    if not ok:
        return False, tok
    url = '%s/v1/%s/data/%s%s' % (OPENBAO_ADDR, OPENBAO_MOUNT, OPENBAO_PREFIX, app_id)
    req = urllib.request.Request(url, headers={'X-Vault-Token': tok})
    try:
        r = urllib.request.urlopen(req, timeout=5, context=_BAO_CTX)
        return True, json.loads(r.read()).get('data', {}).get('data', {})
    except Exception as e:
        return False, str(e)


def build_auth_header(secret):
    """(nom, valeur) d'en-tete d'auth depuis le secret OpenBao, ou None.
    Schemas :
      - basic  {scheme:basic, username, password} -> ('Authorization', 'Basic ...')
      - bearer {scheme:bearer, token}             -> ('Authorization', 'Bearer ...')
      - apikey {scheme:apikey, header?, token}    -> (header|'X-API-Key', token)
        (en-tete custom : certaines apps n'acceptent PAS Authorization)."""
    scheme = (secret.get('scheme') or 'basic').lower()
    if scheme == 'bearer':
        return ('Authorization', 'Bearer ' + secret.get('token', ''))
    if scheme == 'basic':
        import base64
        raw = '%s:%s' % (secret.get('username', ''), secret.get('password', ''))
        return ('Authorization', 'Basic ' + base64.b64encode(raw.encode()).decode())
    if scheme == 'apikey':
        return (secret.get('header') or 'X-API-Key', secret.get('token', ''))
    return None


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _err(self, code, msg, mc):
        self._send(code, {'error': msg, 'code': mc})

    def _allow(self):
        ip = self.client_address[0] if self.client_address else ''
        if ALLOWLIST and ip not in ALLOWLIST:
            self._err(403, 'IP source non autorisée', 'forbidden')
            return False
        return True

    def _groups(self):
        return self.headers.get('X-Forwarded-Groups', '') or ''

    def _fuser(self):
        """Identifiant de DOSSIER de l'utilisateur = preferred_username (username AD,
        SANS @ -> cohérent avec le front `me` et les dossiers existants).
        Fallback = partie locale de l'email."""
        u = (self.headers.get('X-Forwarded-Preferred-Username') or '').strip()
        if not u:
            u = (self.headers.get('X-Forwarded-User') or '').strip().split('@')[0]
        return u

    def _admin(self):
        if ADMIN_GROUP not in [x.strip() for x in self._groups().split(',')]:
            self._err(403, 'groupe admin requis', 'forbidden')
            return False
        return True

    def _capability(self, cap):
        """Gate par capacite (admin ou role qui la porte). 403 capability_required
        sinon, meme code que credentials-api."""
        groupes = [x.strip() for x in self._groups().split(',') if x.strip()]
        if has_capability(cap, groupes):
            return True
        self._send(403, {'error': 'Capacité requise : %s' % cap,
                         'code': 'capability_required', 'capability': cap})
        return False

    def _path(self):
        return self.path.split('?')[0].rstrip('/')

    def _is_app_proxy(self, p):
        """Détecte l'URL de proxy générique /api/applications/{id}/api/{subpath}."""
        parts = p.split('/')  # ['', 'api', 'applications', '{id}', 'api', ...]
        return (len(parts) >= 5 and parts[1] == 'api'
                and parts[2] == 'applications' and parts[4] == 'api')

    def do_GET(self):
        p = self._path()
        if p == '/api/vms/fleet/healthz':
            return self._send(200, {'status': 'ok'})
        # Proxy générique vers l'API NATIVE d'une app (gate dans _proxy_app : admin,
        # sauf sous-chemins self-service). Toute la LECTURE de l'API native d'une app
        # passe par ICI, VERBATIM — api-v2 ne reformule rien du natif.
        if self._is_app_proxy(p):
            return self._proxy_app('GET')
        if not self._allow():
            return
        # Logs du coeur (rsyslog agrege) — objet Log fusionne (query params).
        # Capacite logs.read, avant le gate admin global.
        if p == '/api/logs':
            if not self._capability('logs.read'):
                return
            return self._logs()
        # Archive des logs sur une periode : ce qu'un titulaire de logs.read
        # joint a son signalement pour que l'admin n'ait pas a fouiller.
        if p == '/api/logs/archive':
            if not self._capability('logs.read'):
                return
            from urllib.parse import urlparse, parse_qs
            return self._logs_archive(parse_qs(urlparse(self.path).query))
        # Topologie de la flotte : LECTURE ouverte par la capacite fleet.view.
        # Son titulaire constate l'état des VMs (joignables, à jour) pour qualifier
        # un incident avant de le transmettre. C'est de la lecture — le détail d'un
        # agent, la découverte et les ACTIONS (deploy, redémarrage…) restent
        # derrière le gate admin plus bas.
        if p == '/api/vms':
            if not self._capability('fleet.view'):
                return
            g = self._groups()
            # Plusieurs entrees REGISTRY peuvent pointer le MEME agent process
            # co-localise sur une seule VM (ex. openbao+privacyidea sur .84,
            # linshare+etherpad sur .87 -- constate en prod le 22/09/2026,
            # l'API affichait deux "noeuds" pour une seule machine). L'agent
            # ignore <host> dans l'URL (Object-URL, cf. agent_health) : le
            # regroupement se fait par IP, sans appel reseau supplementaire,
            # puis UNE seule interrogation par VM physique (pas une par role).
            by_ip = {}
            for host, base in REGISTRY.items():
                by_ip.setdefault(agent_ip(base) or base, []).append((host, base))
            fleet = {}
            for ip, entries in by_ip.items():
                roles = sorted(h for h, _ in entries)
                rep_host, rep_base = entries[0]
                health = agent_health(rep_host, rep_base, g)
                metrics = agent_metrics(rep_host, rep_base, g) if health.get('reachable') else None
                # Nom du noeud = hostname REEL de la VM (sonde dediee cote agent) ;
                # a defaut (injoignable, ou hostname absent) on retombe sur le
                # premier role du registre plutot que de masquer un noeud en panne.
                node_name = (agent_hostname(rep_host, rep_base, g) if health.get('reachable') else None) or roles[0]
                fleet[node_name] = {'endpoint': rep_base, 'ip': ip, 'roles': roles, **health, 'metrics': metrics}
            return self._send(200, envelope({'expectedImageTag': EXPECTED_IMAGE_TAG or None,
                                             'agents': fleet}))
        if not self._admin():
            return
        g = self._groups()
        parts = p.split('/')  # ['', 'api', 'vms'|'logs', ...]

        # Découverte : /api/vms/fleet/capabilities -> capability -> [agents]
        if p == '/api/vms/fleet/capabilities':
            disc = {}
            agents = {}
            for host, base in REGISTRY.items():
                h = agent_health(host, base, g)
                agents[host] = {'endpoint': base, 'reachable': h['reachable'], 'status': h['status']}
                for c in h['checks']:
                    disc.setdefault(c, []).append(host)
            return self._send(200, envelope({'capabilities': disc, 'agents': agents}))

        # Un agent : /api/vms/{host}/agent/<sub...> — proxy GÉNÉRIQUE vers l'agent.
        # {host} = clé du registre (nom, ex. linshare) OU IP présente dans son URL.
        if len(parts) >= 5 and parts[2] == 'vms' and parts[4] == 'agent':
            host = parts[3]
            base = REGISTRY.get(host) or next(
                (u for u in REGISTRY.values() if agent_ip(u) == host), None)
            if not base:
                return self._err(404, 'agent inconnu (hors inventaire)', 'not_implemented')
            # Forward de TOUT sous-chemin (properties par défaut, capabilities,
            # healthz, container-stats...). Object-URL de bout en bout : l'agent
            # ignore <host>, c'est lui la cible.
            sub = '/'.join(parts[5:]) if len(parts) >= 6 else 'properties'
            ok, payload = agent_get(base + '/api/vms/' + host + '/agent/' + sub, g)
            if not ok:
                return self._err(502, 'agent injoignable: %s' % payload, 'agent_unreachable')
            return self._send(200, payload)

        return self._err(404, 'route inconnue', 'not_implemented')

    # ------------------------------------------------------------------
    # Objet Log : GET /api/logs (fusion logs/hosts + syslog/hosts, déc. #12)
    # Query params : host, container|file, tail. Streaming SSE `follow` ABANDONNÉ.
    #   (aucun)               -> liste des hôtes source
    #   ?host=                -> fichiers/containers de l'hôte
    #   ?host=&file= (ou &container=) [&tail=N] -> tail du flux
    # ------------------------------------------------------------------
    def _logs(self):
        from urllib.parse import urlparse, parse_qs
        q = parse_qs(urlparse(self.path).query)
        # Lecture structuree par categorie (ex. category=session) : renvoie des
        # LogEntry parsees, filtrables par sessionId/username. Distinct du tail
        # brut (host+file -> lines[str]) qui reste inchange.
        category = (q.get('category') or [''])[0].strip()
        if category:
            return self._logs_by_category(category, q)
        host = (q.get('host') or [''])[0].strip()
        leaf = (q.get('file') or q.get('container') or [''])[0].strip()

        # Sans host : liste des hôtes source (rsyslog sur le cœur).
        if not host:
            try:
                hosts = sorted(d for d in os.listdir(SYSLOG_DIR)
                               if os.path.isdir(os.path.join(SYSLOG_DIR, d)))
            except Exception as e:
                return self._err(502, 'lecture logs cœur: %s' % e, 'upstream_unreachable')
            return self._send(200, envelope({'hosts': hosts}))

        if not NAME_RE.match(host):
            return self._err(400, 'host invalide', 'bad_request')
        hdir = os.path.realpath(os.path.join(SYSLOG_DIR, host))
        if not hdir.startswith(SYSLOG_DIR + os.sep) or not os.path.isdir(hdir):
            return self._err(404, 'hôte inconnu', 'not_implemented')

        # host sans leaf : liste des fichiers/containers de l'hôte.
        if not leaf:
            try:
                files = sorted(f for f in os.listdir(hdir)
                               if os.path.isfile(os.path.join(hdir, f)))
            except Exception as e:
                return self._err(502, 'lecture: %s' % e, 'upstream_unreachable')
            return self._send(200, envelope({'host': host, 'files': files}))

        # host + leaf : tail du flux.
        if not NAME_RE.match(leaf):
            return self._err(400, 'fichier invalide', 'bad_request')
        target = os.path.realpath(os.path.join(hdir, leaf))
        if not target.startswith(SYSLOG_DIR + os.sep):
            return self._err(400, 'path traversal', 'bad_request')
        if not os.path.isfile(target):
            return self._err(404, 'log introuvable', 'not_implemented')
        try:
            tail = int((q.get('tail') or ['200'])[0])
        except ValueError:
            tail = 200
        tail = max(1, min(tail, 2000))  # plafond serveur (S12)
        try:
            import collections
            with open(target, errors='replace') as f:
                lines = list(collections.deque(f, tail))
        except Exception as e:
            return self._err(502, 'lecture: %s' % e, 'upstream_unreachable')
        return self._send(200, envelope({'host': host, 'file': leaf, 'lines': lines}))

    def _logs_archive(self, q):
        """GET /api/logs/archive?from=&to= : archive tar.gz des lignes de la periode.

        Le magasin est du syslog brut : `Aug 11 00:06:41 <hote> <programme> ...`,
        SANS annee, avec rotation (.log, .log.1, .log.2.gz). On garde les lignes
        dont l'horodatage tombe dans la fenetre demandee, en attribuant l'annee de
        `from` — c'est la seule information disponible, et elle est exacte tant que
        la fenetre ne franchit pas un 31 decembre. Un MANIFEST le dit, plutot que
        de laisser croire a une precision qu'on n'a pas.

        Les .gz sont LUS eux aussi : sauter les fichiers tournes reviendrait a
        livrer une archive incomplete sans le dire."""
        import calendar, datetime, gzip, io, tarfile
        def parse(v):
            v = (v or '').strip().replace('T', ' ')
            for f in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d'):
                try:
                    return datetime.datetime.strptime(v, f)
                except ValueError:
                    continue
            return None
        debut = parse((q.get('from') or [''])[0])
        fin = parse((q.get('to') or [''])[0])
        if not debut or not fin:
            return self._err(400, 'parametres "from" et "to" requis (AAAA-MM-JJ[THH:MM])', 'bad_request')
        if fin <= debut:
            return self._err(400, '"to" doit etre posterieur a "from"', 'bad_request')
        # Description libre du probleme, saisie par le correspondant. Elle voyage
        # DANS l'archive (MANIFEST) : l'admin sait de quoi il s'agit sans avoir a
        # demander. Bornee pour ne pas gonfler le manifeste.
        note = ((q.get('note') or [''])[0] or '').strip()[:2000]

        mois = {m: i for i, m in enumerate(calendar.month_abbr) if m}
        def horodate(ligne):
            """'Aug 11 00:06:41 ...' -> datetime, ou None si la ligne n'en porte pas."""
            try:
                m, j, h = ligne[:3], ligne[4:6].strip(), ligne[7:15]
                mo = mois.get(m)
                if not mo:
                    return None
                hh, mm, ss = h.split(':')
                an = debut.year if mo >= debut.month else fin.year
                return datetime.datetime(an, mo, int(j), int(hh), int(mm), int(ss))
            except Exception:
                return None

        sortie = io.BytesIO()
        gardees = total = fichiers = 0
        with tarfile.open(fileobj=sortie, mode='w:gz') as tar:
            for racine, _, noms in os.walk(SYSLOG_DIR):
                for nom in sorted(noms):
                    chemin = os.path.join(racine, nom)
                    rel = os.path.relpath(chemin, SYSLOG_DIR)
                    try:
                        ouvre = gzip.open if nom.endswith('.gz') else open
                        with ouvre(chemin, 'rt', errors='replace') as f:
                            retenues = []
                            for ligne in f:
                                total += 1
                                t = horodate(ligne)
                                if t and debut <= t <= fin:
                                    retenues.append(ligne)
                    except Exception:
                        continue
                    if not retenues:
                        continue
                    fichiers += 1
                    gardees += len(retenues)
                    donnees = ''.join(retenues).encode('utf-8', 'replace')
                    info = tarfile.TarInfo(name=rel.replace('.gz', ''))
                    info.size = len(donnees)
                    tar.addfile(info, io.BytesIO(donnees))
            manifeste = (
                "Archive des journaux du portail\n"
                "Probleme signale : %s\n"
                "Periode demandee : %s -> %s\n"
                "Fichiers retenus : %d\n"
                "Lignes retenues  : %d (sur %d parcourues)\n"
                "\nLes horodatages du magasin ne portent pas l'annee : celle de la\n"
                "date de debut leur est attribuee. Exact tant que la periode ne\n"
                "franchit pas un changement d'annee.\n"
                % (note or '(non precise)', debut, fin, fichiers, gardees, total)
            ).encode('utf-8')
            info = tarfile.TarInfo(name='MANIFEST.txt')
            info.size = len(manifeste)
            tar.addfile(info, io.BytesIO(manifeste))

        corps = sortie.getvalue()
        nom = 'journaux-%s_%s.tar.gz' % (debut.strftime('%Y%m%d-%H%M'), fin.strftime('%Y%m%d-%H%M'))
        self.send_response(200)
        self.send_header('Content-Type', 'application/gzip')
        self.send_header('Content-Length', str(len(corps)))
        self.send_header('Content-Disposition', 'attachment; filename="%s"' % nom)
        self.end_headers()
        self.wfile.write(corps)

    def _logs_by_category(self, category, q):
        """GET /api/logs?category=<c>[&sessionId=&username=][&limit=N] : lignes de
        log structurees d'une categorie, parsees en LogEntry. Scanne le programme
        associe SUR TOUS les dossiers d'hotes du store (l'IP source d'un conteneur
        n'est pas stable) ; filtre sessionId/username ; recent -> ancien ; borne.
        Aucun stockage : on lit et parse le store rsyslog du coeur."""
        import collections
        program = LOG_CATEGORY_PROGRAM.get(category)
        if not program:
            return self._err(400, 'category inconnue', 'bad_request')
        want_sid = (q.get('sessionId') or [''])[0].strip()
        want_user = (q.get('username') or [''])[0].strip().lower()
        try:
            limit = int((q.get('limit') or ['20'])[0])
        except ValueError:
            limit = 20
        limit = max(1, min(limit, 500))  # plafond serveur
        fname = program + '.log'
        try:
            hosts = [d for d in os.listdir(SYSLOG_DIR)
                     if os.path.isdir(os.path.join(SYSLOG_DIR, d))]
        except Exception as e:
            return self._err(502, 'lecture logs cœur: %s' % e, 'upstream_unreachable')
        entries = []
        for host in hosts:
            fp = os.path.realpath(os.path.join(SYSLOG_DIR, host, fname))
            if not fp.startswith(SYSLOG_DIR + os.sep) or not os.path.isfile(fp):
                continue
            try:
                with open(fp, errors='replace') as f:
                    raw_lines = list(collections.deque(f, 2000))  # queue bornee par fichier
            except Exception:
                continue
            for raw in raw_lines:
                e = parse_structured_log_line(raw, host, program, category)
                if e is None:
                    continue
                if want_sid and (e.get('sessionId') or '') != want_sid:
                    continue
                if want_user and (e.get('username') or '').lower() != want_user:
                    continue
                entries.append(e)
        entries.sort(key=lambda x: x.get('timestamp') or '', reverse=True)
        return self._send(200, envelope({'category': category, 'entries': entries[:limit]}))

    def _purge_logs(self, apply):
        """Supprime les <name>.log dont <name> n'est plus un conteneur (ps -a) de
        l'hôte. SÉCU : si l'agent d'un hôte est injoignable, on SKIP cet hôte (aucune
        suppression) — jamais purger à l'aveugle. dry-run par défaut (apply=False)."""
        g = self._groups()
        report = {'apply': apply, 'hosts': {}}
        try:
            dirs = sorted(d for d in os.listdir(SYSLOG_DIR)
                          if os.path.isdir(os.path.join(SYSLOG_DIR, d)))
        except Exception as e:
            return self._err(502, 'lecture store: %s' % e, 'upstream_unreachable')
        for host in dirs:
            e = {'live': [], 'orphans': [], 'deleted': [], 'skipped': None}
            base = next((u for u in REGISTRY.values() if agent_ip(u) == host), None)
            if not base:
                e['skipped'] = 'aucun agent pour cet hôte'; report['hosts'][host] = e; continue
            ok, payload = agent_get(base + '/api/vms/' + host + '/agent/properties', g, timeout=6)
            if not ok:
                e['skipped'] = 'agent injoignable (aucune suppression)'; report['hosts'][host] = e; continue
            conts = ((payload or {}).get('data') or {}).get('containers') or (payload or {}).get('containers') or []
            live = set(c.get('name') for c in conts if c.get('name'))
            e['live'] = sorted(live)
            hdir = os.path.realpath(os.path.join(SYSLOG_DIR, host))
            if not hdir.startswith(SYSLOG_DIR + os.sep):
                e['skipped'] = 'path'; report['hosts'][host] = e; continue
            for f in sorted(os.listdir(hdir)):
                fp = os.path.join(hdir, f)
                if not os.path.isfile(fp) or not f.endswith('.log'):
                    continue
                if f[:-4] in live:
                    continue
                e['orphans'].append(f)
                if apply:
                    try:
                        os.remove(fp); e['deleted'].append(f)
                    except Exception as ex:
                        e.setdefault('errors', []).append(f + ': ' + str(ex))
            report['hosts'][host] = e
        return self._send(200, envelope(report))

    # ------------------------------------------------------------------
    # Proxy générique /api/applications/{id}/api/{subpath} (toutes méthodes)
    # Rend l'API d'une app gérée joignable via le cœur. Cred admin = OpenBao.
    # ------------------------------------------------------------------
    def _proxy_app(self, method):
        # Gate : allowlist IP TOUJOURS. Admin par défaut, SAUF les sous-chemins
        # self-service que l'app auto-restreint intrinsèquement à l'appelant.
        if not self._allow():
            return
        parts = self._path().split('/')  # ['','api','applications','{id}','api',...]
        if len(parts) < 5 or parts[2] != 'applications' or parts[4] != 'api':
            return self._err(404, 'route proxy invalide (attendu /applications/{id}/api/...)', 'not_implemented')
        app_id = parts[3]
        if not NAME_RE.match(app_id):
            return self._err(400, 'app id invalide', 'bad_request')
        subpath = '/'.join(parts[5:])
        # Le transport est la clé admin OpenBao : l'app ne s'auto-isole donc PAS par
        # utilisateur. Seuls /api/me/* et /api/credential-variables ciblent
        # intrinsèquement l'appelant -> authentifié suffit. TOUT le reste
        # RESTE admin côté api-v2, sinon fuite/écrasement inter-utilisateurs.
        SELF_SERVICE_SUBPATHS = {'me/credentials', 'credential-variables'}
        if subpath not in SELF_SERVICE_SUBPATHS:
            if not self._admin():
                return

        # Accès à l'api d'une app = TOUJOURS via son AGENT (jamais en direct ;
        # seul le déploiement Ansible se passe d'agent). L'agent, local à la VM de
        # l'app, porte la capability app-proxy et forwarde vers l'app locale.
        base = REGISTRY.get(app_id)
        if not base:
            return self._err(404, 'app inconnue (hors registre agents)', 'not_implemented')

        # --- SECRET admin via OpenBao (jamais de fallback : erreur explicite) ---
        ok, secret = openbao_secret(app_id)
        if not ok:
            return self._err(503, 'secret indisponible (OpenBao): %s' % secret, 'secret_unavailable')
        auth = build_auth_header(secret)

        # --- FORWARD vers l'agent : chemin object-url COMPLET (l'agent route) ---
        query = ('?' + self.path.split('?', 1)[1]) if '?' in self.path else ''
        body = None
        try:
            clen = int(self.headers.get('Content-Length') or 0)
        except (TypeError, ValueError):
            return self._err(400, 'Content-Length invalide', 'bad_request')
        if clen < 0 or clen > MAX_BODY_SIZE:
            return self._err(413, 'corps trop volumineux (max %d octets)' % MAX_BODY_SIZE, 'payload_too_large')
        if clen:
            body = self.rfile.read(clen)
        fwd = urllib.request.Request(base + self._path() + query, data=body, method=method)
        if auth:
            fwd.add_header(auth[0], auth[1])
        ct = self.headers.get('Content-Type')
        if ct:
            fwd.add_header('Content-Type', ct)
        grp = self.headers.get('X-Forwarded-Groups')  # gate admin propagé à l'agent (S14b)
        if grp:
            fwd.add_header('X-Forwarded-Groups', grp)
        # Identité RÉELLE propagée (transport = clé admin OpenBao, identité = user) :
        # /api/me/* cible ainsi le vrai utilisateur. HAProxy/oauth2 pose
        # X-Forwarded-User de façon authentique (valeurs client strippées) -> pas de
        # forge possible. Identite propagee = LOGIN (_fuser), coherent avec le drive.
        usr = self._fuser()
        if usr:
            fwd.add_header('X-Forwarded-User', usr)
        try:
            r = urllib.request.urlopen(fwd, timeout=15)
            rb = r.read()
            self.send_response(getattr(r, 'status', 200))
            self.send_header('Content-Type', r.headers.get('Content-Type', 'application/json'))
            self.send_header('Content-Length', str(len(rb)))
            self.end_headers()
            self.wfile.write(rb)
        except urllib.error.HTTPError as e:       # passthrough du statut/corps de l'app
            eb = e.read()
            self.send_response(e.code)
            self.send_header('Content-Type', e.headers.get('Content-Type', 'application/json'))
            self.send_header('Content-Length', str(len(eb)))
            self.end_headers()
            self.wfile.write(eb)
        except Exception as e:
            return self._err(502, 'backend injoignable: %s' % e, 'upstream_unreachable')

    def do_POST(self):
        p = self._path()
        if self._is_app_proxy(p):
            return self._proxy_app('POST')
        if not self._allow() or not self._admin():
            return
        # Purge des .log orphelins du store cœur (conteneurs disparus).
        if p == '/api/logs/purge':
            from urllib.parse import urlparse, parse_qs
            apply = (parse_qs(urlparse(self.path).query).get('apply') or ['false'])[0].lower() in ('1', 'true', 'yes')
            return self._purge_logs(apply)
        if self._proxy_vm_agent('POST'):
            return
        return self._err(404, 'route inconnue', 'not_implemented')

    def _proxy_vm_agent(self, method):
        """Proxy per-VM /api/vms/{host}/agent/<sub...> pour méthodes mutantes
        (POST/PUT/DELETE). Renvoie True si la route a été traitée, sinon False."""
        p = self._path()
        parts = p.split('/')
        if not (len(parts) >= 6 and parts[2] == 'vms' and parts[4] == 'agent'):
            return False
        host = parts[3]
        base = REGISTRY.get(host) or next(
            (u for u in REGISTRY.values() if agent_ip(u) == host), None)
        if not base:
            self._err(404, 'agent inconnu (hors inventaire)', 'not_implemented'); return True
        try:
            clen = int(self.headers.get('Content-Length') or 0)
        except (TypeError, ValueError):
            self._err(400, 'Content-Length invalide', 'bad_request')
            return True
        if clen < 0 or clen > MAX_BODY_SIZE:
            self._err(413, 'corps trop volumineux (max %d octets)' % MAX_BODY_SIZE, 'payload_too_large')
            return True
        body = self.rfile.read(clen) or None
        sub = '/'.join(parts[5:])
        try:
            req = urllib.request.Request(
                base + '/api/vms/' + host + '/agent/' + sub, data=body, method=method,
                headers={'X-Forwarded-Groups': self._groups(), 'Content-Type': 'application/json'})
            r = urllib.request.urlopen(req, timeout=10)
            self._send(getattr(r, 'status', 200), json.loads(r.read()))
        except Exception as e:
            code = getattr(e, 'code', None)  # HTTPError -> passthrough du statut réel de l'agent
            if code:
                try:
                    payload = json.loads(e.read())
                except Exception:
                    payload = {'error': str(e), 'code': 'agent_error'}
                self._send(code, payload)
            else:
                self._err(502, 'agent injoignable: %s' % e, 'agent_unreachable')
        return True

    def do_PUT(self):
        if self._is_app_proxy(self._path()):
            return self._proxy_app('PUT')
        if not self._allow() or not self._admin():
            return
        if self._proxy_vm_agent('PUT'):
            return
        return self._err(404, 'route inconnue', 'not_implemented')

    def do_DELETE(self):
        if self._is_app_proxy(self._path()):
            return self._proxy_app('DELETE')
        if not self._allow() or not self._admin():
            return
        if self._proxy_vm_agent('DELETE'):
            return
        return self._err(404, 'route inconnue', 'not_implemented')

    def log_message(self, *a):
        pass


if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', PORT), Handler).serve_forever()
