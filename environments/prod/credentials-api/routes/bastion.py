#!/usr/bin/env python3
"""Route bastion : navigateur jetable (sessions ephemeres xrdp) via le broker.

Modele ADMIN-PROVISIONNE (pas de self-service) : l'admin instancie un container
et l'affecte a un utilisateur (URL + config minimale). L'utilisateur ne voit un
lien de lancement QUE si un bastion lui est affecte ; le lancement va DIRECTEMENT
dans la session, pas dans l'UI Guacamole.

credentials-api ne touche jamais Docker : il delegue a l'AGENT de la VM bastion
(.90) le cycle de vie des conteneurs (capability `bastion`, auth allowlist IP).

Le Guacamole bastion (.90) est json-auth-only (contexte web /ephnav, PAS de base
JDBC/postgres) : credentials-api ne lit/ecrit donc PLUS la base Guacamole pour le
bastion. Il tient un CARNET d'affectations dans SON PROPRE store
(pomeguac_bastion_assignment) et le launch construit la connexion INLINE dans le
token json-auth (le Guac .90 ne connait aucune connexion en base).

Endpoints :
  GET    /api/bastion/mine               (user)  le bastion qui m'est affecte (ou rien)
  POST   /api/bastion/assign             (admin) instancie + affecte {user,url,name,variant}
  GET    /api/bastion/sessions           (admin) sessions actives + cap ({sessions, max})
  DELETE /api/bastion/sessions/<cname>   (admin) detruit une session
  GET    /api/bastion/targets            (admin) suggestions d'URL (dropdown)
  POST   /api/bastion/launch             (user)  lance MON bastion (anti-IDOR)
"""

import base64
import json
import logging
import re
from urllib.parse import urlsplit

from flask import Blueprint, request, jsonify
import requests as http_requests

from config import (
    BASTION_BROKER_URL,
    BASTION_GUAC_TOKEN_URL, BASTION_GUAC_PUBLIC_URL,
    JSON_SECRET_KEY,
    BASTION_SELFSERVICE_ENABLED, BASTION_SELFSERVICE_URL,
    BASTION_SELFSERVICE_VARIANT, BASTION_SELFSERVICE_ALLOWED_DOMAINS,
    BASTION_SELFSERVICE_GROUP, BASTION_SELFSERVICE_CUSTOM_DOMAINS,
)
from auth import verify_user_header, _require_admin
import db
import session_trace
import roles
from guacamole import build_launch_payload, generate_json_auth_token
from guac_agent import provision_drive

logger = logging.getLogger(__name__)

bastion_bp = Blueprint('bastion', __name__)

# Aligne sur bastion-agent.sh.j2:44 : slug = user en minuscules, chars hors
# [a-z0-9_.-] remplaces par '-', tronque a 48 -> cname = "bastion-eph-" (12) +
# slug (<=48) = <=60. Un identifiant AD prenom.nom (point) ou un underscore
# etait REJETE ici (regex ne les autorisait pas) : un kill explicite depuis
# l'UI admin/correspondant echouait en 400 pour ces utilisateurs (incident
# digard.stephane, 2026-08-14).
_CNAME_RE = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')
# Categorie de log (api-v2 : LOG_CATEGORY_PROGRAM['affectation']) -> Journal des
# actions. Meme convention que correspondants.py/content.py.
TRACE_APP = 'affectation-trace'


def _broker(method, path, **kw):
    """Appel a l'agent .90 (capability bastion). Auth = allowlist IP (pas de
    token) ; on forwarde X-Forwarded-Groups pour le gate admin de l'agent. Le
    cycle de vie (spawn/list/destroy) est servi par l'agent sous
    /api/vms/<host>/agent/bastion/*. Retourne (status_code, data) ou None si non
    configure ; data = contenu deballe de l'enveloppe agent (cle 'data')."""
    if not BASTION_BROKER_URL:
        return None
    # Appel direct au broker (l'agent .90) : l'agent ignore le segment <host>,
    # on met 'self' (l'hote de l'agent lui-meme).
    url = BASTION_BROKER_URL.rstrip('/') + '/api/vms/self/agent/bastion' + path
    headers = {'X-Forwarded-Groups': ','.join(getattr(request, 'groups', []) or [])}
    r = http_requests.request(method, url, headers=headers, timeout=90, **kw)
    try:
        body = r.json()
    except ValueError:
        return r.status_code, {'raw': r.text}
    if r.ok and isinstance(body, dict) and 'data' in body:
        return r.status_code, body['data']
    return r.status_code, body


