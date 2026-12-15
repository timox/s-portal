#!/usr/bin/env python3
"""pomeguac agent — service uniforme par VM (cf AGENT-SPEC.md).

Modèle URL-par-objet (un seul modèle, zéro traduction) : l'agent parle
l'object-URL de bout en bout. Namespaces NATIFs (PAS des relais) :
  - /api/applications/haproxy/api/*   : capability HAProxy Runtime API (S15-S19)
  - /api/vms/<host>/agent/*           : observé de la VM (S5 capabilities,
                                        S6-S9 properties, S10-S12 check/connectivity,
                                        capability bastion). L'agent est local à UNE
                                        VM : il matche le SUFFIXE et IGNORE la valeur
                                        <host> (c'est lui la cible).

Modèle (AGENT-SPEC) : enveloppe S3 sur tout 2xx ; PAS de token (D2, auth =
allowlist IP) ; gate utilisateur (oauth2 + groupe admin) posé EN AMONT par
HAProxy, propagé en X-Forwarded-* ; défense en profondeur (groupe admin) sur les
routes non publiques ; erreurs {error,code} (S4) ; aucun secret (S9, Config.Env
jamais exposé) ; pas de cache.

NOTE déploiement : pour que /host/properties reflète l'HÔTE (disques, uptime),
l'agent doit tourner en service hôte (comme pomeguac_guac_agent). En conteneur
(instance test) les champs hôte sont la vue du conteneur — le MODÈLE est validé,
le portage host-service est l'étape prod (P2b).

Config (env) :
  HAPROXY_SOCKET   def /var/run/haproxy/admin.sock      (capability haproxy)
  DOCKER_SOCKET    def /var/run/docker.sock             (properties: conteneurs)
  AGENT_PORT       def 9099
  AGENT_VERSION    def 1.0
  AGENT_ALLOWLIST  CSV d'IPs (vide = autorise tout, cf test) — SEULE autorisation
                   de l'agent : il n'accepte que le coeur, qui a deja authentifie
                   et autorise l'appelant final.
"""
import json
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timezone
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import dns_check

# Tailscale client management
try:
    from tailscale_helper import (
        tailscale_ok, tailscale_status, tailscale_enroll, tailscale_unenroll,
        tailscale_advertise_routes, tailscale_exit_node,
        tailscale_service_status, tailscale_service_start,
        tailscale_service_stop, tailscale_service_restart
    )
except ImportError:
    # Fallback si le module n'est pas disponible
    def tailscale_ok():
        return False

HAPROXY_SOCKET = os.environ.get('HAPROXY_SOCKET', '/var/run/haproxy/admin.sock')
DOCKER_SOCKET = os.environ.get('DOCKER_SOCKET', '/var/run/docker.sock')
PORT = int(os.environ.get('AGENT_PORT', '9099'))
VERSION = os.environ.get('AGENT_VERSION', '1.0')
ALLOWLIST = [ip.strip() for ip in os.environ.get('AGENT_ALLOWLIST', '').split(',') if ip.strip()]
# Plafond commun sur les corps de requete (A4-01) : Content-Length n'etait pas
# borne avant lecture, un appelant du reseau plat pouvait faire tenter une
# allocation arbitraire (aucune limite memoire cote conteneur non plus).
# Large par defaut (10 Mo) : les corps legitimes de cet agent font quelques Ko.
MAX_BODY_SIZE = int(os.environ.get('AGENT_MAX_BODY_SIZE', str(10 * 1024 * 1024)))
# App-proxy : registre id=url_local des API d'apps LOCALES exposées via
# /api/applications/<id>/api/* (capability DÉTERMINÉE PAR LE DÉPLOIEMENT — l'app
# tourne sur cette VM, le rôle passe APP_PROXY). Ex: monapp=http://127.0.0.1:8089.
# L'agent forwarde corps + headers utiles (X-API-Key posée par le cœur) ; il ne
# détient AUCUN secret (S9). Le cœur (api-v2) n'accède JAMAIS l'app en direct :
# tout passe par l'agent (règle « accès api via agent, seul Ansible s'en passe »).
#
# LA VALEUR PORTE TOUT PREFIXE QUE L'APP EXIGE — l'agent ne rajoute plus
# `/api/` tout seul (CORRIGE le 19/09/2026 : premiere verification bout en
# bout de ce mecanisme, sur privacyIDEA, qui n'a PAS de prefixe /api dans ses
# propres routes (/system/..., /auth, /validate/...) — le prefixe fige cassait
# TOUT appel, silencieusement (404 generique de l'app en aval, jamais une
# erreur de l'agent). Etherpad, qui EXPOSE son API sous /api/1/..., declare
# desormais son target avec le suffixe : "etherpad=http://127.0.0.1:9001/api".
APP_PROXY = {}
for _it in os.environ.get('APP_PROXY', '').split(','):
    if '=' in _it:
        _k, _v = _it.split('=', 1)
        APP_PROXY[_k.strip()] = _v.strip().rstrip('/')
def real_hostname():
    """Hostname de l'HÔTE. Ne repose sur AUCUN effet de bord réseau Docker :
    ni la résolution DNS interne (bridge, pertinente pour la découverte
    inter-conteneurs, pas pour l'identité), ni le partage du namespace UTS via
    `network_mode: host` (qui ne "marche par accident" que sur les satellites
    et pas du tout sur le cœur en bridge). AGENT_HOSTNAME est fourni
    explicitement par Ansible (commande `hostname` sur l'hôte, PARTOUT, cf.
    pomeguac_agent/tasks/main.yml) et prime toujours quand présent.

    Fallback (satellites uniquement, avant le passage à AGENT_HOSTNAME
    universel) : la commande `hostname` DANS le conteneur -- vérifié par
    build local le 19/09/2026 (`docker run --network host ... hostname`
    renvoie le nom de la machine réelle). Sur le cœur (pas de network_mode:
    host, délibéré -- HAProxy/api-v2 le résolvent par DNS Docker
    `agent:9099`, un problème Docker distinct de l'identité), ce fallback
    renverrait l'ID du conteneur -- jamais utilisé en pratique une fois
    AGENT_HOSTNAME en place partout."""
    override = os.environ.get('AGENT_HOSTNAME', '').strip()
    if override:
        return override
    try:
        return subprocess.run(['hostname'], capture_output=True, text=True, timeout=5).stdout.strip() or None
    except Exception:
        return None


# source.host de chaque enveloppe (S3) : calcule UNE fois au demarrage via
# real_hostname() ci-dessus -- jamais socket.gethostname() directement, qui
# renvoie l'identite Docker (UTS du conteneur), pas celle de la VM.
HOSTNAME = real_hostname()
SECRET_RE = re.compile(r'(SECRET|PASSWORD|TOKEN)', re.I)
SECRET_KEY_RE = re.compile(r'_(KEY|KEYS|PASS)$', re.I)

# Capability bastion (cycle de vie des conteneurs kiosk éphémères). Active
# uniquement si BASTION_SCRIPT (bastion-agent.sh) est présent et exécutable sur
# l'hôte (donc sur .86). Remplace le service bespoke bastion-broker : même script
# backend, mais protocole agent (allowlist, enveloppe S3) au lieu d'un token.
# Jeu de capabilities de l'agent : identique sur toutes les VMs (meme image).
# Qu'une capability soit DECLENCHABLE sur une VM donnee est une autre question,
# repondue par `checks` (cf. handler capabilities).
CAPABILITIES = ['connectivity', 'properties', 'haproxy-runtime', 'bastion', 'tailscale', 'acme', 'dns']

BASTION_SCRIPT = os.environ.get('BASTION_SCRIPT', '')
BASTION_TARGETS = os.environ.get('BASTION_TARGETS', '')

# Capability acme (emission Let's Encrypt par sous-domaine, DNS-01 par l'API du fournisseur).
# Meme mecanique que bastion : active uniquement si ACME_SCRIPT pointe un
# script executable sur l'hote (donc sur portal-sat0.example.lan, seule VM ou le script
# est rendu). Le conteneur agent a deja le socket Docker (capability bastion) :
# reutilise pour lancer `lego` en conteneur ephemere.
ACME_SCRIPT = os.environ.get('ACME_SCRIPT', '')
ACME_EMAIL = os.environ.get('ACME_EMAIL', '')

