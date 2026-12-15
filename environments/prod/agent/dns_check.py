"""Capability dns de l'agent : constats DNS en lecture seule.

Capteur, jamais autorité : lit la zone par l'API PowerDNS du fournisseur,
interroge un résolveur public en DNS sur HTTPS (le firewall détourne le DNS
UDP/TCP 53 vers l'extérieur : une requête directe à un serveur de noms du
fournisseur n'atteint pas ce serveur) et le résolveur interne, puis requête la
VIP Kemp avec l'en-tête Host. N'écrit rien. Ne sait pas ce que le
portail déclare (la Policy est côté credentials-api) : il ne rend que des
faits, `undeclared_exposure` et `declared_not_exposed` s'y ajoutent là-bas.

Le DNS est en split-brain : la zone du fournisseur fait foi pour « exposé en
externe ». Un nom est exposé s'il résout vers l'adresse publique attendue.
Contrat : credentials-api/openapi.yaml, GET /api/dns/check.
"""
import hashlib
import http.client
import json
import re
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

IP_RE = re.compile(r'^\d{1,3}(\.\d{1,3}){3}$')
# Nom DNS sûr pour dig : pas de tiret en tête (option), joker initial permis.
NAME_RE = re.compile(r'^(\*\.)?[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?)+$')
HOST_RE = re.compile(r'^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$|^\d{1,3}(\.\d{1,3}){3}$')
CNAME_DEPTH = 5


def _fqdn(name):
    return str(name).rstrip('.').lower()


def _records(rr):
    return [r['content'] for r in rr.get('records', []) if not r.get('disabled')]


def exposed_names(rrsets, public_ip):
    """Noms de la zone dont l'adresse finale est public_ip : A direct, ou CNAME
    suivi dans la zone (profondeur bornée)."""
    a, cname = {}, {}
    for rr in rrsets:
        if rr.get('type') == 'A':
            a[_fqdn(rr['name'])] = _records(rr)
        elif rr.get('type') == 'CNAME':
            cname[_fqdn(rr['name'])] = [_fqdn(v) for v in _records(rr)]

    def final_ips(name, depth=0):
        if name in a:
            return a[name]
        if depth < CNAME_DEPTH and name in cname:
            return [ip for t in cname[name] for ip in final_ips(t, depth + 1)]
        return []

    return sorted(n for n in set(a) | set(cname) if public_ip in final_ips(n))


def api_view(rrsets, name):
    """Ce que l'API du fournisseur dit d'un nom, et de son _acme-challenge."""
    out = {'A': [], 'CNAME': [], 'acme_challenge': []}
    challenge = '_acme-challenge.' + name
    for rr in rrsets:
        n, t = _fqdn(rr['name']), rr.get('type')
        if n == name and t in ('A', 'CNAME'):
            out[t] += _records(rr)
        elif n == challenge and t in ('TXT', 'CNAME'):
            out['acme_challenge'] += _records(rr)
    return out


def _ips(values):
    return [v for v in values if IP_RE.match(v)]


def kemp_no_route(probe, control):
    """Kemp route sur l'en-tête Host. Constaté le 26/10/2026 : pour un nom qu'il
    ne connaît pas, il accepte la connexion TLS puis la ferme sans réponse HTTP.
    `control` (nom inventé) établit que la VIP est vivante ; si elle ne l'est
    pas, il n'y a pas de verdict sur le nom. shortcut: repose sur ce
    comportement observé ; si Kemp renvoyait un jour une page par défaut, il
    faudrait comparer statut et corps à ceux du témoin."""
    if not control['connected']:
        return False
    return probe['connected'] and not probe['reachable']


def classify(public_ip, internal_ip, public, internal, probe, control):
    """Constats et statut d'un nom exposé."""
    f = []
    if public['reachable']:
        ips = _ips(public['values'])
        if not ips:
            f.append('not_published')
        elif public_ip not in ips:
            f.append('wrong_target')
    if internal['reachable'] and internal_ip not in _ips(internal['values']):
        f.append('internal_wrong_target')
    if probe is not None and kemp_no_route(probe, control):
        f.append('kemp_no_route')
    if 'not_published' in f:
        status = 'missing'
    elif 'kemp_no_route' in f:
        status = 'unreachable'
    elif f:
        status = 'diverge'
    else:
        status = 'ok'
    return f, status


# --- Accès réseau -----------------------------------------------------------