def _parse_cname_port(data):
    """Extrait (cname, port) de la reponse spawn de l'agent, robuste au format :
      - dict avec cles ('container'/'cname', 'port') ;
      - ou chaine brute 'OK spawn -> container=<cname> port=<port> user=... url=...'
        (potentiellement nichee dans data['raw']/['stdout']/['output']).
    Retourne (None, None) si introuvable ; port converti en int (ou None)."""
    cname = None
    port = None
    blob = ''
    if isinstance(data, dict):
        cname = data.get('cname') or data.get('container')
        port = data.get('port')
        # L'agent .90 renvoie envelope({'result': '<stdout bastion-agent.sh>'}) ->
        # cle 'result' en priorite ; fallbacks raw/stdout/output par prudence.
        blob = (data.get('result') or data.get('raw') or data.get('stdout')
                or data.get('output') or '')
    elif isinstance(data, str):
        blob = data
    if isinstance(blob, str) and blob:
        if not cname:
            # \S+ (pas [A-Za-z0-9-]+) : le format est "container=<cname> port=..."
            # (espace-delimite), et <cname> peut contenir '.'/'_' (identifiants
            # AD prenom.nom, cf bastion-agent.sh.j2:44). L'ancienne regex
            # tronquait le cname au premier '.', stockant en base un nom
            # DIFFERENT du conteneur reel -> plus aucun relaunch ne le
            # reconnaissait comme "deja vivant" -> 409 already_running en
            # boucle a chaque tentative (incident digard.stephane, 2026-08-14).
            m = re.search(r'container=(\S+)', blob)
            if m:
                cname = m.group(1)
        if port is None:
            m = re.search(r'port=(\d+)', blob)
            if m:
                port = m.group(1)
    if port is not None:
        try:
            port = int(port)
        except (TypeError, ValueError):
            port = None
    return cname, port


def _valid_url(u):
    return u.startswith('http://') or u.startswith('https://')


def _favoris_navigateur(groupes):
    """Favoris du navigateur jetable = les applications « navigateur » (type
    bastion) du catalogue visibles par l'utilisateur. Construit les children
    Bookmarks Chrome, prets a inserer cote conteneur (l'agent ne les fabrique pas).

    Best-effort : si le catalogue est illisible, on renvoie [] (le conteneur
    retombe sur son signet par defaut). Ne bloque JAMAIS un lancement."""
    try:
        from routes.app_links import _projection
        apps = _projection()
    except Exception:
        logger.warning("favoris navigateur : catalogue illisible", exc_info=True)
        return []
    grp = set(groupes or [])
    favoris = []
    for a in apps:
        if a.get('type') != 'bastion':
            continue
        ag = a.get('groups') or []
        if ag and not (grp & set(ag)):
            continue
        favoris.append({'date_added': '0', 'id': str(len(favoris) + 2),
                        'name': a.get('label') or a.get('id'),
                        'type': 'url', 'url': a.get('url')})
    return favoris


def _liste_domaines(brut):
    """JSON array de domaines (env) -> liste en minuscules ; illisible -> []."""
    if not brut:
        return []
    try:
        parsed = json.loads(brut)
    except ValueError:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(d).strip().lower() for d in parsed if str(d).strip()]


def _couvert(hote, domaines):
    return any(hote == d or hote.endswith('.' + d) for d in domaines)


def _domaines_saisis(brut):
    """Liste blanche saisie au lancement -> (domaines normalises, None) ou
    (None, message). Accepte « *.example.com » comme « example.com » (un domaine nu
    couvre deja ses sous-domaines). Chaque entree doit rester sous le plafond
    BASTION_SELFSERVICE_CUSTOM_DOMAINS : sans cela, la saisie ouvrirait le
    conteneur a n'importe quel site."""
    if not isinstance(brut, list):
        return None, 'allowedDomains: liste attendue'
    plafond = _liste_domaines(BASTION_SELFSERVICE_CUSTOM_DOMAINS)
    retenus = []
    for d in brut:
        d = str(d).strip().lower()
        if d.startswith('*.'):
            d = d[2:]
        if not d:
            continue
        if not _couvert(d, plafond):
            return None, "Domaine hors perimetre autorise : " + d
        if d not in retenus:
            retenus.append(d)
    return retenus, None