# Capability dns (constats DNS en lecture seule, cf. dns_check.py) : declaree si
# le fichier AppRole de lecture de la cle d'API DNS est present (portal-sat0
# uniquement, ou la cle est lisible dans OpenBao). Vide => capability absente.
DNS_APPROLE_FILE = os.environ.get('DNS_APPROLE_FILE', '')
DNS_CFG = {
    'zone': os.environ.get('DNS_ZONE', ''),
    'doh_url': os.environ.get('DNS_DOH_URL', ''),
    'public_ip': os.environ.get('DNS_EXPECTED_PUBLIC', ''),
    'internal_ip': os.environ.get('DNS_EXPECTED_INTERNAL', ''),
    'internal_resolver': os.environ.get('DNS_INTERNAL_RESOLVER', ''),
    'vip': os.environ.get('DNS_EXPECTED_INTERNAL', ''),
}
DNS_OPENBAO_CONTAINER = os.environ.get('DNS_OPENBAO_CONTAINER', 'openbao')
DNS_OPENBAO_ADDR = os.environ.get('DNS_OPENBAO_ADDR', 'https://127.0.0.1:8200')
DNS_SECRET_PATH = os.environ.get('DNS_SECRET_PATH', 'secret/apps/altinea-dns')

FQDN_RE = re.compile(r'^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(\.[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$')
BASTION_USER_RE = re.compile(r'^[A-Za-z0-9._@-]{1,64}$')
# Le suffixe est desormais le SLUG DE L'UTILISATEUR (nom idempotent par
# personne), plus un numero de port. On garde les chiffres seuls pour les
# conteneurs crees avant ce changement.
BASTION_CNAME_RE = re.compile(r'^bastion-eph-[a-z0-9_.-]{2,48}$')
# Domaine d'allow-list (facultatif joker de sous-domaine) : hote nu, sans schema
# ni chemin ni espace. Ex: example.lan, *.example.com, intranet.example.com.
BASTION_DOMAIN_RE = re.compile(r'^\*?[A-Za-z0-9._-]{1,253}$')
# Signets (targets) bastion = URL ad-hoc créées dynamiquement par l'admin (pas
# d'inventaire : non connues a priori). L'agent possède targets.json (R/W).
BASTION_TARGET_NAME_RE = re.compile(r'^[A-Za-z0-9 ._-]{1,40}$')
BASTION_MAX_TARGETS = 50


def bastion_ok():
    # MEME code sur tous les agents (meme image, meme script). La capability est la
    # meme partout ; un bastion ne fonctionne que la ou il y a un Guacamole sur le
    # noeud, fait naturel (pas de gate a coder).
    return bool(BASTION_SCRIPT) and os.access(BASTION_SCRIPT, os.X_OK)


def run_bastion(args):
    """Exécute bastion-agent.sh <args>. Retourne (rc, stdout, stderr)."""
    p = subprocess.run([BASTION_SCRIPT] + list(args), capture_output=True, text=True, timeout=90)
    return p.returncode, (p.stdout or '').strip(), (p.stderr or '').strip()


def acme_ok():
    return bool(ACME_SCRIPT) and os.access(ACME_SCRIPT, os.X_OK)


def run_acme(args):
    """Exécute issue-letsencrypt-subdomain.sh <args>. Émission ACME réelle
    (appel réseau à Let's Encrypt) : timeout large. EMAIL vient de ACME_EMAIL
    (l'agent le fixe, le script ne le demande jamais interactivement — l'écart
    volontaire avec renew-letsencrypt.sh, où c'est l'opérateur qui le tape).
    Retourne (rc, stdout, stderr)."""
    env = dict(os.environ, EMAIL=ACME_EMAIL)
    p = subprocess.run([ACME_SCRIPT] + list(args), capture_output=True, text=True, timeout=180, env=env)
    return p.returncode, (p.stdout or '').strip(), (p.stderr or '').strip()


def dns_ok():
    return bool(DNS_APPROLE_FILE) and os.path.exists(DNS_APPROLE_FILE) and all(DNS_CFG.values())


def bastion_targets():
    if not BASTION_TARGETS or not os.path.exists(BASTION_TARGETS):
        return {}
    try:
        with open(BASTION_TARGETS) as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def _write_targets(d):
    """Écrit targets.json de façon atomique (temp + rename)."""
    tmp = BASTION_TARGETS + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, BASTION_TARGETS)


def bastion_add_target(name, url):
    """Ajoute/maj un signet {name: url}. Retourne (targets, None) ou (None, msg)."""
    name = (name or '').strip()
    url = (url or '').strip()
    if not BASTION_TARGET_NAME_RE.match(name):
        return None, 'Nom de signet invalide (1-40 car. alphanum, espace . _ -)'
    if not re.match(r'^https?://', url) or len(url) > 2048 or any(c in url for c in '\n\r \t'):
        return None, 'URL http/https requise'
    d = bastion_targets()
    if name not in d and len(d) >= BASTION_MAX_TARGETS:
        return None, 'Trop de signets (max %d)' % BASTION_MAX_TARGETS
    d[name] = url
    _write_targets(d)
    return d, None


def bastion_del_target(name):
    """Supprime un signet. Retourne (targets, None) ou (None, msg)."""
    d = bastion_targets()
    if name in d:
        del d[name]
        _write_targets(d)
    return d, None