def dig(server, name, rtype, timeout=3):
    """(reachable, valeurs). reachable=False si le serveur ne répond pas."""
    if not (HOST_RE.match(server) and NAME_RE.match(name)):
        raise ValueError('nom ou serveur invalide: %r %r' % (server, name))
    p = subprocess.run(['dig', '+short', '+time=%d' % timeout, '+tries=1', '@' + server, name, rtype],
                       capture_output=True, text=True, timeout=timeout * 2 + 2)
    if p.returncode != 0:
        return False, []
    return True, [line.strip().rstrip('.') for line in p.stdout.splitlines() if line.strip()]


DOH_TYPES = {'A': 1, 'TXT': 16}


def doh(url, name, rtype, timeout=5):
    """(reachable, valeurs) par DNS sur HTTPS (JSON, port 443). NXDOMAIN et
    réponse vide sont joignables avec zéro valeur ; reachable=False si le
    résolveur ne répond pas."""
    if not (url.startswith('https://') and NAME_RE.match(name)):
        raise ValueError('url ou nom invalide: %r %r' % (url, name))
    req = urllib.request.Request('%s?name=%s&type=%s' % (url, urllib.parse.quote(name), rtype),
                                 headers={'Accept': 'application/dns-json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.load(r)
    except (OSError, ValueError):
        return False, []
    if body.get('Status') not in (0, 3):
        return False, []
    return True, [a['data'].strip('"').rstrip('.') for a in body.get('Answer', []) if a.get('type') == DOH_TYPES[rtype]]


def probe(vip, host, timeout=5):
    """Requête HTTPS vers la VIP avec l'en-tête Host. Certificat non vérifié :
    on mesure ce que la VIP présente, on ne s'authentifie pas auprès d'elle.
    `connected` : TLS établi ; `reachable` : une réponse HTTP est revenue."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    out = {'connected': False, 'reachable': False, 'http_status': 0, 'tls_sha256': ''}
    c = http.client.HTTPSConnection(vip, 443, timeout=timeout, context=ctx)
    try:
        c.connect()
        der = c.sock.getpeercert(binary_form=True)
        out.update(connected=True, tls_sha256=hashlib.sha256(der).hexdigest() if der else '')
        c.request('GET', '/', headers={'Host': host, 'Connection': 'close'})
        out.update(reachable=True, http_status=c.getresponse().status)
    except (OSError, http.client.HTTPException):
        pass
    finally:
        c.close()
    return out


def _bao(container, addr, *args, token=None, stdin=None):
    env = ['-e', 'BAO_ADDR=' + addr, '-e', 'BAO_SKIP_VERIFY=true']
    if token:
        env += ['-e', 'BAO_TOKEN=' + token]
    cmd = ['docker', 'exec'] + (['-i'] if stdin is not None else []) + env + [container, 'bao'] + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=15, input=stdin)
    if p.returncode != 0:
        raise RuntimeError('openbao: %s' % ((p.stderr or p.stdout).strip()[:200] or 'échec'))
    return p.stdout.strip()


def provider_credentials(container, addr, approle_file, secret_path):
    """Clé d'API DNS lue dans OpenBao par l'AppRole dédié (lecture seule). Le
    secret_id passe par l'entrée standard, jamais en argument visible de ps."""
    vals = {}
    with open(approle_file) as fh:
        for line in fh:
            k, _, v = line.strip().partition('=')
            vals[k] = v.strip('"\'')
    role_id, secret_id = vals.get('DNS_ROLE_ID'), vals.get('DNS_SECRET_ID')
    if not role_id or not secret_id:
        raise RuntimeError('DNS_ROLE_ID / DNS_SECRET_ID manquants dans %s' % approle_file)
    token = _bao(container, addr, 'write', '-field=token', 'auth/approle/login',
                 'role_id=' + role_id, 'secret_id=-', stdin=secret_id)
    data = json.loads(_bao(container, addr, 'kv', 'get', '-format=json', secret_path, token=token))['data']['data']
    return data['api_url'], data['server_name'], data['api_key']


def zone_rrsets(api_url, server_name, api_key, zone):
    req = urllib.request.Request('%s/api/v1/servers/%s/zones/%s.' % (api_url.rstrip('/'), server_name, zone),
                                 headers={'X-API-Key': api_key})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)['rrsets']


RECORD_TTL = 3600


class RecordError(Exception):
    """Refus de création : `status` est le code HTTP à rendre."""
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def record_to_create(rrsets, zone, fqdn, public_ip):
    """Enregistrement A à poser, ou RecordError. Seule écriture DNS du portail :
    elle n'écrase jamais, un nom qui possède déjà un enregistrement de n'importe
    quel type est refusé. Fonction pure : la lecture de la zone est faite avant."""
    fqdn = _fqdn(fqdn)
    if not NAME_RE.match(fqdn) or fqdn.startswith('*'):
        raise RecordError(400, 'nom invalide')
    if not fqdn.endswith('.' + zone):
        raise RecordError(400, 'le nom doit être un sous-domaine strict de %s' % zone)
    if any(_fqdn(rr['name']) == fqdn for rr in rrsets):
        raise RecordError(409, '%s possède déjà un enregistrement' % fqdn)
    return {'name': fqdn + '.', 'type': 'A', 'ttl': RECORD_TTL, 'changetype': 'REPLACE',
            'records': [{'content': public_ip, 'disabled': False}]}


def create_record(cfg, creds, fqdn):
    """Publie fqdn dans la zone du fournisseur (A vers la cible publique)."""
    api_url, server_name, api_key = creds
    rr = record_to_create(zone_rrsets(*creds, cfg['zone']), cfg['zone'], fqdn, cfg['public_ip'])
    req = urllib.request.Request('%s/api/v1/servers/%s/zones/%s.' % (api_url.rstrip('/'), server_name, cfg['zone']),
                                 data=json.dumps({'rrsets': [rr]}).encode(), method='PATCH',
                                 headers={'X-API-Key': api_key, 'Content-Type': 'application/json'})
    try:
        urllib.request.urlopen(req, timeout=20).close()
    except urllib.error.HTTPError as e:
        raise RecordError(502, 'le fournisseur a refusé l\'écriture (HTTP %s)' % e.code)
    except OSError as e:
        raise RecordError(502, 'fournisseur injoignable : %s' % e)
    return {'name': rr['name'].rstrip('.'), 'type': 'A', 'content': cfg['public_ip'], 'ttl': RECORD_TTL}


def check(cfg, creds):
    """Constats DNS. cfg : zone, doh_url, public_ip, internal_ip,
    internal_resolver, vip. creds : (api_url, server_name, api_key).
    Aucune source n'est remplacée par une valeur par défaut : une source muette
    figure dans `sources` avec ok=false."""
    sources = []
    try:
        rrsets = zone_rrsets(*creds, cfg['zone'])
        sources.append({'name': 'provider-api', 'ok': True})
    except (OSError, ValueError, KeyError) as e:
        return {'generated_at': datetime.now(timezone.utc).isoformat(), 'items': [],
                'sources': [{'name': 'provider-api', 'ok': False, 'error': str(e)[:200]}]}

    public_ok, _ = doh(cfg['doh_url'], cfg['zone'], 'A')
    sources.append({'name': 'public-doh', 'ok': public_ok,
                    **({} if public_ok else {'error': 'résolveur public %s injoignable' % cfg['doh_url']})})

    control = probe(cfg['vip'], 'dns-check-inconnu.' + cfg['zone'])
    sources.append({'name': 'kemp-probe', 'ok': control['connected'],
                    **({} if control['connected'] else {'error': 'VIP %s injoignable en HTTPS' % cfg['vip']})})

    internal_ok, _ = dig(cfg['internal_resolver'], cfg['zone'], 'SOA')
    sources.append({'name': 'internal-resolver', 'ok': internal_ok,
                    **({} if internal_ok else {'error': 'résolveur %s muet' % cfg['internal_resolver']})})

    items = []
    for name in exposed_names(rrsets, cfg['public_ip']):
        if not NAME_RE.match(name):
            continue
        pub_ok, pub_vals = doh(cfg['doh_url'], name, 'A')
        ok, vals = dig(cfg['internal_resolver'], name, 'A')
        internal = {'reachable': ok, 'values': vals}
        pr = None if name.startswith('*') else probe(cfg['vip'], name)
        f, status = classify(cfg['public_ip'], cfg['internal_ip'], {'reachable': pub_ok, 'values': pub_vals}, internal, pr, control)
        items.append({'name': name, 'expected_public': cfg['public_ip'], 'expected_internal': cfg['internal_ip'],
                      'api': api_view(rrsets, name), 'public': {'reachable': pub_ok, 'values': pub_vals}, 'internal': vals if ok else [],
                      **({'probe': {k: pr[k] for k in ('reachable', 'http_status', 'tls_sha256')}} if pr else {}),
                      'status': status, 'findings': f})
    return {'generated_at': datetime.now(timezone.utc).isoformat(), 'items': items, 'sources': sources}