def _cible_autorisee(demandee, autorises=None):
    """Cible du navigateur jetable : celle demandee par la tuile, ou celle de
    l'inventaire a defaut.

    Le portail porte DESORMAIS plusieurs applications de ce type (l'intranet,
    Webfor v2...) : chacune apporte son adresse. Sans controle, l'endpoint
    deviendrait un ouvre-tout — n'importe qui demanderait n'importe quelle
    adresse et la ferait charger par un conteneur de notre reseau.

    La barriere est la MEME liste que celle du kiosque
    (BASTION_SELFSERVICE_ALLOWED_DOMAINS, ou `autorises` quand l'appelant l'a saisie) : ce qu'il a le droit de visiter, on a
    le droit de le lui demander. Liste vide = aucune cible libre acceptee, on
    retombe sur l'inventaire — pas d'ouverture par omission.

    Retourne (url, None) ou (None, message)."""
    if not demandee:
        return BASTION_SELFSERVICE_URL, None
    demandee = demandee.strip()
    if not _valid_url(demandee):
        return None, 'Adresse invalide'
    if demandee == BASTION_SELFSERVICE_URL:
        return demandee, None
    try:
        import urllib.parse
        hote = (urllib.parse.urlsplit(demandee).hostname or '').lower()
    except Exception:
        return None, 'Adresse invalide'
    if not hote:
        return None, 'Adresse invalide'
    if autorises is None:
        autorises = _liste_domaines(BASTION_SELFSERVICE_ALLOWED_DOMAINS)
    if _couvert(hote, autorises):
        return demandee, None
    return None, ("Cette adresse n'est pas autorisee pour le navigateur securise (" + hote + ")")


@bastion_bp.route('/api/applications/bastion/mine', methods=['GET'])
@verify_user_header
def bastion_mine():
    """Le bastion ephemere affecte a l'utilisateur courant (ou rien).

    L'UI affiche un bouton 'Lancer' (-> POST /api/applications/bastion/launch)
    seulement si assigned=true, sinon un simple message. Plus de connection_id :
    la connexion n'existe plus en base (construite inline au launch)."""
    rec = db.bastion_assignment_for_user(request.username)
    if not rec:
        return jsonify({'assigned': False})
    return jsonify({
        'assigned': True,
        'cname': rec['cname'],
        'name': rec['name'],
        'host': rec['host'],
        'variant': rec['variant'],
    })


@bastion_bp.route('/api/applications/bastion/assign', methods=['POST'])
@verify_user_header
def bastion_assign():
    """ADMIN : instancie un container bastion et l'affecte a un utilisateur.

    Body : {user, url, name, variant, allowedDomains}. L'URL est posee par l'admin
    (config minimale). variant = version de l'image : 'firefox' (defaut) ou
    'chromium'. On persiste ensuite l'affectation (cname/port) dans le carnet local
    -> plus aucune ecriture dans la base Guacamole."""
    deny = _require_admin()
    if deny:
        return deny
    body = request.get_json(silent=True) or {}
    user = str(body.get('user', '')).strip()
    url = str(body.get('url', '')).strip()
    name = str(body.get('name', '')).strip()
    variant = (str(body.get('variant', 'firefox')).strip().lower() or 'firefox')
    # Allow-list posee A LA CREATION (facultative) : liste de domaines. Vide =>
    # navigation libre (l'image garde son defaut). L'agent .90 la valide.
    allowed_domains = body.get('allowedDomains') or []
    if not isinstance(allowed_domains, list):
        return jsonify({'error': 'allowedDomains: liste attendue'}), 400
    if not user:
        return jsonify({'error': 'user requis'}), 400
    if not _valid_url(url):
        return jsonify({'error': 'url http/https requise'}), 400
    if variant not in ('firefox', 'chromium'):
        return jsonify({'error': 'variant invalide (firefox|chromium)'}), 400
    # Titre par defaut si non saisi (stocke -> affiche cote user + libelle du launch).
    if not name:
        # ASCII STRICT. Ce nom devient l'identifiant de connexion, transmis au
        # client dans base64("<nom>\0c\0json"). Le decodage base64 du client
        # Guacamole n'est pas UTF-8 : un tiret cadratin (3 octets) en ressort en
        # 3 caracteres parasites, le nom ne correspond plus a celui du serveur, et
        # l'utilisateur lit « la connexion demandee n'existe pas ». Cote serveur
        # tout est pourtant correct : l'API resout l'identifiant sans broncher.
        name = 'Navigateur jetable - ' + user
    res = _broker('POST', '/sessions', json={'user': user, 'url': url, 'name': name,
                                             'variant': variant, 'allowedDomains': allowed_domains})
    if res is None:
        return jsonify({'error': 'Bastion non configure'}), 503
    code, rbody = res
    if code >= 400:
        return jsonify(rbody), code
    cname, port = _parse_cname_port(rbody)
    if not cname or port is None:
        logger.error(f"bastion assign: reponse agent illisible (cname={cname} port={port}) rbody={rbody!r}")
        return jsonify({'error': 'Reponse agent illisible (cname/port introuvables)'}), 502
    host = urlsplit(BASTION_BROKER_URL).hostname or ''
    db.bastion_assignment_upsert(username=user, cname=cname, port=port,
                                 host=host, url=url, name=name, variant=variant)
    logger.info(f"Bastion assign: admin={request.username} -> user={user} cname={cname} port={port} url={url}")
    return jsonify({'assigned': True, 'cname': cname, 'port': port,
                    'host': host, 'name': name, 'variant': variant}), code