# --- Echantillonnage continu des ressources bastion (moyennes glissantes + courbes) ---
_BST_INTERVAL = 10                          # secondes entre deux echantillons
_BST_HIST_MAX = 60                          # 60 x 10s = 10 minutes d'historique
_BST_PER_MIN = max(1, 60 // _BST_INTERVAL)  # echantillons dans 1 minute
_bst_hist = {}                              # container -> deque[(cpu, memPct)]
_bst_mem = {}                               # container -> derniere chaine memUsage
_bst_lock = threading.Lock()


def _bastion_sampler():
    """Thread de fond (si capability bastion) : echantillonne CPU/mem de tous les
    bastions toutes les _BST_INTERVAL s, garde 10 min d'historique en memoire."""
    while True:
        try:
            if bastion_ok():
                _rc, out, _e = run_bastion(['stats'])
                seen = set()
                with _bst_lock:
                    for line in (out or '').splitlines():
                        parts = line.split('|')
                        if len(parts) < 4:
                            continue
                        name = parts[0].strip()
                        try:
                            cpu = float(parts[1]); memp = float(parts[3])
                        except ValueError:
                            continue
                        seen.add(name)
                        _bst_hist.setdefault(name, deque(maxlen=_BST_HIST_MAX)).append((cpu, memp))
                        _bst_mem[name] = parts[2].replace(' ', '')
                    for n in list(_bst_hist):           # purge des conteneurs disparus
                        if n not in seen:
                            _bst_hist.pop(n, None); _bst_mem.pop(n, None)
        except Exception:
            pass
        time.sleep(_BST_INTERVAL)


def _avg(a):
    return round(sum(a) / len(a), 1) if a else 0.0


def bastion_stats_for(name):
    """Stats agregees d'un bastion : courant, moyennes 1 min / 10 min, et series
    pour sparklines (cpuSamples / memSamples). None si pas encore d'historique."""
    with _bst_lock:
        dq = _bst_hist.get(name)
        if not dq:
            return None
        cpus = [c for c, _m in dq]
        mems = [m for _c, m in dq]
        return {
            'cpu': cpus[-1], 'memPct': mems[-1], 'mem': _bst_mem.get(name),
            'cpuAvg1m': _avg(cpus[-_BST_PER_MIN:]), 'cpuAvg10m': _avg(cpus),
            'memAvg1m': _avg(mems[-_BST_PER_MIN:]), 'memAvg10m': _avg(mems),
            'cpuSamples': cpus, 'memSamples': mems, 'sampleSec': _BST_INTERVAL,
        }


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def envelope(data):
    return {'schemaVersion': '1.0', 'generatedAt': now_iso(),
            'source': {'kind': 'agent', 'host': HOSTNAME, 'agentVersion': VERSION},
            'data': data}


# ---------------------------------------------------------------------------
# HAProxy Runtime API (socket unix)
# ---------------------------------------------------------------------------
def hap_runtime(cmd):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(5)
    s.connect(HAPROXY_SOCKET)
    s.sendall((cmd + '\n').encode())
    buf = b''
    while True:
        c = s.recv(65536)
        if not c:
            break
        buf += c
    s.close()
    return buf.decode(errors='replace')


def hap_socket_ok():
    try:
        hap_runtime('show info')
        return True
    except Exception:
        return False


def parse_info(raw):
    o = {}
    for ln in raw.splitlines():
        if ':' in ln:
            k, _, v = ln.partition(':')
            o[k.strip()] = v.strip()
    return {'version': o.get('Version'), 'uptime': o.get('Uptime'),
            'processNum': o.get('Process_num'), 'pid': o.get('Pid'),
            'nbthread': o.get('Nbthread')}


def parse_stat(raw):
    lines = [l for l in raw.splitlines() if l.strip()]
    if not lines:
        return {'frontends': [], 'backends': []}
    hdr = lines[0].lstrip('# ').rstrip(',').split(',')
    ix = {n: i for i, n in enumerate(hdr)}

    def g(c, n):
        i = ix.get(n)
        return c[i] if i is not None and i < len(c) else None
    fr, be, cur = [], [], {}
    for ln in lines[1:]:
        c = ln.split(',')
        px, sv = g(c, 'pxname'), g(c, 'svname')
        if sv == 'FRONTEND':
            fr.append({'name': px, 'status': g(c, 'status')})
        elif sv == 'BACKEND':
            cur = cur if cur.get('name') == px else {'name': px, 'servers': []}
            cur['status'] = g(c, 'status')
            be.append(cur)
            cur = {}
        else:
            if cur.get('name') != px:
                cur = {'name': px, 'status': None, 'servers': []}
            cur['servers'].append({'server': sv, 'status': g(c, 'status'),
                                   'weight': g(c, 'weight'), 'scur': g(c, 'scur'),
                                   'check_status': g(c, 'check_status'), 'lastchg': g(c, 'lastchg')})
    return {'frontends': fr, 'backends': be}


# ---------------------------------------------------------------------------
# Observé VM : Docker API (socket unix) + commandes système
# ---------------------------------------------------------------------------
class _UnixHTTP(HTTPConnection):
    def __init__(self, path):
        super().__init__('localhost')
        self._p = path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(5)
        s.connect(self._p)
        self.sock = s


def docker_api(path):
    c = _UnixHTTP(DOCKER_SOCKET)
    c.request('GET', path)
    r = c.getresponse()
    body = r.read()
    c.close()
    return json.loads(body)


# --- Capability guacd : empreintes RDP (TOFU) -------------------------------
# guacd stocke les empreintes cert RDP acceptees (trust-on-first-use) dans
# known_hosts2. Donnee NON PERSISTANTE (regeneree au demarrage / 1er connect).
# Un cert RDS qui change -> empreinte perimee -> mismatch -> connexion refusee.
GUACD_CONTAINER = os.environ.get('GUACD_CONTAINER', 'guacamole-daemon')
GUACD_TOFU_PATH = '/home/guacd/.config/freerdp/known_hosts2'
_TOFU_HOST_RE = re.compile(r'^[A-Za-z0-9._:-]{1,255}$')  # hostname ou IP


def _docker_exec(container, cmd):
    """Exec `cmd` (list) dans `container` via le socket, Tty=true (sortie brute,
    pas de multiplexage). Renvoie (rc, output_str)."""
    c = _UnixHTTP(DOCKER_SOCKET)
    body = json.dumps({'AttachStdout': True, 'AttachStderr': True, 'Tty': True, 'Cmd': cmd}).encode()
    c.request('POST', '/v1.41/containers/%s/exec' % container, body=body,
              headers={'Content-Type': 'application/json'})
    eid = json.loads(c.getresponse().read())['Id']
    c.close()
    c2 = _UnixHTTP(DOCKER_SOCKET)
    c2.request('POST', '/v1.41/exec/%s/start' % eid, body=json.dumps({'Detach': False, 'Tty': True}).encode(),
               headers={'Content-Type': 'application/json'})
    out = c2.getresponse().read().decode(errors='replace')
    c2.close()
    ins = _UnixHTTP(DOCKER_SOCKET)
    ins.request('GET', '/v1.41/exec/%s/json' % eid)
    rc = json.loads(ins.getresponse().read()).get('ExitCode')
    ins.close()
    return rc, out


def guacd_known_hosts():
    """Liste les empreintes TOFU de guacd : [{host, port, fingerprint}]."""
    rc, out = _docker_exec(GUACD_CONTAINER, ['cat', GUACD_TOFU_PATH])
    if rc not in (0, None):
        return []  # fichier absent = aucune empreinte (pas une erreur)
    entries = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            entries.append({'host': parts[0], 'port': parts[1], 'fingerprint': parts[2]})
    return entries


def guacd_known_hosts_delete(host):
    """Retire les empreintes du `host` (re-TOFU au prochain connect). Renvoie
    (removed_count, None) ou (None, msg)."""
    if not _TOFU_HOST_RE.match(host):
        return None, 'host invalide'
    before = len(guacd_known_hosts())
    # grep -vF supprime les lignes du host (ancre debut + espace pour eviter les
    # faux positifs sur un prefixe). tmp + mv = ecriture atomique.
    script = ("f=%s; grep -vF %s \"$f\" > \"$f.tmp\" 2>/dev/null; mv \"$f.tmp\" \"$f\"" %
              (GUACD_TOFU_PATH, "'" + host + " '"))
    _docker_exec(GUACD_CONTAINER, ['sh', '-c', script])
    after = len(guacd_known_hosts())
    return max(0, before - after), None


# --- Sonde runtime hôte : plafonds sous charge (zones aveugles Surveillance) ----
# guacd (network_mode:host) : process enfants (1 par connexion), descripteurs vs
# nofile, nf_conntrack, ports éphémères. JVM guacamole-web : threads + RSS (JMX
# requis pour heap/GC détaillés — best-effort ici). Lecture /proc /sys (l'agent
# tourne en host process sur la VM guacamole).
GUAC_WEB_CONTAINER = os.environ.get('GUAC_WEB_CONTAINER', 'guacamole-web')


def _read_first_int(path):
    try:
        with open(path) as f:
            return int(f.read().split()[0])
    except Exception:
        return None


def _pid_of_container(name):
    try:
        return docker_api('/v1.41/containers/%s/json' % name).get('State', {}).get('Pid') or None
    except Exception:
        return None


def _stat_ppid(pid):
    """ppid depuis /proc/<pid>/stat (robuste au comm avec espaces/parenthèses)."""
    try:
        with open('/proc/%d/stat' % pid) as f:
            line = f.read()
        rest = line[line.rfind(')') + 2:].split()  # [state, ppid, ...]
        return int(rest[1])
    except Exception:
        return None


def _count_children(pid):
    n = 0
    for e in os.listdir('/proc'):
        if e.isdigit() and _stat_ppid(int(e)) == pid:
            n += 1
    return n


def _fd_count(pid):
    try:
        return len(os.listdir('/proc/%d/fd' % pid))
    except Exception:
        return None


def _nofile_limit(pid):
    try:
        with open('/proc/%d/limits' % pid) as f:
            for ln in f:
                if ln.startswith('Max open files'):
                    return int(ln.split()[3])  # soft limit
    except Exception:
        pass
    return None


def _jvm_threads(pid):
    try:
        with open('/proc/%d/status' % pid) as f:
            for ln in f:
                if ln.startswith('Threads:'):
                    return int(ln.split()[1])
    except Exception:
        pass
    return None


def _rss_bytes(pid):
    v = _read_first_int('/proc/%d/statm' % pid)  # pages
    return v * os.sysconf('SC_PAGE_SIZE') if v else None


def _ephemeral_ports():
    """Plage éphémère + nb de ports locaux occupés dans cette plage (tcp+tcp6)."""
    try:
        lo, hi = (int(x) for x in open('/proc/sys/net/ipv4/ip_local_port_range').read().split())
    except Exception:
        return None
    used = set()
    for fn in ('/proc/net/tcp', '/proc/net/tcp6'):
        try:
            with open(fn) as f:
                next(f)
                for ln in f:
                    local = ln.split()[1]
                    port = int(local.rsplit(':', 1)[1], 16)
                    if lo <= port <= hi:
                        used.add(port)
        except Exception:
            pass
    return {'rangeLow': lo, 'rangeHigh': hi, 'inUse': len(used), 'total': hi - lo + 1}


PG_CONTAINER = os.environ.get('PG_CONTAINER', 'guacamole-postgres')
PG_USER = os.environ.get('PG_USER', 'guacamole_user')
PG_DB = os.environ.get('PG_DB', 'guacamole_db')


def _jvm_gc():
    """Heap + GC de guacamole-web via jstat (JDK présent dans l'image, pas de JMX
    réseau). Valeurs jstat en Ko ; temps GC en secondes."""
    rc, out = _docker_exec(GUAC_WEB_CONTAINER, ['jstat', '-gc', '1'])
    lines = [l for l in out.strip().splitlines() if l.strip()]
    if len(lines) < 2:
        return None
    m = dict(zip(lines[0].split(), lines[1].split()))

    def _f(k):
        try:
            return float(m[k])
        except Exception:
            return None
    used = [x for x in (_f('S0U'), _f('S1U'), _f('EU'), _f('OU')) if x is not None]
    cap = [x for x in (_f('S0C'), _f('S1C'), _f('EC'), _f('OC')) if x is not None]
    ygc, fgc = _f('YGC'), _f('FGC')
    return {
        'heapUsedBytes': int(sum(used) * 1024) if used else None,
        'heapCapacityBytes': int(sum(cap) * 1024) if cap else None,
        'youngGc': int(ygc) if ygc is not None else None, 'youngGcTimeS': _f('YGCT'),
        'fullGc': int(fgc) if fgc is not None else None, 'fullGcTimeS': _f('FGCT'),
        'gcTimeS': _f('GCT'),
    }


def _pg_stats():
    """PostgreSQL guacamole : connexions vs max, actives, en attente de lock.
    docker exec psql (trust local, pas de mot de passe)."""
    q = ("SELECT count(*), current_setting('max_connections')::int, "
         "count(*) FILTER (WHERE state='active'), "
         "count(*) FILTER (WHERE wait_event_type='Lock') FROM pg_stat_activity;")
    rc, out = _docker_exec(PG_CONTAINER, ['psql', '-U', PG_USER, '-d', PG_DB, '-tA', '-F', '|', '-c', q])
    for line in out.strip().splitlines():
        p = line.strip().split('|')
        if len(p) >= 4 and p[0].isdigit():
            return {'connections': int(p[0]), 'max': int(p[1]),
                    'active': int(p[2]), 'waitingLocks': int(p[3])}
    return None


CLAMAV_CONTAINER = os.environ.get('CLAMAV_CONTAINER', 'guacamole-clamav')


def clamav_info():
    """Version moteur + base de signatures ClamAV (sas antivirus du drive).
    clamdscan --version = engine/dbVersion/date ; sigtool --info = nb signatures
    (sommé sur main+daily+bytecode)."""
    rc, out = _docker_exec(CLAMAV_CONTAINER, ['sh', '-c',
        "clamdscan --version 2>/dev/null; echo '###'; "
        "for f in main daily bytecode; do "
        "sigtool --info /var/lib/clamav/$f.cld 2>/dev/null || "
        "sigtool --info /var/lib/clamav/$f.cvd 2>/dev/null; done | grep -i '^Signatures:'"])
    info = {'version': None, 'dbVersion': None, 'dbDate': None, 'signatures': None}
    parts = out.split('###')
    m = re.match(r'ClamAV\s+([^/]+)/(\d+)/(.+)', parts[0].strip())
    if m:
        info['version'] = m.group(1).strip()
        info['dbVersion'] = int(m.group(2))
        info['dbDate'] = m.group(3).strip()
    if len(parts) > 1:
        total = 0
        found = False
        for line in parts[1].splitlines():
            if line.lower().startswith('signatures:'):
                try:
                    total += int(line.split(':')[1].strip())
                    found = True
                except Exception:
                    pass
        if found:
            info['signatures'] = total
    return info


def guacd_runtime():
    """Plafonds sous charge : guacd + JVM (threads/RSS + heap/GC via jstat) +
    conntrack + ports éphémères + PostgreSQL. Best-effort (None si illisible)."""
    gp = _pid_of_container(GUACD_CONTAINER)
    jp = _pid_of_container(GUAC_WEB_CONTAINER)
    guacd = None
    if gp:
        guacd = {'pid': gp, 'children': _count_children(gp), 'fdOpen': _fd_count(gp), 'fdMax': _nofile_limit(gp)}
    jvm = None
    if jp:
        jvm = {'pid': jp, 'threads': _jvm_threads(jp), 'rssBytes': _rss_bytes(jp)}
        try:
            gc = _jvm_gc()
            if gc:
                jvm.update(gc)
        except Exception:
            pass
    postgres = None
    try:
        postgres = _pg_stats()
    except Exception:
        pass
    return {
        'guacd': guacd,
        'jvm': jvm,
        'conntrack': {'count': _read_first_int('/proc/sys/net/netfilter/nf_conntrack_count'),
                      'max': _read_first_int('/proc/sys/net/netfilter/nf_conntrack_max')},
        'ephemeralPorts': _ephemeral_ports(),
        'postgres': postgres,
    }


def list_containers():
    """S8 : conteneurs observés. JAMAIS Config.Env (S9).

    'project' vient du label natif com.docker.compose.project, pose par
    `docker compose` (donc par community.docker.docker_compose_v2 côté
    Ansible) sur CHAQUE conteneur qu'il crée -- pas une donnee inventee ici.
    Une Application est l'ensemble des conteneurs qui partagent ce label ;
    c'est deja, systematiquement, le meme identifiant que l'app_id utilise
    ailleurs (catalogue, access_matrix, haproxy_extra_backends) car
    `project_name:` des taches de deploiement des roles est ecrit pour
    correspondre (verifie sur privacyidea/freeradius/linshare/pingvin-share/
    etherpad le 19/09/2026). null pour un conteneur hors compose (aucun n'est
    invente)."""
    out = []
    for c in docker_api('/v1.41/containers/json?all=1'):
        d = docker_api('/v1.41/containers/%s/json' % c['Id'])
        state = d.get('State', {})
        health = (state.get('Health') or {}).get('Status')  # null si pas de hc
        mounts = [{'source': m.get('Source'), 'dest': m.get('Destination')} for m in d.get('Mounts', [])]
        labels = d.get('Config', {}).get('Labels') or {}
        out.append({
            'name': d.get('Name', '').lstrip('/'),
            'image': d.get('Config', {}).get('Image'),
            'digest': d.get('Image'),
            'status': state.get('Status'),
            'health': health,
            'ports': list((d.get('NetworkSettings', {}).get('Ports') or {}).keys()),
            'mounts': mounts,
            'restarts': d.get('RestartCount'),
            'createdAt': d.get('Created'),
            'project': labels.get('com.docker.compose.project'),
            'service': labels.get('com.docker.compose.service'),
        })
    return out


def _du_bytes(path):
    """Taille d'un répertoire (octets) via `du -sb`, bornée en temps."""
    try:
        r = subprocess.run(['du', '-sb', path], capture_output=True, text=True, timeout=6)
        if r.returncode == 0 and r.stdout:
            return int(r.stdout.split()[0])
    except Exception:
        pass
    return None


# Stats par conteneur : coûteux (du des volumes) -> cache court (30 s).
_CSTATS_TTL = 30
_cstats_cache = {'ts': 0.0, 'data': None}


def _container_cpu_mem(cid):
    """CPU% + mémoire utilisée d'un conteneur (un seul read stats?stream=false)."""
    try:
        s = docker_api('/v1.41/containers/%s/stats?stream=false' % cid)
    except Exception:
        return None, None, None
    cpu, pre = s.get('cpu_stats', {}), s.get('precpu_stats', {})
    cd = cpu.get('cpu_usage', {}).get('total_usage', 0) - pre.get('cpu_usage', {}).get('total_usage', 0)
    sd = cpu.get('system_cpu_usage', 0) - pre.get('system_cpu_usage', 0)
    ncpu = cpu.get('online_cpus') or len(cpu.get('cpu_usage', {}).get('percpu_usage') or []) or 1
    cpu_pct = round(cd / sd * ncpu * 100.0, 1) if (sd > 0 and cd > 0) else None
    mem = s.get('memory_stats', {})
    usage = mem.get('usage')
    cache = (mem.get('stats') or {}).get('inactive_file')
    if cache is None:
        cache = (mem.get('stats') or {}).get('cache') or 0
    mem_bytes = mem_pct = None
    if usage is not None:
        mem_bytes = usage - cache
        if mem.get('limit'):
            mem_pct = round(mem_bytes * 100.0 / mem['limit'], 1)
    return cpu_pct, mem_bytes, mem_pct


def container_stats():
    """Stats live par conteneur : CPU%, mémoire utilisée, et TAILLE TOTALE des
    volumes persistants liés (somme du `du` des mounts dont la source est sous
    /data — convention projet : volumes persistants dans /data/<service>).
    Optimisé : `du` mémoïsé par chemin distinct + parallélisé (les gros volumes
    partagés comme /data/syslog ne sont mesurés qu'une fois)."""
    from concurrent.futures import ThreadPoolExecutor
    try:
        clist = docker_api('/v1.41/containers/json?all=1')
    except Exception:
        return []
    # 1) métadonnées + chemins /data distincts.
    meta = []          # [(cid, name, state, [src,...])]
    paths = set()
    for c in clist:
        cid = c['Id']
        name = (c.get('Names') or ['/?'])[0].lstrip('/')
        srcs = []
        try:
            d = docker_api('/v1.41/containers/%s/json' % cid)
            for mnt in d.get('Mounts', []):
                src = mnt.get('Source') or ''
                if src.startswith('/data') and os.path.isdir(src):
                    srcs.append(src)
                    paths.add(src)
        except Exception:
            pass
        meta.append((cid, name, c.get('State'), srcs))
    # 2) du de chaque chemin distinct, en parallèle (borné).
    sizes = {}
    if paths:
        plist = list(paths)
        with ThreadPoolExecutor(max_workers=8) as ex:
            for pth, sz in zip(plist, ex.map(_du_bytes, plist)):
                sizes[pth] = sz
    # 3) CPU/mém par conteneur running, en parallèle.
    running = [m[0] for m in meta if m[2] == 'running']
    cm = {}
    if running:
        with ThreadPoolExecutor(max_workers=8) as ex:
            for cid, res in zip(running, ex.map(_container_cpu_mem, running)):
                cm[cid] = res
    out = []
    for cid, name, state, srcs in meta:
        cpu_pct, mem_bytes, mem_pct = cm.get(cid, (None, None, None))
        vol = None
        vals = [sizes.get(s) for s in srcs if sizes.get(s) is not None]
        if vals:
            vol = sum(vals)
        out.append({'name': name, 'status': state, 'cpuPct': cpu_pct,
                    'memBytes': mem_bytes, 'memPct': mem_pct, 'volumeBytes': vol})
    return out


def container_stats_cached():
    now = time.time()
    if _cstats_cache['data'] is not None and now - _cstats_cache['ts'] < _CSTATS_TTL:
        return _cstats_cache['data']
    d = container_stats()
    _cstats_cache['ts'], _cstats_cache['data'] = now, d
    return d


def read_uptime():
    """Uptime HÔTE via /proc/uptime (non namespacé, pas besoin du binaire uptime)."""
    try:
        secs = int(float(open('/proc/uptime').read().split()[0]))
        d, rem = divmod(secs, 86400)
        h, rem = divmod(rem, 3600)
        m, _ = divmod(rem, 60)
        return 'up %dd %dh %dm' % (d, h, m)
    except Exception:
        return None


def host_props():
    """S6/S7 : propriétés de l'HÔTE. Vérité hôte = daemon Docker (/info + /version),
    qui tourne sur la VM (hostname, OS, kernel, CPU, mémoire, version Docker réels),
    + uptime hôte (/proc/uptime n'est pas namespacé) + disques (df des mounts hôte
    présentés à l'agent). Aucun secret (S9)."""
    def sh(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:
            return None
    try:
        info = docker_api('/v1.41/info')
    except Exception:
        info = {}
    try:
        ver = docker_api('/v1.41/version')
    except Exception:
        ver = {}
    disks = []
    # Pseudo-montages injectes par Docker dans le conteneur (df les voit mais ils
    # ne representent pas un volume hote utile) -> exclus.
    _df_skip = ('/etc/hosts', '/etc/resolv.conf', '/etc/hostname')
    df = sh(['df', '-PB1', '-x', 'tmpfs', '-x', 'overlay', '-x', 'devtmpfs'])
    if df:
        for ln in df.splitlines()[1:]:
            p = ln.split()
            if len(p) >= 6 and p[5] not in _df_skip:
                disks.append({'mount': p[5], 'size': p[1], 'used': p[2], 'avail': p[3], 'usePct': p[4]})
    # Perf HÔTE live : /proc/loadavg et /proc/meminfo ne sont PAS namespacés (le
    # conteneur agent voit la charge et la mémoire de la VM hôte). Charge CPU =
    # loadavg ; RAM utilisée = MemTotal - MemAvailable.
    loadavg = None
    try:
        p = open('/proc/loadavg').read().split()
        loadavg = {'1m': float(p[0]), '5m': float(p[1]), '15m': float(p[2])}
    except Exception:
        pass
    mem_avail = None
    try:
        for ln in open('/proc/meminfo'):
            if ln.startswith('MemAvailable:'):
                mem_avail = int(ln.split()[1]) * 1024  # kB -> octets
                break
    except Exception:
        pass
    return {
        'hostname': info.get('Name') or HOSTNAME,
        'os': info.get('OperatingSystem'),
        'kernel': info.get('KernelVersion'),
        'arch': info.get('Architecture'),
        'ncpu': info.get('NCPU'),
        'memTotalBytes': info.get('MemTotal'),
        'memAvailableBytes': mem_avail,
        'loadavg': loadavg,
        'dockerVersion': ver.get('Version'),
        'dockerRootDir': info.get('DockerRootDir'),
        'containers': info.get('Containers'),
        'containersRunning': info.get('ContainersRunning'),
        'uptime': read_uptime(),
        'disks': disks,
    }


def assert_no_secret(obj):
    """S9 : aucune clé/valeur sensible dans la réponse properties."""
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if SECRET_RE.search(str(k)) or SECRET_KEY_RE.search(str(k)) or str(k) == 'Env':
                    return False
                if not walk(v):
                    return False
        elif isinstance(o, list):
            return all(walk(x) for x in o)
        return True
    return walk(obj)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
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

    def _read_json_body(self, max_size=MAX_BODY_SIZE):
        """Lit un corps JSON borne par Content-Length (A4-01).
        Envoie la reponse d'erreur et retourne None en cas d'echec — appel :
        `body = self._read_json_body(); if body is None: return`."""
        raw_len = self.headers.get('Content-Length')
        try:
            length = int(raw_len) if raw_len is not None else 0
        except (TypeError, ValueError):
            self._err(400, 'Content-Length invalide', 'bad_request')
            return None
        if length < 0:
            self._err(400, 'Content-Length invalide', 'bad_request')
            return None
        if length > max_size:
            self._err(413, 'corps trop volumineux (max %d octets)' % max_size, 'payload_too_large')
            return None
        try:
            return json.loads(self.rfile.read(length) or b'{}')
        except Exception:
            self._err(400, 'JSON invalide', 'bad_request')
            return None

    def _allow(self):
        ip = self.client_address[0] if self.client_address else ''
        if ALLOWLIST and ip not in ALLOWLIST:
            self._err(403, 'IP source non autorisée', 'forbidden')
            return False
        return True

    # Plus de gate `_admin` : l'agent n'a pas a re-decider une politique d'acces.
    # Il ne voit que des groupes RECOPIES par le coeur, donc il ne decide rien —
    # il redemandait juste au coeur de se confirmer lui-meme. Pire, il bloquait
    # les flux legitimes ou l'appelant final n'est PAS admin (bastion en
    # self-service : l'utilisateur cree SON navigateur).
    #
    # Ce qui autorise, c'est le CONTEXTE : `_allow()` n'accepte que les IP de
    # AGENT_ALLOWLIST, c'est-a-dire le coeur seul. Une requete qui arrive ici a
    # donc deja ete authentifiee ET autorisee par credentials-api, qui est le
    # seul a connaitre l'utilisateur, ses groupes et la regle applicable.

    def _path(self):
        return self.path.split('?')[0].rstrip('/')

    def _host_suffix(self, p):
        """Si p == /api/vms/<host>/agent[/<suffixe>], renvoie <suffixe> ('' pour
        l'agent nu), sinon None. L'agent est local à UNE VM : il matche le suffixe
        et IGNORE la valeur <host> (c'est lui la cible, un seul modèle)."""
        parts = p.split('/')  # ['', 'api', 'vms', '<host>', 'agent', ...]
        if len(parts) >= 5 and parts[1] == 'api' and parts[2] == 'vms' and parts[4] == 'agent':
            return '/'.join(parts[5:])
        return None

    def _app_proxy(self, method):
        """Capability app-proxy : /api/applications/<id>/api/<sub> -> l'API LOCALE
        de l'app (APP_PROXY[<id>] + '/' + <sub> — le prefixe, s'il en faut un,
        est DEJA dans APP_PROXY[<id>], pas rajoute ici, cf commentaire de
        APP_PROXY plus haut). Renvoie True si la route a été prise en charge
        (réponse écrite), False sinon (l'appelant continue son routage).
        Admin déjà vérifié par l'appelant. L'agent forwarde le corps + les headers
        utiles (X-API-Key posée par le cœur) — aucun secret côté agent (S9)."""
        p = self._path()
        parts = p.split('/')  # ['','api','applications','<id>','api', ...]
        if not (len(parts) >= 5 and parts[1] == 'api'
                and parts[2] == 'applications' and parts[4] == 'api'):
            return False
        target = APP_PROXY.get(parts[3])
        if not target:
            return False  # pas une app locale exposée (ex: haproxy = géré ailleurs)
        sub = '/'.join(parts[5:])
        query = ('?' + self.path.split('?', 1)[1]) if '?' in self.path else ''
        url = target + '/' + sub + query
        body = None
        try:
            clen = int(self.headers.get('Content-Length') or 0)
        except (TypeError, ValueError):
            self._err(400, 'Content-Length invalide', 'bad_request')
            return True
        if clen < 0 or clen > MAX_BODY_SIZE:
            self._err(413, 'corps trop volumineux (max %d octets)' % MAX_BODY_SIZE, 'payload_too_large')
            return True
        if clen:
            body = self.rfile.read(clen)
        req = urllib.request.Request(url, data=body, method=method)
        for h in ('X-API-Key', 'Content-Type', 'X-Forwarded-User', 'X-Forwarded-Groups'):
            v = self.headers.get(h)
            if v:
                req.add_header(h, v)
        try:
            r = urllib.request.urlopen(req, timeout=15)
            rb = r.read()
            code, ct = getattr(r, 'status', 200), r.headers.get('Content-Type', 'application/json')
        except urllib.error.HTTPError as e:  # passthrough statut/corps de l'app
            rb = e.read()
            code, ct = e.code, e.headers.get('Content-Type', 'application/json')
        except Exception as e:
            self._err(502, 'app locale injoignable (%s): %s' % (parts[3], e), 'upstream_unreachable')
            return True
        self.send_response(code)
        self.send_header('Content-Type', ct)
        self.send_header('Content-Length', str(len(rb)))
        self.end_headers()
        self.wfile.write(rb)
        return True

    def do_GET(self):
        p = self._path()
        hs = self._host_suffix(p)
        # Public (S1)
        if p == '/api/applications/haproxy/api/healthz' or hs == 'healthz':
            return self._send(200, {'status': 'ok'})
        if not self._allow():
            return
        # Capabilities (S5). Deux notions DISTINCTES :
        #
        #   `capabilities` = ce que TOUT agent sait faire. Meme image, meme code,
        #     donc MEME LISTE sur toutes les VMs. Ne depend pas de l'hote.
        #   `checks`       = ce qui est DECLENCHABLE ici et maintenant (S15). Depend
        #     de ce que le deploiement a pose sur cette VM : socket HAProxy present,
        #     script bastion executable, apps proxifiees. C'est un constat, pas une
        #     definition. api-v2 s'en sert pour la decouverte (fleet/capabilities).
        if hs == 'capabilities':
            checks = ['connectivity', 'properties']
            if hap_socket_ok():
                checks.append('haproxy-runtime')
            if bastion_ok():
                checks.append('bastion')
            if acme_ok():
                checks.append('acme')
            if dns_ok():
                checks.append('dns')
            if tailscale_ok():
                checks.append('tailscale')
            for _aid in APP_PROXY:  # app-proxy déterminé par le déploiement
                checks.append('app:' + _aid)
            capabilities = list(CAPABILITIES) + ['app:' + _aid for _aid in APP_PROXY]
            return self._send(200, envelope({'agentVersion': VERSION,
                                             'capabilities': capabilities,
                                             'checks': checks}))
        if p == '/api/applications/haproxy/api/capabilities':
            return self._send(200, envelope({'agentVersion': VERSION,
                                              'checks': ['haproxy-runtime'] if hap_socket_ok() else []}))
        # App-proxy (capability déterminée par le déploiement) — avant les routes host.
        if self._app_proxy('GET'):
            return
        # Properties (S6-S9)
        if hs == 'properties':
            try:
                data = {'host': host_props(), 'containers': list_containers()}
            except Exception as e:
                return self._err(502, 'docker api: %s' % e, 'upstream_unreachable')
            if not assert_no_secret(data):
                return self._err(500, 'invariant secret violé', 'forbidden')
            return self._send(200, envelope(data))
        # Stats live par conteneur (CPU/mém + taille volumes /data). A la demande.
        if hs == 'container-stats':
            try:
                return self._send(200, envelope({'containers': container_stats_cached()}))
            except Exception as e:
                return self._err(502, 'docker api: %s' % e, 'upstream_unreachable')
        # Dns : constats DNS en lecture seule (zone du fournisseur, serveurs de noms,
        # resolveur interne, VIP Kemp). Aucune ecriture DNS, aucun repli : une source
        # muette est dite dans `sources`.
        if hs == 'dns/check':
            if not dns_ok():
                return self._err(503, 'capability dns indisponible', 'not_implemented')
            try:
                creds = dns_check.provider_credentials(DNS_OPENBAO_CONTAINER, DNS_OPENBAO_ADDR,
                                                       DNS_APPROLE_FILE, DNS_SECRET_PATH)
            except (OSError, RuntimeError, KeyError, ValueError) as e:
                return self._err(502, 'cle DNS illisible dans OpenBao: %s' % e, 'upstream_unreachable')
            return self._send(200, envelope(dns_check.check(DNS_CFG, creds)))
        # Sonde ciblée hostname (drift de nommage) — commande `hostname`
        # SEULEMENT, pas l'API Docker (cf real_hostname()). Distincte de
        # 'properties' : un appel dédié, léger, pour vérifier UN fait précis
        # sans reparser tout le payload.
        if hs == 'checks/hostname':
            return self._send(200, envelope({'hostname': real_hostname()}))
        # Sonde ciblée étiquettes docker-compose (drift de conteneurs — voir
        # si des conteneurs ont bougé/disparu/changé de project). project/
        # service = com.docker.compose.project/service (cf list_containers()) ;
        # null pour un conteneur hors compose, rien d'inventé.
        if hs == 'checks/dockerlabel':
            try:
                containers = [{'name': c['name'], 'project': c['project'], 'service': c['service']}
                              for c in list_containers()]
                return self._send(200, envelope({'containers': containers}))
            except Exception as e:
                return self._err(502, 'docker api: %s' % e, 'upstream_unreachable')
        # Empreintes RDP (TOFU) de guacd — donnee non persistante.
        if hs == 'guacd/known-hosts':
            try:
                return self._send(200, envelope({'entries': guacd_known_hosts(), 'persistent': False}))
            except Exception as e:
                return self._err(502, 'guacd exec: %s' % e, 'upstream_unreachable')
        # Sonde runtime hote : plafonds sous charge (guacd + JVM + conntrack + ports).
        if hs == 'guacd/runtime':
            try:
                return self._send(200, envelope(guacd_runtime()))
            except Exception as e:
                return self._err(502, 'sonde runtime: %s' % e, 'upstream_unreachable')
        # Info moteur ClamAV (sas antivirus du drive) : version + signatures.
        if hs == 'clamav/info':
            try:
                return self._send(200, envelope(clamav_info()))
            except Exception as e:
                return self._err(502, 'clamav: %s' % e, 'upstream_unreachable')
        # HAProxy runtime (S16)
        if p == '/api/applications/haproxy/api/runtime':
            try:
                d = {'info': parse_info(hap_runtime('show info'))}
                d.update(parse_stat(hap_runtime('show stat')))
                return self._send(200, envelope(d))
            except Exception as e:
                return self._err(503, 'socket Runtime injoignable: %s' % e, 'haproxy_unreachable')
        # Bastion : sessions actives + suggestions de cibles (lecture)
        if hs == 'bastion/sessions':
            if not bastion_ok():
                return self._err(503, 'capability bastion indisponible', 'not_implemented')
            rc, out, err = run_bastion(['list-json'])
            if rc != 0:
                return self._err(502, err or out or 'list échec', 'upstream_unreachable')
            try:
                sessions = json.loads(out)
            except ValueError:
                sessions = []
            # Enrichissement par l'historique echantillonne (courant + moyennes +
            # series pour les courbes). list-json reste rapide (metadonnees seules).
            for s in sessions:
                st = bastion_stats_for(s.get('container'))
                if st:
                    s.update(st)
            _rc_max, out_max, _e_max = run_bastion(['max'])
            try:
                max_slots = int(out_max)
            except ValueError:
                max_slots = None
            return self._send(200, envelope({'sessions': sessions, 'max': max_slots}))
        if hs == 'bastion/targets':
            if not bastion_ok():
                return self._err(503, 'capability bastion indisponible', 'not_implemented')
            return self._send(200, envelope({'targets': bastion_targets()}))
        # Tailscale: status et service state
        if hs == 'tailscale/status':
            if not tailscale_ok():
                return self._err(503, 'tailscale indisponible', 'not_implemented')
            status, err = tailscale_status()
            if err:
                return self._err(502, err, 'upstream_unreachable')
            svc_status, _ = tailscale_service_status()
            return self._send(200, envelope({'vpn': status or {}, 'service': svc_status or {}}))
        return self._err(404, 'route inconnue', 'not_implemented')

    def do_PUT(self):
        if not self._allow():
            return
        if self._app_proxy('PUT'):
            return
        return self._err(404, 'route inconnue', 'not_implemented')

    def do_DELETE(self):
        p = self._path()
        hs = self._host_suffix(p)
        if not self._allow():
            return
        if self._app_proxy('DELETE'):
            return
        # Bastion : destruction d'une session (action mutante, SAm)
        m = re.match(r'^bastion/sessions/([A-Za-z0-9._-]+)$', hs) if hs else None
        if m:
            if not bastion_ok():
                return self._err(503, 'capability bastion indisponible', 'not_implemented')
            cname = m.group(1)
            if not BASTION_CNAME_RE.match(cname):
                return self._err(400, 'nom de session invalide', 'bad_request')
            rc, out, err = run_bastion(['destroy', cname])
            if rc != 0:
                return self._err(502, err or out or 'destroy échec', 'upstream_unreachable')
            return self._send(200, envelope({'result': out}))
        # Bastion : supprimer un signet (target) — dynamique
        mt = re.match(r'^bastion/targets/(.+)$', hs) if hs else None
        if mt:
            if not bastion_ok():
                return self._err(503, 'capability bastion indisponible', 'not_implemented')
            d, err = bastion_del_target(urllib.parse.unquote(mt.group(1)))
            if err:
                return self._err(400, err, 'bad_request')
            return self._send(200, envelope({'targets': d}))
        # Empreinte RDP (TOFU) : retrait par host (re-TOFU au prochain connect).
        mk = re.match(r'^guacd/known-hosts/(.+)$', hs) if hs else None
        if mk:
            host = urllib.parse.unquote(mk.group(1))
            try:
                removed, err = guacd_known_hosts_delete(host)
            except Exception as e:
                return self._err(502, 'guacd exec: %s' % e, 'upstream_unreachable')
            if err:
                return self._err(400, err, 'bad_request')
            return self._send(200, envelope({'host': host, 'removed': removed}))
        return self._err(404, 'route inconnue', 'not_implemented')

    def do_POST(self):
        p = self._path()
        hs = self._host_suffix(p)
        if not self._allow():
            return
        if self._app_proxy('POST'):
            return
        # Check connectivity (S10-S12) — éphémère, non persisté
        if hs == 'check/connectivity':
            body = self._read_json_body()
            if body is None:
                return
            host = (body.get('host') or '').strip()
            port = body.get('port')
            if not host or not isinstance(port, int) or not (1 <= port <= 65535):
                return self._err(400, 'host/port invalides', 'bad_request')
            scheme = body.get('scheme', 'http')
            path = body.get('path', '/')
            tmo = min(max(int(body.get('timeoutMs', 5000)), 1), 15000) / 1000.0
            url = '%s://%s:%d%s' % (scheme, host, port, path)
            t0 = time.time()
            res = {'check': 'connectivity', 'fromHost': HOSTNAME,
                   'target': {'host': host, 'port': port, 'scheme': scheme, 'path': path},
                   'reachable': False, 'httpCode': None, 'latencyMs': None,
                   'error': None, 'ranAt': now_iso()}
            try:
                r = urllib.request.urlopen(url, timeout=tmo)
                res.update(reachable=True, httpCode=r.status,
                           latencyMs=int((time.time() - t0) * 1000))
            except Exception as e:
                res.update(error=str(e), latencyMs=int((time.time() - t0) * 1000))
            return self._send(200, envelope(res))
        # HAProxy : action mutante serveur (S17, SAm)
        if p.startswith('/api/applications/haproxy/api/servers/'):
            parts = p.split('/')  # ['','api','applications','haproxy','api','servers','<be>','<sv>']
            if len(parts) != 8:
                return self._err(400, 'format /servers/<backend>/<server>', 'bad_request')
            target = '%s/%s' % (parts[6], parts[7])
            body = self._read_json_body()
            if body is None:
                return
            action = body.get('action')
            cmds = {'ready': 'set server %s state ready' % target,
                    'drain': 'set server %s state drain' % target,
                    'maint': 'set server %s state maint' % target,
                    'enable': 'enable server %s' % target,
                    'disable': 'disable server %s' % target}
            if action == 'weight':
                cmd = 'set server %s weight %s' % (target, body.get('weight'))
            elif action in cmds:
                cmd = cmds[action]
            else:
                return self._err(400, 'action inconnue', 'bad_request')
            try:
                r = hap_runtime(cmd).strip()
            except Exception as e:
                return self._err(503, 'socket Runtime injoignable: %s' % e, 'haproxy_unreachable')
            if r:
                return self._err(400, r, 'bad_request')
            return self._send(200, envelope({'applied': True, 'command': cmd, 'result': ''}))
        # Bastion : instancier une session kiosk (action mutante, SAm)
        if hs == 'bastion/sessions':
            if not bastion_ok():
                return self._err(503, 'capability bastion indisponible', 'not_implemented')
            body = self._read_json_body()
            if body is None:
                return
            user = str(body.get('user', '')).strip()
            url = str(body.get('url', '')).strip()
            nm = str(body.get('name', '')).strip()
            # variant = version de l'image (deux Applications bastion distinctes).
            variant = (str(body.get('variant', 'firefox')).strip().lower() or 'firefox')
            if not BASTION_USER_RE.match(user):
                return self._err(400, 'user invalide', 'bad_request')
            if not re.match(r'^https?://', url):
                return self._err(400, 'url http/https requise', 'bad_request')
            if variant not in ('firefox', 'chromium'):
                return self._err(400, 'variant invalide (firefox|chromium)', 'bad_request')
            # Allow-list posee A LA CREATION (facultative). Liste de domaines nus ;
            # vide -> l'image garde le defaut d'inventaire. Validee puis re-serialisee
            # en JSON compact, passee en arg 6 a bastion-agent.sh.
            raw = body.get('allowedDomains') or []
            if not isinstance(raw, list):
                return self._err(400, 'allowedDomains: liste attendue', 'bad_request')
            domains = []
            for d in raw:
                d = str(d).strip()
                if not d:
                    continue
                if not BASTION_DOMAIN_RE.match(d):
                    return self._err(400, 'domaine invalide: %s' % d[:60], 'bad_request')
                domains.append(d)
            allowed_json = json.dumps(domains, separators=(',', ':')) if domains else ''
            # Favoris (arg 7) : tableau JSON de children Bookmarks Chrome, construit
            # PAR LE PORTAIL (il connait le catalogue). L'agent ne le fabrique pas,
            # il le transmet tel quel — validation minimale : ce doit etre une liste.
            bmk = body.get('bookmarks')
            bookmarks_json = ''
            if isinstance(bmk, list):
                try:
                    bookmarks_json = json.dumps(bmk, separators=(',', ':'), ensure_ascii=False)
                except Exception:
                    bookmarks_json = ''
            rc, out, err = run_bastion(['spawn', user, url, nm, variant, allowed_json, bookmarks_json])
            if rc == 3:
                # Cap de sessions atteint : ce n'est pas une panne, le coeur doit
                # pouvoir le dire tel quel a l'utilisateur.
                return self._err(429, err or out or 'cap atteint', 'cap')
            if rc == 4:
                # Partage de l'utilisateur absent : l'agent ne peut pas le creer
                # (CIFS, root sans droits) et le coeur aurait du le provisionner
                # avant d'appeler. Etat precis, pas une panne du bastion.
                return self._err(409, err or out or 'partage absent', 'drive_missing')
            if rc == 5:
                # Une session vivante porte deja ce nom : le coeur doit la
                # reutiliser, pas en creer une seconde. Surtout pas un 500.
                return self._err(409, err or out or 'session deja ouverte', 'already_running')
            if rc != 0:
                return self._err(500, err or out or 'spawn échec', 'spawn_failed')
            return self._send(201, envelope({'result': out}))
        # Bastion : faire naviguer une session VIVANTE vers une nouvelle URL
        # (reuse sur cible differente) — process singleton Chromium, pas de
        # destruction/recreation. Chromium uniquement (verifie bastion-agent.sh).
        mnav = re.match(r'^bastion/sessions/([A-Za-z0-9._-]+)/navigate$', hs) if hs else None
        if mnav:
            if not bastion_ok():
                return self._err(503, 'capability bastion indisponible', 'not_implemented')
            cname = mnav.group(1)
            if not BASTION_CNAME_RE.match(cname):
                return self._err(400, 'nom de session invalide', 'bad_request')
            body = self._read_json_body()
            if body is None:
                return
            url = str(body.get('url', '')).strip()
            if not re.match(r'^https?://', url):
                return self._err(400, 'url http/https requise', 'bad_request')
            rc, out, err = run_bastion(['navigate', cname, url])
            if rc != 0:
                return self._err(500, err or out or 'navigate échec', 'navigate_failed')
            return self._send(200, envelope({'result': out}))
        # Bastion : ajouter/maj un signet (target) — dynamique, R/W targets.json
        if hs == 'bastion/targets':
            if not bastion_ok():
                return self._err(503, 'capability bastion indisponible', 'not_implemented')
            body = self._read_json_body()
            if body is None:
                return
            d, err = bastion_add_target(body.get('name'), body.get('url'))
            if err:
                return self._err(400, err, 'bad_request')
            return self._send(200, envelope({'targets': d}))
        # Acme : émission/renouvellement d'un cert Let's Encrypt par sous-domaine
        # (DNS-01, non-interactif). Action mutante lente (appel réseau
        # réel à Let's Encrypt) : le timeout de run_acme (180s) le reflète.
        if hs == 'acme/subdomains':
            if not acme_ok():
                return self._err(503, 'capability acme indisponible', 'not_implemented')
            body = self._read_json_body()
            if body is None:
                return
            fqdn = str(body.get('fqdn', '')).strip().lower()
            if not FQDN_RE.match(fqdn):
                return self._err(400, 'fqdn invalide', 'bad_request')
            rc, out, err = run_acme([fqdn])
            if rc != 0:
                return self._err(502, err or out or 'émission échouée', 'acme_failed')
            return self._send(201, envelope({'result': out, 'fqdn': fqdn}))
        # Dns : publication d'un nom dans la zone du fournisseur (A vers la cible
        # publique). Seule ecriture DNS ; n'ecrase jamais (cf dns_check.record_to_create).
        if hs == 'dns/records':
            if not dns_ok():
                return self._err(503, 'capability dns indisponible', 'not_implemented')
            body = self._read_json_body()
            if body is None:
                return
            try:
                creds = dns_check.provider_credentials(DNS_OPENBAO_CONTAINER, DNS_OPENBAO_ADDR,
                                                       DNS_APPROLE_FILE, DNS_SECRET_PATH)
            except (OSError, RuntimeError, KeyError, ValueError) as e:
                return self._err(502, 'cle DNS illisible dans OpenBao: %s' % e, 'upstream_unreachable')
            try:
                return self._send(201, envelope(dns_check.create_record(DNS_CFG, creds, str(body.get('fqdn', '')))))
            except dns_check.RecordError as e:
                return self._err(e.status, str(e), 'conflict' if e.status == 409 else 'bad_request' if e.status == 400 else 'upstream_unreachable')
        # Tailscale: enrollment/unenrollment et configuration
        if hs == 'tailscale/enroll':
            if not tailscale_ok():
                return self._err(503, 'tailscale indisponible', 'not_implemented')
            body = self._read_json_body()
            if body is None:
                return
            auth_key = body.get('auth_key', '').strip()
            control_url = body.get('control_url', '').strip()
            hostname = body.get('hostname', '').strip()
            if not auth_key:
                return self._err(400, 'auth_key requis', 'bad_request')
            result, err = tailscale_enroll(auth_key, control_url or None, hostname or None)
            if err:
                return self._err(502, err, 'upstream_unreachable')
            return self._send(200, envelope(result))
        if hs == 'tailscale/unenroll':
            if not tailscale_ok():
                return self._err(503, 'tailscale indisponible', 'not_implemented')
            result, err = tailscale_unenroll()
            if err:
                return self._err(502, err, 'upstream_unreachable')
            return self._send(200, envelope(result))
        if hs == 'tailscale/service/start':
            if not tailscale_ok():
                return self._err(503, 'tailscale indisponible', 'not_implemented')
            result, err = tailscale_service_start()
            if err:
                return self._err(502, err, 'upstream_unreachable')
            return self._send(200, envelope(result))
        if hs == 'tailscale/service/stop':
            if not tailscale_ok():
                return self._err(503, 'tailscale indisponible', 'not_implemented')
            result, err = tailscale_service_stop()
            if err:
                return self._err(502, err, 'upstream_unreachable')
            return self._send(200, envelope(result))
        if hs == 'tailscale/service/restart':
            if not tailscale_ok():
                return self._err(503, 'tailscale indisponible', 'not_implemented')
            result, err = tailscale_service_restart()
            if err:
                return self._err(502, err, 'upstream_unreachable')
            return self._send(200, envelope(result))
        if hs == 'tailscale/routes':
            if not tailscale_ok():
                return self._err(503, 'tailscale indisponible', 'not_implemented')
            body = self._read_json_body()
            if body is None:
                return
            routes = body.get('routes', [])
            if not isinstance(routes, list):
                return self._err(400, 'routes: liste attendue', 'bad_request')
            result, err = tailscale_advertise_routes(routes)
            if err:
                return self._err(502, err, 'upstream_unreachable')
            return self._send(200, envelope(result))
        if hs == 'tailscale/exit-node':
            if not tailscale_ok():
                return self._err(503, 'tailscale indisponible', 'not_implemented')
            body = self._read_json_body()
            if body is None:
                return
            enable = body.get('enable', False)
            result, err = tailscale_exit_node(enable=bool(enable))
            if err:
                return self._err(502, err, 'upstream_unreachable')
            return self._send(200, envelope(result))
        return self._err(404, 'route inconnue', 'not_implemented')

    def log_message(self, *a):
        pass


if __name__ == '__main__':
    # Sampler ressources bastion en tache de fond (inerte si pas de capability).
    threading.Thread(target=_bastion_sampler, daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0', PORT), Handler).serve_forever()