@bastion_bp.route('/api/applications/bastion/sessions', methods=['GET'])
@verify_user_header
def bastion_sessions():
    """Sessions actives — ADMIN uniquement. Emplacements = pomeguac_bastion_max_sessions
    (releve dynamiquement aupres de l'agent, jamais fige cote UI).

    Enrichit chaque session avec le carnet local (host, user, url) indexe par cname.
    On n'ecrase PAS un champ 'host' deja fourni par l'agent."""
    deny = _require_admin()
    if deny:
        return deny
    res = _broker('GET', '/sessions')
    if res is None:
        return jsonify({'error': 'Bastion non configure'}), 503
    code, body = res
    sessions = body.get('sessions', []) if code < 400 and isinstance(body, dict) else body
    max_slots = body.get('max') if isinstance(body, dict) else None
    if isinstance(sessions, list):
        book = {r['cname']: r for r in db.bastion_assignments_all()}
        _host = urlsplit(BASTION_BROKER_URL).hostname or ''
        for s in sessions:
            if not isinstance(s, dict):
                continue
            rec = book.get(s.get('cname') or s.get('container'))
            if rec:
                if not s.get('host'):
                    s['host'] = rec.get('host') or _host
                s.setdefault('user', rec.get('username'))
                s.setdefault('url', rec.get('url'))
            elif not s.get('host'):
                s['host'] = _host
    return jsonify({'sessions': sessions, 'max': max_slots}), code


@bastion_bp.route('/api/applications/bastion/sessions/<cname>', methods=['DELETE'])
@verify_user_header
def bastion_kill(cname):
    """Detruit une session. ADMIN : n'importe quelle session (admin-provisionnee
    ou self-service). Titulaire de bastion.manage : uniquement les sessions
    self-service (mode='self', navigateur confine libre-service) dont le
    proprietaire est dans son perimetre -- jamais une affectation admin, qui reste
    reservee a l'admin complet. Sur succes broker, retire aussi l'affectation du
    carnet local."""
    if not _CNAME_RE.match(cname):
        return jsonify({'error': 'nom de session invalide'}), 400
    is_full_admin = _require_admin() is None
    if not is_full_admin:
        deny = roles.require_capability('bastion.manage')
        if deny:
            return deny
        rec = db.bastion_assignment_get(cname)
        if not rec:
            return roles.target_not_found()
        if rec.get('mode') != 'self':
            return jsonify({'error': "Reserve a l'admin pour une session non self-service",
                            'code': 'forbidden'}), 403
        try:
            refus = roles.check_target(rec.get('username') or '')
        except roles.KeycloakUnavailable:
            return roles.kc_unavailable()
        if refus:
            return refus
    res = _broker('DELETE', '/sessions/' + cname)
    if res is None:
        return jsonify({'error': 'Bastion non configure'}), 503
    code, body = res
    if code < 400:
        db.bastion_assignment_delete(cname)
        # Un correspondant qui tue la session d'un autre est une action
        # d'administration comme les autres : elle doit se voir au meme titre
        # qu'un masquage/renommage. Trace inconditionnelle (admin inclus).
        session_trace.record('bastion_kill', username=request.username,
                             detail={'cname': cname, 'admin': is_full_admin},
                             app_name=TRACE_APP)
    logger.info(f"Bastion kill: user={request.username} session={cname}")
    return jsonify(body), code


@bastion_bp.route('/api/applications/bastion/self-sessions', methods=['GET'])
@verify_user_header
def bastion_self_sessions():
    """Sessions self-service (navigateur confine libre-service) actives —
    CORRESPONDANT et ADMIN. Meme source que /sessions (broker + carnet local)
    mais filtree au mode='self' : un correspondant ne voit ni ne peut agir sur
    les affectations admin-provisionnees (ecran /sessions, admin uniquement)."""
    deny = roles.require_capability('bastion.manage')
    if deny:
        return deny
    # Perimetre : seules les sessions dont le proprietaire est visible.
    try:
        visible = roles.login_visible_predicate()
    except roles.KeycloakUnavailable:
        return roles.kc_unavailable()
    res = _broker('GET', '/sessions')
    if res is None:
        return jsonify({'error': 'Bastion non configure'}), 503
    code, body = res
    sessions = body.get('sessions', []) if code < 400 and isinstance(body, dict) else body
    out = []
    if isinstance(sessions, list):
        book = {r['cname']: r for r in db.bastion_assignments_all() if r.get('mode') == 'self'}
        _host = urlsplit(BASTION_BROKER_URL).hostname or ''
        for s in sessions:
            if not isinstance(s, dict):
                continue
            rec = book.get(s.get('cname') or s.get('container'))
            if not rec:
                continue  # pas une session self-service -> hors de cette vue
            if not visible(rec.get('username')):
                continue  # proprietaire hors du perimetre de l'appelant
            if not s.get('host'):
                s['host'] = rec.get('host') or _host
            s.setdefault('user', rec.get('username'))
            s.setdefault('url', rec.get('url'))
            out.append(s)
    return jsonify(out), code


@bastion_bp.route('/api/applications/bastion/targets', methods=['GET'])
@verify_user_header
def bastion_targets():
    """Suggestions d'URL pour le dropdown admin — ADMIN uniquement."""
    deny = _require_admin()
    if deny:
        return deny
    res = _broker('GET', '/targets')
    if res is None:
        return jsonify({'error': 'Bastion non configure'}), 503
    code, body = res
    return jsonify(body.get('targets', {}) if code < 400 and isinstance(body, dict) else body), code


@bastion_bp.route('/api/applications/bastion/targets', methods=['POST'])
@verify_user_header
def bastion_target_add():
    """Crée/maj un SIGNET bastion (URL ad-hoc) — ADMIN. Body: {name, url}.
    Les signets ne sont PAS dans l'inventaire (URL non connues a priori) : l'agent
    .90 possède targets.json en R/W."""
    deny = _require_admin()
    if deny:
        return deny
    body_in = request.get_json(silent=True) or {}
    res = _broker('POST', '/targets', json={'name': body_in.get('name', ''), 'url': body_in.get('url', '')})
    if res is None:
        return jsonify({'error': 'Bastion non configure'}), 503
    code, body = res
    return jsonify(body.get('targets', {}) if code < 400 and isinstance(body, dict) else body), code


@bastion_bp.route('/api/applications/bastion/targets', methods=['DELETE'])
@verify_user_header
def bastion_target_del():
    """Supprime un signet bastion — ADMIN. Nom du signet en query (?name=)."""
    deny = _require_admin()
    if deny:
        return deny
    name = (request.args.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'nom de signet invalide'}), 400
    from urllib.parse import quote
    res = _broker('DELETE', '/targets/' + quote(name, safe=''))
    if res is None:
        return jsonify({'error': 'Bastion non configure'}), 503
    code, body = res
    return jsonify(body.get('targets', {}) if code < 400 and isinstance(body, dict) else body), code


@bastion_bp.route('/api/applications/bastion/launch', methods=['POST'])
@verify_user_header
def bastion_launch_mine():
    """Lance le bastion ephemere AFFECTE a l'appelant (session kiosk anonyme).

    ANTI-IDOR strict : on ne lance QUE l'affectation de request.username (aucun
    conn_id d'entree, aucune lecture de la base Guacamole). La connexion est
    construite INLINE dans le token json-auth (le Guac .90 ne connait aucune
    connexion en base). Le container xrdp n'a qu'un compte 'kiosk' -> auto-login
    -> navigateur, sans invite de login.

    Dependances obligatoires (pas de fallback silencieux) : JSON_SECRET_KEY,
    BASTION_GUAC_TOKEN_URL (POST du token), BASTION_GUAC_PUBLIC_URL (redirection).
    Chacune manquante -> 503 explicite."""
    if not JSON_SECRET_KEY:
        return jsonify({'error': 'JSON Auth non configure'}), 503
    if not BASTION_GUAC_TOKEN_URL:
        return jsonify({'error': 'Guacamole bastion (token) non configure'}), 503
    if not BASTION_GUAC_PUBLIC_URL:
        return jsonify({'error': 'Guacamole bastion (public) non configure'}), 503

    username = request.username
    rec = db.bastion_assignment_for_user(username)
    if not rec:
        return jsonify({'error': "Aucun bastion ephemere ne vous est affecte", 'assigned': False}), 404

    # Connexion RDP construite INLINE (kiosk/kiosk sur le port local du conteneur,
    # atteint via l'hote du Guac bastion : 127.0.0.1 cote guacd .90).
    params = {
        'hostname': '127.0.0.1',
        'port': str(rec['port']),
        'username': 'kiosk',
        'password': 'kiosk',
        'security': 'any',
        'ignore-cert': 'true',
        'resize-method': 'display-update',
        'server-layout': 'fr-fr-azerty',
        'enable-drive': 'true',
        'drive-name': 'Drive',
        'drive-path': '/drive/' + username,
        'create-drive-path': 'true',
    }
    connection_name = rec['name'] or ('Bastion ' + username + ' [' + rec['cname'] + ']')

    # build_launch_payload reinjecte le password sur conn_params : on passe kiosk.
    payload = build_launch_payload(
        username=username,
        connection_name=connection_name,
        protocol='rdp',
        params=params,
        password='kiosk',
        expires_minutes=5,
    )
    token = generate_json_auth_token(payload, JSON_SECRET_KEY)

    try:
        resp = http_requests.post(
            BASTION_GUAC_TOKEN_URL.rstrip('/') + '/ephnav/api/tokens',
            data={'data': token},
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            timeout=10,
            verify=False,
        )
    except Exception:
        logger.exception("bastion launch: POST token Guacamole bastion injoignable")
        return jsonify({'error': 'Guacamole bastion injoignable'}), 502
    if resp.status_code != 200:
        logger.error(f"bastion launch: Guacamole bastion token {resp.status_code}: {resp.text[:200]}")
        return jsonify({'error': f'Guacamole a refuse le token (HTTP {resp.status_code})'}), 502
    try:
        auth_token = resp.json().get('authToken')
    except ValueError:
        auth_token = None
    if not auth_token:
        return jsonify({'error': 'Pas de authToken dans la reponse Guacamole'}), 502

    client_id = base64.b64encode(
        f"{connection_name}\x00c\x00json".encode('utf-8')
    ).decode()
    redirect_url = (BASTION_GUAC_PUBLIC_URL.rstrip('/')
                    + '/#/client/' + client_id + '?token=' + auth_token)
    logger.info(f"Bastion launch: user={username} cname={rec['cname']} port={rec['port']}")
    return jsonify({'success': True, 'url': redirect_url})


# ===========================================================================
# SELF-SERVICE : un navigateur par user, cree A LA DEMANDE par l'utilisateur
# ===========================================================================
# Distinct du chemin ADMIN ci-dessus (affectation manuelle, INCHANGE). Ici la
# personne, dans SA session portail, cree/relance SON navigateur (idempotent :
# un seul par user). Reutilise le meme broker (.90), le meme carnet (mode='self')
# et le meme token json-auth. Le cap GLOBAL reste celui de l'agent (spawn refuse
# au-dela de MAX). Le menage TTL (reaper) ferme les navigateurs self-service
# inactifs — voir bastion_reaper.py.


def _broker_live_cnames():
    """Ensemble des cname de conteneurs bastion VIVANTS (via le broker). None si
    le broker est injoignable/non configure (on ne conclut alors PAS a la mort
    d'un conteneur)."""
    res = _broker('GET', '/sessions')
    if res is None:
        return None
    code, body = res
    if code >= 400:
        return None
    sessions = body.get('sessions', []) if isinstance(body, dict) else body
    out = set()
    for s in sessions or []:
        if isinstance(s, dict):
            cn = s.get('cname') or s.get('container')
            if cn:
                out.add(cn)
    return out


def _launch_kiosk(username, port, connection_name):
    """Construit la connexion RDP INLINE (kiosk/kiosk sur 127.0.0.1:port du Guac
    .90), POSTe le token json-auth et renvoie (ok, url_ou_erreur, status)."""
    params = {
        'hostname': '127.0.0.1',
        'port': str(port),
        'username': 'kiosk',
        'password': 'kiosk',
        'security': 'any',
        'ignore-cert': 'true',
        'resize-method': 'display-update',
        'server-layout': 'fr-fr-azerty',
        'enable-drive': 'true',
        'drive-name': 'Drive',
        'drive-path': '/drive/' + username,
        'create-drive-path': 'true',
    }
    payload = build_launch_payload(
        username=username, connection_name=connection_name, protocol='rdp',
        params=params, password='kiosk', expires_minutes=5)
    token = generate_json_auth_token(payload, JSON_SECRET_KEY)
    try:
        resp = http_requests.post(
            BASTION_GUAC_TOKEN_URL.rstrip('/') + '/ephnav/api/tokens',
            data={'data': token},
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            timeout=10, verify=False)
    except Exception:
        logger.exception("bastion self-launch: POST token Guacamole bastion injoignable")
        return False, 'Guacamole bastion injoignable', 502
    if resp.status_code != 200:
        logger.error(f"bastion self-launch: token {resp.status_code}: {resp.text[:200]}")
        return False, f'Guacamole a refuse le token (HTTP {resp.status_code})', 502
    try:
        auth_token = resp.json().get('authToken')
    except ValueError:
        auth_token = None
    if not auth_token:
        return False, 'Pas de authToken dans la reponse Guacamole', 502
    client_id = base64.b64encode(
        f"{connection_name}\x00c\x00json".encode('utf-8')).decode()
    url = (BASTION_GUAC_PUBLIC_URL.rstrip('/')
           + '/#/client/' + client_id + '?token=' + auth_token)
    return True, url, 200


@bastion_bp.route('/api/applications/bastion/self-launch', methods=['POST'])
@verify_user_header
def bastion_self_launch():
    """USER : cree (ou relance) MON navigateur securise. Idempotent : un seul par
    user — si le mien tourne deja, on le relance ; sinon on en cree un neuf."""
    if not BASTION_SELFSERVICE_ENABLED:
        return jsonify({'error': 'Navigateur a la demande desactive'}), 503
    if not JSON_SECRET_KEY or not BASTION_GUAC_TOKEN_URL or not BASTION_GUAC_PUBLIC_URL:
        return jsonify({'error': 'Guacamole bastion non configure'}), 503
    if not _valid_url(BASTION_SELFSERVICE_URL):
        return jsonify({'error': 'URL du site interne non configuree'}), 503

    corps = request.get_json(silent=True) or {}
    # Liste blanche saisie : reservee aux admins et correspondants, plafonnee par
    # l'inventaire. Elle vaut aussi pour l'URL de depart.
    saisis = None
    if corps.get('allowedDomains'):
        refus = roles.require_capability('bastion.manage')
        if refus:
            return refus
        saisis, refus = _domaines_saisis(corps.get('allowedDomains'))
        if refus:
            return jsonify({'error': refus, 'code': 'domain_not_allowed'}), 400
    cible, refus = _cible_autorisee(corps.get('url'), saisis or None)
    if refus:
        return jsonify({'error': refus, 'code': 'target_not_allowed'}), 400

    username = request.username
    groups = getattr(request, 'groups', []) or []
    if BASTION_SELFSERVICE_GROUP and BASTION_SELFSERVICE_GROUP not in groups:
        return jsonify({'error': 'Acces non autorise'}), 403

    # ASCII STRICT — cf. le commentaire du chemin admin ci-dessus : un
    # caractere non-ASCII dans ce nom casse la resolution cote client.
    name = 'Navigateur securise - ' + username
    live = _broker_live_cnames()
    rec = db.bastion_assignment_for_user(username)

    # Une liste blanche ne s'applique qu'a la creation du conteneur : en saisir une
    # nouvelle remplace la session existante au lieu de la relancer avec l'ancienne.
    if saisis and rec and rec.get('mode') == 'self':
        close_self_bastion(username)
        rec = None

    # 1 par user : si j'ai deja un navigateur self-service VIVANT, je le relance
    # -- MEME sur une autre adresse que celle demandee. Le conteneur a tous les
    # sites bastion du catalogue en favoris (_favoris_navigateur, poses a la
    # creation), mais on n'attend plus que l'utilisateur les retrouve lui-meme :
    # si la cible differe de la derniere connue, on fait NAVIGUER la session
    # vivante avant de renvoyer l'URL (process singleton Chromium -> nouvel
    # onglet dans la fenetre existante, verifie manuellement sur bastion-eph-*).
    # Avant 2026-08-13 : un 409 bloquait ce cas avec un message cassé (affichait
    # le login au lieu du nom de la cible) ; puis un simple reuse sans navigate
    # rouvrait la session SANS changer de page (aucune retour visible pour
    # l'utilisateur, qui restait sur l'ancien contenu).
    if rec and rec.get('mode') == 'self':
        if live is not None and rec['cname'] in live:
            if (rec.get('url') or cible) != cible:
                nav = _broker('POST', '/sessions/' + rec['cname'] + '/navigate', json={'url': cible})
                if nav is not None and nav[0] < 400:
                    db.bastion_assignment_upsert(username=username, cname=rec['cname'], port=rec['port'],
                                                 host=rec.get('host') or '', url=cible, name=rec['name'] or name,
                                                 variant=rec.get('variant') or 'chromium', mode='self')
                else:
                    logger.warning(f"Bastion self-launch: navigate echoue user={username} "
                                   f"cname={rec['cname']} (variant={rec.get('variant')}) -> reuse simple")
            ok, url, status = _launch_kiosk(username, rec['port'], rec['name'] or name)
            if not ok:
                return jsonify({'error': url}), status
            logger.info(f"Bastion self-launch (reuse): user={username} cname={rec['cname']}")
            return jsonify({'success': True, 'url': url, 'reused': True})
        # conteneur disparu -> on purge le carnet avant d'en recreer un.
        db.bastion_assignment_delete(rec['cname'])

    # Le partage de l'utilisateur doit exister AVANT le demarrage : le broker
    # bind-monte /data/guacamole/drive/<user> dans le kiosque, et il ne peut pas le
    # creer lui-meme (son /data est en lecture seule, et il ne voit ce dossier qu'a
    # travers un partage CIFS ou root n'a aucun droit). Sans partage, le lancement
    # echouait sur un « permission denied » illisible (cas gilliotg, 2026-08-10).
    # Echec EXPLICITE : un navigateur sans partage perd tous les telechargements.
    ok, detail = provision_drive(username)
    if not ok:
        logger.error("bastion self-launch: partage indisponible pour %s : %s", username, detail)
        return jsonify({'error': 'Votre espace de fichiers n\'a pas pu etre prepare',
                        'code': 'drive_unavailable', 'detail': str(detail)}), 502

    variant = BASTION_SELFSERVICE_VARIANT if BASTION_SELFSERVICE_VARIANT in ('firefox', 'chromium') else 'chromium'
    allowed = saisis or _liste_domaines(BASTION_SELFSERVICE_ALLOWED_DOMAINS)

    favoris = _favoris_navigateur(groups)
    res = _broker('POST', '/sessions', json={'user': username, 'url': cible,
                                             'name': name, 'variant': variant,
                                             'allowedDomains': allowed,
                                             'bookmarks': favoris})
    if res is None:
        return jsonify({'error': 'Bastion non configure'}), 503
    code, rbody = res
    if code >= 400:
        # NE PAS tout traduire en « complet » : ca a masque un 403 de l'agent
        # pendant toute une release — l'utilisateur lisait « capacite maximale »
        # alors qu'aucune session ne tournait. Une panne doit se voir.
        detail = rbody.get('error') if isinstance(rbody, dict) else None
        rcode = rbody.get('code') if isinstance(rbody, dict) else None
        # Le cap, c'est l'agent qui le dit explicitement — pas un code HTTP
        # generique : 409 sert aussi aux conflits de nom, et les confondre a
        # affiche « complet » sur une panne, sans session en cours.
        if rcode == 'cap' or code == 429:
            logger.info(f"Bastion self-launch refuse (cap) user={username}: {rbody!r}")
            return jsonify({'error': 'Capacite maximale atteinte, reessayez dans un instant',
                            'full': True}), 503
        logger.error(f"Bastion self-launch: agent a repondu {code} user={username}: {rbody!r}")
        return jsonify({'error': f"Le broker a refuse la creation ({code})"
                                 + (f" : {detail}" if detail else ''),
                        'code': 'broker_error'}), 502
    cname, port = _parse_cname_port(rbody)
    if not cname or port is None:
        logger.error(f"bastion self-launch: reponse agent illisible rbody={rbody!r}")
        return jsonify({'error': 'Reponse agent illisible'}), 502

    host = urlsplit(BASTION_BROKER_URL).hostname or ''
    db.bastion_assignment_upsert(username=username, cname=cname, port=port, host=host,
                                 url=BASTION_SELFSERVICE_URL, name=name, variant=variant,
                                 mode='self')
    ok, url, status = _launch_kiosk(username, port, name)
    if not ok:
        return jsonify({'error': url}), status
    logger.info(f"Bastion self-launch (new): user={username} cname={cname} port={port}")
    return jsonify({'success': True, 'url': url})


def close_self_bastion(username):
    """Detruit le navigateur jetable SELF de `username` (conteneur + carnet).
    Best-effort, sans lever : reutilise par self-close ET par la deconnexion.
    Ne touche jamais une affectation ADMIN. Retourne le cname ferme, ou None.

    SECURITE : sur un poste PARTAGE, un conteneur qui survit a la deconnexion
    laisse le suivant retomber sur la session du precedent (l'intranet ou il est
    reste connecte). Le fermer a la deconnexion coupe cette usurpation."""
    try:
        rec = db.bastion_assignment_for_user(username)
    except Exception:
        return None
    if not rec or rec.get('mode') != 'self':
        return None
    try:
        _broker('DELETE', '/sessions/' + rec['cname'])
    except Exception:
        logger.warning("close_self_bastion: broker injoignable pour %s", username, exc_info=True)
    try:
        db.bastion_assignment_delete(rec['cname'])
    except Exception:
        pass
    logger.info("Bastion ferme: user=%s cname=%s", username, rec['cname'])
    return rec['cname']


@bastion_bp.route('/api/applications/bastion/self-close', methods=['POST'])
@verify_user_header
def bastion_self_close():
    """USER : ferme MON navigateur self-service (detruit le conteneur + carnet).
    Ne touche jamais une affectation admin."""
    cname = close_self_bastion(request.username)
    return jsonify({'success': True, 'closed': cname is not None})


@bastion_bp.route('/api/applications/bastion/self-stats', methods=['GET'])
@verify_user_header
def bastion_self_stats():
    """USER : etat pour le bouton portail — mon navigateur (vivant ?) + total
    global (pour afficher « complet »)."""
    username = request.username
    rec = db.bastion_assignment_for_user(username)
    mine = rec['cname'] if rec and rec.get('mode') == 'self' else None
    live = _broker_live_cnames()
    return jsonify({
        'enabled': BASTION_SELFSERVICE_ENABLED,
        'mine': mine,
        'mine_alive': bool(mine and live is not None and mine in live),
        'total': (len(live) if live is not None else None),
    })
