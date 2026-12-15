"""
Module RDWeb - Synchronisation des RemoteApp depuis Microsoft RD Web Access
Interroge le feed RDWeb pour recuperer les applications publiees par utilisateur
et les synchronise comme connexions Guacamole dans le dossier personnel du user.
"""

import os
import re
import time
import logging
import urllib.parse

import requests as http_requests
from flask import Blueprint, request, jsonify

import credential_store as store
# La synchro RDWeb ecrit dans les tables guacamole_* : elle DOIT passer par la
# connexion GUACAMOLE (source externe), pas par la base portail (defaut).
from db import get_guacamole_connection

logger = logging.getLogger(__name__)

rdweb_bp = Blueprint('rdweb', __name__)

# ============================================
# CONFIGURATION
# ============================================

RDWEB_URL = os.environ.get('RDWEB_URL', '')  # Ex: https://10.10.2.10
RDWEB_DOMAIN = os.environ.get('RDWEB_DOMAIN', '')  # Ex: EXAMPLE (NetBIOS)
RDWEB_GATEWAY_HOST = os.environ.get('RDWEB_GATEWAY_HOST', '')  # Override interne
# Broker de la ferme RDS : hote vise par les connexions RDP. DEFINITION
# PROPRE, jamais derivee de la gateway — les deux portent la meme valeur
# aujourd'hui, c'est un fait d'infrastructure, pas une regle.
RDWEB_BROKER_HOST = os.environ.get('RDWEB_BROKER_HOST', '')
RDWEB_GATEWAY_PORT = os.environ.get('RDWEB_GATEWAY_PORT', '443')
RDWEB_CLIENT_NAME = os.environ.get('RDWEB_CLIENT_NAME', 'GUAC83')
# Domaine DNS du realm Kerberos (ex: example.lan), pour former le login UPN
# user@realm requis par le kinit. Distinct du NetBIOS RDWEB_DOMAIN (EXAMPLE).
RDWEB_REALM_DNS = os.environ.get('RDWEB_REALM_DNS', '')

# Modes d'authentification RDP supportes (aligne sur la connexion 164 qui marche).
AUTH_MODE_KERBEROS = 'kerberos'
AUTH_MODE_NTLM = 'ntlm'
AUTH_MODES = (AUTH_MODE_KERBEROS, AUTH_MODE_NTLM)


def bare_login(login):
    """Login nu depuis un UPN (user@realm) ou DOMAINE\\user."""
    s = (login or '').strip()
    if '\\' in s:
        s = s.split('\\', 1)[1]
    if '@' in s:
        s = s.split('@', 1)[0]
    return s


def guac_auth_params(mode, login, gateway=False):
    """Params Guacamole d'authentification selon le mode (source unique, utilisee
    par la materialisation ET l'endpoint de bascule) :
      - kerberos (defaut) : security=nla + login UPN (user@RDWEB_REALM_DNS),
        domaine vide (le UPN porte le domaine). Requiert un hote realm-mappe.
      - ntlm : security=rdp FORCE + login nu + domaine NetBIOS (RDWEB_DOMAIN).
        Pour cibles/comptes non-Kerberos (pas d'exigence realm/UPN).
    gateway=True -> renvoie les cles gateway-* (sans 'security')."""
    bare = bare_login(login)
    pfx = 'gateway-' if gateway else ''
    p = {}
    if mode == AUTH_MODE_NTLM:
        p[pfx + 'username'] = bare
        if RDWEB_DOMAIN:
            p[pfx + 'domain'] = RDWEB_DOMAIN
        if not gateway:
            p['security'] = 'rdp'
    else:  # kerberos
        p[pfx + 'username'] = ('%s@%s' % (bare, RDWEB_REALM_DNS)) if RDWEB_REALM_DNS else bare
        p[pfx + 'domain'] = ''  # UPN porte le domaine
        if not gateway:
            p['security'] = 'nla'
    return p


# ---------------------------------------------------------------------------
# Modele minimal : 3 types de session RDP, un bloc de confort CONSTANT
# ---------------------------------------------------------------------------
#
# Une connexion RDP se decrit avec tres peu de variables ; tout le reste est
# constant. Le drift historique venait de parametres de confort DERIVES de
# chaque .rdp (presse-papiers, imprimante, lecteur, audio) : deux applis de la
# meme ferme finissaient avec des parametres differents. On fige ce bloc.
#
#   Type 1  RDP hote seul (cas d'espece) : hostname. Direct 3389, pas de gateway.
#   Type 2  Ferme RDS, session bureau     : via la RD Gateway. Rien de plus.
#   Type 3  Ferme RDS, RemoteApp          : via la RD Gateway + le TRIO qui seul
#                                           varie d'une appli a l'autre :
#                                           remote-app, remote-app-args,
#                                           load-balance-info (cookie tsv).
#
# L'authentification (Kerberos/nla ou NTLM/rdp) n'est pas un parametre du
# modele : elle est choisie a la COPIE (guac_auth_params). Les secrets ne sont
# jamais bakes : injectes au lancement.

#: Bloc identique pour TOUTES les connexions RDP. Seul point de verite du confort.
#: Cale sur une connexion reelle de la collection example (RDS.example.lan),
#: allege : pas d'audio, pas de fioriture graphique (papier peint/theme/animations
#: laisses OFF par defaut Guacamole), lecteur Guacamole standardise.
RDP_COMMON = {
    'port': '3389',
    'cert-tofu': 'true',
    # cert RDS = wildcard *.example.com, acces par le nom .lan -> mismatch permanent,
    # on accepte le cert cible.
    'ignore-cert': 'true',
    'server-layout': 'fr-fr-azerty',
    'timezone': 'Europe/Paris',
    'resize-method': 'reconnect',
    'client-name': RDWEB_CLIENT_NAME,
    # Lecteur Guacamole STANDARDISE, isole par utilisateur, toujours actif.
    'enable-drive': 'true',
    'drive-name': 'Guacamole',
    'drive-path': '/drive/${GUAC_USERNAME}',
    'create-drive-path': 'true',
    # Presse-papiers et impression : constants. Pas d'audio pour le moment.
    'normalize-clipboard': 'preserve',
    'enable-printing': 'true',
    # AUDIO DESACTIVE des deux cotes : `disable-audio` coupe le son SORTANT (il
    # etait absent, donc le son passait — defaut Guacamole), `enable-audio-input`
    # coupe le micro.
    'disable-audio': 'true',
    # Micro DESACTIVE, et pose EXPLICITEMENT. Il figure dans _DRIFT_PARAMS de la
    # synchro RDWeb : absent du modele, il valait '' cote re-mappe alors que 92
    # connexions le portaient a 'true' en base — la comparaison echouait a chaque
    # passage, pour toutes. La derive etait structurelle, pas une divergence
    # reelle. Une valeur explicite des deux cotes la supprime.
    'enable-audio-input': 'false',
}


def _socle_rdp():
    """Catalogue COMPLET des parametres RDP (doc Guacamole 1.6.0), a vide.

    Guacamole ne stocke que les parametres explicitement renseignes : un
    parametre laisse par defaut n'a pas de ligne en base, donc il n'apparait pas
    dans l'interface et le nombre de parametres varie d'un modele a l'autre
    (constate : 17 a 27 selon le template). En partant du catalogue, TOUT modele
    RemoteApp porte les memes 80 parametres : ceux qu'on renseigne, et les autres
    visibles et vides. Vide = non renseigne pour Guacamole, le comportement est
    inchange."""
    import guac_params
    return guac_params.socle('rdp')


def _farm_gateway(gateway_host):
    """RD Gateway pour atteindre la ferme : hote + port UNIQUEMENT. Aucune
    identite (ni login ni mot de passe) : posee a la copie, injectee au lancement."""
    p = {}
    if gateway_host:
        p['gateway-hostname'] = gateway_host
        p['gateway-port'] = RDWEB_GATEWAY_PORT
    return p


def build_remoteapp_template(remote_app, remote_app_args, load_balance_info,
                             hostname, gateway_host=None):
    """Type 3 — RemoteApp sur ferme RDS via la gateway. Modele SOURCE : ni login,
    ni mot de passe, ni mode d'auth (poses a la COPIE, secret injecte au
    lancement). TOUTES les applis partagent RDP_COMMON + la gateway ; seuls
    varient l'application, son argument et le cookie de repartition."""
    guac = _socle_rdp()
    guac.update(RDP_COMMON)
    guac['hostname'] = hostname
    guac.update(_farm_gateway(RDWEB_GATEWAY_HOST if gateway_host is None else gateway_host))
    if remote_app:
        guac['remote-app'] = remote_app
    if remote_app_args:
        guac['remote-app-args'] = remote_app_args
    if load_balance_info:
        guac['load-balance-info'] = load_balance_info
    return guac


def build_rds_session_template(hostname, gateway_host=None):
    """Type 2 — session bureau complet sur ferme RDS via la gateway. Comme la
    RemoteApp, sans application publiee. Modele SOURCE, sans identite."""
    guac = _socle_rdp()
    guac.update(RDP_COMMON)
    guac['hostname'] = hostname
    guac.update(_farm_gateway(RDWEB_GATEWAY_HOST if gateway_host is None else gateway_host))
    return guac


#: Blocs communs SSH / VNC. Volontairement MINIMAUX : hors du RDP il n'y a pas
#: d'equivalent au confort standardise d'une ferme RDS, et remplir a l'aveugle
#: figerait des choix que personne n'a faits. Le port est le seul reglage sans
#: ambiguite ; tout le reste du catalogue est pose vide, donc VISIBLE, et se
#: choisit dans la liste au moment de regler le modele.
SSH_COMMON = {'port': '22'}
VNC_COMMON = {'port': '5900'}


def build_ssh_template(hostname, port=None):
    """Modele SSH. Comme les modeles RDP : ni login, ni mot de passe, ni cle
    (poses a la COPIE, secret injecte au lancement). Porte le catalogue SSH
    complet (43 parametres), dont 41 vides et visibles."""
    import guac_params
    guac = guac_params.socle('ssh')
    guac.update(SSH_COMMON)
    guac['hostname'] = hostname
    if port:
        guac['port'] = str(port)
    return guac


def build_vnc_template(hostname, port=None):
    """Modele VNC. Meme regle : aucune identite dans le modele, catalogue VNC
    complet (46 parametres)."""
    import guac_params
    guac = guac_params.socle('vnc')
    guac.update(VNC_COMMON)
    guac['hostname'] = hostname
    if port:
        guac['port'] = str(port)
    return guac


def build_direct_template(hostname):
    """Type 1 — RDP direct vers un hote seul (cas d'espece), 3389 sans gateway.
    Modele SOURCE, sans identite. En Kerberos, la copie devra viser le FQDN .lan
    (SPN TERMSRV/<hote>) ; en NTLM tout nom convient."""
    guac = _socle_rdp()
    guac.update(RDP_COMMON)
    guac['hostname'] = hostname
    return guac
RDWEB_CACHE_TTL = int(os.environ.get('RDWEB_CACHE_TTL', '300'))  # 5 minutes
RDWEB_LANG = os.environ.get('RDWEB_LANG', 'fr-FR')
RDWEB_SYNC_PREFIX = '[RDWeb] '

# User-Agent navigateur : RDWeb (IIS/ASP.NET) sert un feed/des cookies differents
# pour un UA non-navigateur. On se presente comme un navigateur pour obtenir le
# meme comportement que mstsc/RDWeb client.
RDWEB_USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/124.0 Safari/537.36'
)

# Cache en memoire {username: {'apps': [...], 'fetched_at': float}}
_rdweb_cache = {}


# ============================================
# PARSING RDWeb
# ============================================

def _extract_hidden_fields(html):
    """Extrait les <input type=hidden name=.. value=..> d'une page ASP.NET.
    Tolere l'ordre des attributs (name avant/apres value, type apres name)."""
    fields = {}
    for tag in re.findall(r'<input\b[^>]*type=["\']?hidden["\']?[^>]*>', html, re.IGNORECASE):
        name_m = re.search(r'\bname=["\']([^"\']+)["\']', tag, re.IGNORECASE)
        value_m = re.search(r'\bvalue=["\']([^"\']*)["\']', tag, re.IGNORECASE)
        if name_m:
            fields[name_m.group(1)] = value_m.group(1) if value_m else ''
    return fields


def rdweb_login(session, ad_login, ad_password):
    """Login sur RDWeb via le formulaire ASP.NET.

    Procedure conforme RDWeb : GET login.aspx (cookies + champs caches), PUIS
    POST le meme URL avec ces champs caches + identifiants. UA navigateur.
    Verifie l'auth via GET Default.aspx (si rebond sur login.aspx => echec).
    Retourne True si le login reussit, False sinon. Idempotent pour les appels
    existants (signature inchangee)."""
    login_url = f"{RDWEB_URL}/RDWeb/Pages/{RDWEB_LANG}/login.aspx"
    default_url = f"{RDWEB_URL}/RDWeb/Pages/{RDWEB_LANG}/Default.aspx"

    domain_user = f"{RDWEB_DOMAIN}\\{ad_login}" if RDWEB_DOMAIN else ad_login

    headers = {'User-Agent': RDWEB_USER_AGENT}

    # 1. GET login.aspx : recupere les cookies de session + champs caches
    #    (__VIEWSTATE, __EVENTVALIDATION, WorkSpaceID, etc.).
    get_resp = session.get(login_url, headers=headers, verify=False, timeout=15)
    form = _extract_hidden_fields(get_resp.text) if get_resp.status_code == 200 else {}

    # 2. POST avec les champs caches + identifiants.
    data = dict(form)
    data.update({
        'DomainUserName': domain_user,
        'UserPass': ad_password,
        'MachineType': 'private',
        'isUtf8': '1',
        'flags': '0',
    })
    resp = session.post(
        login_url,
        data=data,
        headers=headers,
        verify=False,
        allow_redirects=True,
        timeout=15,
    )

    if resp.status_code != 200:
        return False
    # Page d'erreur explicite sur login.aspx => echec immediat.
    if 'login.aspx' in resp.url and (
            'ctl00_TSWAError' in resp.text or 'incorrects' in resp.text.lower()):
        return False

    # 3. Verification : GET Default.aspx ne doit PAS rebondir sur login.aspx.
    check = session.get(default_url, headers=headers, verify=False,
                        allow_redirects=True, timeout=15)
    if check.status_code != 200:
        return False
    return 'login.aspx' not in check.url


def fetch_rdweb_apps(session):
    """Recupere la liste des apps publiees depuis RDWeb.
    Retourne une liste de dicts {title, rdp_url, icon_url}."""
    apps_url = f"{RDWEB_URL}/RDWeb/Pages/{RDWEB_LANG}/default.aspx"
    resp = session.get(apps_url, verify=False, timeout=15)

    if resp.status_code != 200:
        logger.error(f"RDWeb default.aspx retourne HTTP {resp.status_code}")
        return []

    html = resp.text
    apps = []
    seen_titles = set()

    # Extraire les blocs RemoteApp complets du XML RDWeb
    # Structure: Title="..." ... Type="RemoteApp" ... URL="...rdp"
    # Les attributs sont separes par des newlines et espaces
    blocks = re.findall(
        r'Title="([^"]+)"[^>]*?Type="RemoteApp".*?URL="([^"]*\.rdp)"',
        html, re.DOTALL
    )

    for title, rdp_url in blocks:
        if title in seen_titles:
            continue
        seen_titles.add(title)

        # Chercher l'icone 32x32 associee
        icon_match = re.search(
            rf'Title="{re.escape(title)}".*?FileURL="([^"]*_32x32\.png)"',
            html, re.DOTALL
        )
        apps.append({
            'title': title,
            'rdp_url': rdp_url,
            'icon_url': icon_match.group(1) if icon_match else None,
            'type': 'RemoteApp',
        })

    logger.info(f"RDWeb: {len(apps)} applications trouvees")
    return apps


def _parse_apps_from_html(html, folder):
    """Extrait les RemoteApp d'une page Default.aspx (racine ou sous-dossier).
    Retourne [{title, rdp_url, folder, icon_url}]. `folder` = '/' pour la racine."""
    apps = []
    seen_titles = set()
    blocks = re.findall(
        r'Title="([^"]+)"[^>]*?Type="RemoteApp".*?URL="([^"]*\.rdp)"',
        html, re.DOTALL
    )
    for title, rdp_url in blocks:
        if title in seen_titles:
            continue
        seen_titles.add(title)
        icon_match = re.search(
            rf'Title="{re.escape(title)}".*?FileURL="([^"]*_32x32\.png)"',
            html, re.DOTALL
        )
        apps.append({
            'title': title,
            'rdp_url': rdp_url,
            'folder': folder,
            'icon_url': icon_match.group(1) if icon_match else None,
        })
    return apps


def fetch_rdweb_apps_all_folders(session):
    """Enumere TOUTES les RemoteApp publiees : racine + chaque sous-dossier.

    La racine (Default.aspx) liste les sous-dossiers via des balises
    `<Folder Name="/Microsoft Office" />`. On lit la racine puis on parcourt
    chaque `Default.aspx/<dossier urlencode>`. Retourne une liste
    [{title, rdp_url, folder, icon_url}] (folder = '/' pour la racine).

    Leve http_requests.RequestException si RDWeb est injoignable (pas de
    fallback : l'appelant traduit en 502)."""
    base = f"{RDWEB_URL}/RDWeb/Pages/{RDWEB_LANG}/Default.aspx"
    headers = {'User-Agent': RDWEB_USER_AGENT}

    root_resp = session.get(base, headers=headers, verify=False, timeout=15)
    if root_resp.status_code != 200:
        logger.error(f"RDWeb Default.aspx retourne HTTP {root_resp.status_code}")
        return []
    root_html = root_resp.text

    apps = _parse_apps_from_html(root_html, '/')

    # Extraire les sous-dossiers : <Folder Name="/Microsoft Office" />
    folders = []
    for fname in re.findall(r'<Folder\b[^>]*\bName="([^"]+)"', root_html):
        fname = fname.strip()
        if fname and fname != '/' and fname not in folders:
            folders.append(fname)

    for folder in folders:
        # RDWeb attend le chemin du dossier (avec son '/' de tete) urlencode,
        # accole a Default.aspx (ex: Default.aspx/Microsoft%20Office).
        folder_url = f"{base}{urllib.parse.quote(folder)}"
        try:
            fresp = session.get(folder_url, headers=headers, verify=False, timeout=15)
        except http_requests.RequestException:
            raise
        if fresp.status_code != 200:
            logger.warning(f"RDWeb dossier '{folder}' HTTP {fresp.status_code}")
            continue
        apps.extend(_parse_apps_from_html(fresp.text, folder))

    logger.info(f"RDWeb: {len(apps)} RemoteApp sur {len(folders) + 1} dossier(s)")
    return apps


def download_rdp_file(session, rdp_url):
    """Telecharge et parse un fichier .rdp depuis RDWeb.
    Retourne un dict des parametres RDP."""
    if not rdp_url.startswith('http'):
        rdp_url = f"{RDWEB_URL}{rdp_url}"

    resp = session.get(rdp_url, verify=False, timeout=15)
    if resp.status_code != 200:
        logger.warning(f"Impossible de telecharger {rdp_url}: HTTP {resp.status_code}")
        return {}

    return parse_rdp_content(resp.text)


def parse_rdp_content(content):
    """Parse le contenu d'un fichier .rdp.
    Format: key:type:value (s=string, i=integer)"""
    params = {}
    for line in content.strip().splitlines():
        line = line.strip()
        if not line or line.startswith('#') or line.startswith('signature'):
            continue
        # Ignorer le bloc signature (base64)
        if line.startswith('signscope'):
            continue
        parts = line.split(':', 2)
        if len(parts) >= 3:
            key = parts[0].strip()
            value = parts[2].strip()
            if value:
                params[key] = value
    return params


def map_rdp_to_guac_params(rdp_params, ad_login=None, ad_password=None):
    """Convertit un .rdp RDWeb en TEMPLATE RemoteApp (type 3), identite-libre.

    Ne retient du .rdp que ce qui distingue une appli d'une autre : l'hote (le
    broker, constant sur une ferme), la gateway, et le trio application /
    argument / cookie de repartition. Tout le reste vient de RDP_COMMON — fin du
    drift de parametres entre applis. Aucun login ni mot de passe n'est bake :
    ad_login/ad_password ne servent qu'a se connecter a RDWeb, pas au template.
    L'identite et le mode d'auth sont poses a la COPIE.

    DISSOCIATION. Le .rdp est une OBSERVATION de ce que RDWeb publie ; il ne
    definit pas le modele. Deux natures, deux sources, aucune substitution :

      - de l'INVENTAIRE, la topologie : le broker (RDWEB_BROKER_HOST) et la
        gateway (RDWEB_GATEWAY_HOST). Le .rdp porte aussi `full address` et
        `gatewayhostname` ; on ne les prend PAS. Auparavant la gateway valait
        `RDWEB_GATEWAY_HOST or rdp_params['gatewayhostname']` : deux sources pour
        une definition, et personne ne savait laquelle avait servi.
      - du .RDP, ce que l'inventaire ne peut pas connaitre : le trio propre a
        chaque application publiee (programme, argument, cookie de repartition).

    Inventaire vide = pas de broker ni de gateway dans le modele. C'est explicite
    et ca se voit, au lieu d'etre rattrape en douce par la valeur du .rdp."""
    return build_remoteapp_template(
        remote_app=rdp_params.get('remoteapplicationprogram', ''),
        remote_app_args=rdp_params.get('remoteapplicationcmdline', ''),
        load_balance_info=rdp_params.get('loadbalanceinfo', ''),
        hostname=RDWEB_BROKER_HOST,
        gateway_host=RDWEB_GATEWAY_HOST,
    )


# ============================================
# SYNC GUACAMOLE
# ============================================

def sync_user_connections(db_conn_func, username, ad_login, ad_password,
                          find_or_create_group_func, grant_read_func,
                          grant_group_read_func):
    """Synchronise les connexions RDWeb dans le dossier utilisateur Guacamole.

    Args:
        db_conn_func: callable qui retourne une connexion DB
        username: nom d'utilisateur Guacamole (OIDC)
        ad_login: login AD pour RDWeb
        ad_password: mot de passe AD (dechiffre)
        find_or_create_group_func: callable(cur, username) -> group_id
        grant_read_func: callable(cur, username, connection_id)
        grant_group_read_func: callable(cur, username, group_id)

    Retourne un dict avec le resultat du sync.
    """
    if not RDWEB_URL:
        return {'error': 'RDWeb non configure (RDWEB_URL manquant)', 'status': 503}

    # 1. Login RDWeb et recuperer les apps
    session = http_requests.Session()
    try:
        if not rdweb_login(session, ad_login, ad_password):
            return {'error': 'Echec authentification RDWeb. Verifiez vos identifiants AD.', 'status': 401}

        rdweb_apps = fetch_rdweb_apps(session)
    except http_requests.RequestException as e:
        logger.error(f"RDWeb inaccessible: {e}")
        return {'error': f'Serveur RDWeb inaccessible: {e}', 'status': 502}
    finally:
        session.close()

    # 2. Telecharger les .rdp et mapper les parametres
    apps_with_params = []
    session = http_requests.Session()
    # Re-login pour les .rdp
    try:
        rdweb_login(session, ad_login, ad_password)
        for app in rdweb_apps:
            rdp_params = download_rdp_file(session, app['rdp_url'])
            if rdp_params:
                # map_rdp produit un TEMPLATE identite-libre. Ce chemin LEGACY
                # materialise une connexion PER-USER : on y reapplique l'identite
                # de l'utilisateur (Kerberos par defaut), comme avant. Le mot de
                # passe reste hors base (injecte au lancement). Le chemin templates
                # (routes/rdweb_sync.py) garde, lui, la version sans identite.
                guac_params = map_rdp_to_guac_params(rdp_params)
                guac_params.update(guac_auth_params(AUTH_MODE_KERBEROS, ad_login))
                if guac_params.get('gateway-hostname'):
                    guac_params.update(guac_auth_params(AUTH_MODE_KERBEROS, ad_login, gateway=True))
                apps_with_params.append({
                    'title': app['title'],
                    'remote_app': guac_params.get('remote-app', ''),
                    'params': guac_params,
                    'rdp_raw': rdp_params,
                })
    except http_requests.RequestException as e:
        logger.error(f"Erreur telechargement .rdp: {e}")
    finally:
        session.close()

    if not apps_with_params:
        return {'apps': [], 'created': 0, 'updated': 0, 'deleted': 0,
                'message': 'Aucune application publiee'}

    # 3. Synchroniser dans Guacamole
    conn = None
    try:
        conn = db_conn_func()
        cur = conn.cursor()

        # Trouver ou creer le dossier utilisateur
        group_id = find_or_create_group_func(cur, username)
        grant_group_read_func(cur, username, group_id)

        # Lister les connexions [RDWeb] existantes dans le dossier
        cur.execute("""
            SELECT c.connection_id, c.connection_name,
                   (SELECT parameter_value FROM guacamole_connection_parameter
                    WHERE connection_id = c.connection_id
                    AND parameter_name = 'remote-app') AS remote_app
            FROM guacamole_connection c
            WHERE c.parent_id = %s
            AND c.connection_name LIKE %s
        """, (group_id, RDWEB_SYNC_PREFIX + '%'))

        existing = {}
        for row in cur.fetchall():
            key = row['remote_app'] or row['connection_name']
            existing[key] = {
                'connection_id': row['connection_id'],
                'connection_name': row['connection_name'],
            }

        created = 0
        updated = 0
        seen_keys = set()
        synced_apps = []

        for app in apps_with_params:
            conn_name = f"{RDWEB_SYNC_PREFIX}{app['title']}"
            remote_app = app['remote_app']
            key = remote_app or conn_name
            seen_keys.add(key)

            if key in existing:
                # Mise a jour : supprimer les anciens params et reinjecter
                cid = existing[key]['connection_id']
                _update_connection_params(cur, cid, app['params'])
                # Renommer si le titre a change
                if existing[key]['connection_name'] != conn_name:
                    cur.execute("""
                        UPDATE guacamole_connection
                        SET connection_name = %s WHERE connection_id = %s
                    """, (conn_name, cid))
                updated += 1
                logger.info(f"RDWeb sync: MAJ '{conn_name}' (id={cid})")
            else:
                # Creation IDEMPOTENTE : une connexion du meme nom peut deja
                # exister sous ce dossier (sync partielle anterieure, ou cle
                # remote_app differente/absente cote `existing`). La contrainte
                # UNIQUE(connection_name, parent_id) ferait planter un INSERT brut
                # ("duplicate key ... connection_name_parent"). ON CONFLICT
                # recupere l'id existant au lieu d'echouer, et on upsert les params.
                cur.execute("""
                    INSERT INTO guacamole_connection
                        (connection_name, protocol, parent_id)
                    VALUES (%s, 'rdp', %s)
                    ON CONFLICT (connection_name, parent_id)
                        DO UPDATE SET protocol = 'rdp'
                    RETURNING connection_id
                """, (conn_name, group_id))
                cid = cur.fetchone()['connection_id']

                # upsert (et non insert brut) : tolere les params deja presents
                # si la connexion existait deja.
                _update_connection_params(cur, cid, app['params'])
                grant_read_func(cur, username, cid)
                created += 1
                logger.info(f"RDWeb sync: CREE/REPRIS '{conn_name}' (id={cid})")

            synced_apps.append({
                'title': app['title'],
                'remote_app': app['remote_app'],
                'connection_id': cid,
            })

        # Supprimer les connexions qui ne sont plus publiees
        deleted = 0
        for key, info in existing.items():
            if key not in seen_keys:
                cid = info['connection_id']
                cur.execute("DELETE FROM guacamole_connection_permission WHERE connection_id = %s", (cid,))
                cur.execute("DELETE FROM guacamole_connection_parameter WHERE connection_id = %s", (cid,))
                cur.execute("DELETE FROM guacamole_connection WHERE connection_id = %s", (cid,))
                deleted += 1
                logger.info(f"RDWeb sync: SUPPRIME '{info['connection_name']}' (id={cid})")

        conn.commit()

        # Mettre a jour le cache
        _rdweb_cache[username] = {
            'apps': synced_apps,
            'fetched_at': time.time(),
        }

        return {
            'apps': synced_apps,
            'created': created,
            'updated': updated,
            'deleted': deleted,
        }

    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"Erreur sync Guacamole: {e}")
        return {'error': f'Erreur sync: {e}', 'status': 500}
    finally:
        if conn:
            conn.close()


def _insert_connection_params(cur, connection_id, params):
    """Insere les parametres d'une connexion Guacamole."""
    for name, value in params.items():
        cur.execute("""
            INSERT INTO guacamole_connection_parameter
                (connection_id, parameter_name, parameter_value)
            VALUES (%s, %s, %s)
        """, (connection_id, name, value))


def _update_connection_params(cur, connection_id, params):
    """Met a jour les parametres d'une connexion (upsert)."""
    for name, value in params.items():
        cur.execute("""
            INSERT INTO guacamole_connection_parameter
                (connection_id, parameter_name, parameter_value)
            VALUES (%s, %s, %s)
            ON CONFLICT (connection_id, parameter_name)
            DO UPDATE SET parameter_value = EXCLUDED.parameter_value
        """, (connection_id, name, value))
    # Purge des params jamais persistes quand ABSENTS du nouveau set :
    #  - password/gateway-password : secrets (injectes au lancement via le token).
    #  - username/gateway-username : un TEMPLATE ne porte pas de login (surtout pas
    #    le compte de service RDWeb, utilise uniquement pour enumerer/telecharger
    #    les .rdp). Le login vient du credential de l'user au lancement/clone. Le
    #    sync per-user, lui, FOURNIT username -> il est conserve (pas dans la purge).
    #    Re-transpose d'un template nettoie ainsi un ancien login (sa-portail-rds) bake.
    for secret in ('password', 'gateway-password', 'username', 'gateway-username'):
        if secret not in params:
            cur.execute(
                "DELETE FROM guacamole_connection_parameter "
                "WHERE connection_id = %s AND parameter_name = %s",
                (connection_id, secret),
            )


# ============================================
# ENDPOINTS FLASK
# ============================================

def register_rdweb_routes(app, verify_user_header,
                          decrypt_password_func, encrypt_password_func,
                          find_or_create_user_group, grant_read_permission,
                          grant_group_read_permission):
    """Enregistre les routes RDWeb sur l'app Flask.
    Recoit les dependances depuis app.py pour eviter les imports circulaires."""

    CREDENTIALS_EXPIRY_HOURS = int(os.environ.get('CREDENTIALS_EXPIRY_HOURS', '8'))

    @app.route('/api/applications/guacamole-web/remoteapps', methods=['GET'])
    @verify_user_header
    def rdweb_list_apps():
        """Liste les applications RDWeb publiees pour l'utilisateur.
        Utilise le cache si disponible, sinon interroge RDWeb."""
        username = request.username

        if not RDWEB_URL:
            return jsonify({'error': 'RDWeb non configure'}), 503

        # Verifier le cache
        cached = _rdweb_cache.get(username)
        if cached and (time.time() - cached['fetched_at']) < RDWEB_CACHE_TTL:
            return jsonify({
                'apps': cached['apps'],
                'cached': True,
                'cache_age': int(time.time() - cached['fetched_at']),
            })

        # Credential AD par defaut (modele v3 : credential_account 'AD principal')
        d_login, d_password = store.get_default_decrypted(username)
        if not d_login:
            return jsonify({
                'error': 'Aucun credential AD stocke. Enregistrez vos identifiants d\'abord.',
                'needs_credentials': True,
            }), 400
        creds = {'ad_login': d_login, 'password': d_password}

        # Interroger RDWeb
        session = http_requests.Session()
        try:
            if not rdweb_login(session, creds['ad_login'], creds['password']):
                return jsonify({'error': 'Echec authentification RDWeb'}), 401

            apps = fetch_rdweb_apps(session)

            # Mettre en cache
            app_list = [{'title': a['title'], 'type': a['type']} for a in apps]
            _rdweb_cache[username] = {
                'apps': app_list,
                'fetched_at': time.time(),
            }

            return jsonify({'apps': app_list, 'cached': False})

        except http_requests.RequestException as e:
            return jsonify({'error': f'Serveur RDWeb inaccessible: {e}'}), 502
        finally:
            session.close()

    @app.route('/api/applications/guacamole-web/remoteapps/sync', methods=['POST'])
    @verify_user_header
    def rdweb_sync():
        """Synchronise les connexions RDWeb dans le dossier Guacamole de l'utilisateur.
        Cree, met a jour ou supprime les connexions selon le feed RDWeb.
        Accepte optionnellement ad_login/password dans le body JSON pour la premiere sync."""
        username = request.username

        # Verifier si des credentials sont fournis dans le body
        data = request.get_json(silent=True) or {}
        body_login = data.get('ad_login', '').strip()
        body_password = data.get('password', '')

        body_had_credentials = bool(body_login and body_password)

        if body_had_credentials:
            # Credentials fournis directement - les utiliser
            creds = {'ad_login': body_login, 'password': body_password}
        else:
            # Credential AD par defaut (modele v3 : credential_account 'AD principal')
            try:
                d_login, d_password = store.get_default_decrypted(username)
            except Exception as e:
                logger.warning(f"Erreur lecture credential par defaut pour RDWeb: {e}")
                d_login, d_password = None, None

            if not d_login:
                return jsonify({
                    'error': 'Aucun credential AD stocke. Enregistrez vos identifiants d\'abord.',
                    'needs_credentials': True,
                }), 400
            creds = {'ad_login': d_login, 'password': d_password}

        result = sync_user_connections(
            db_conn_func=get_guacamole_connection,
            username=username,
            ad_login=creds['ad_login'],
            ad_password=creds['password'],
            find_or_create_group_func=find_or_create_user_group,
            grant_read_func=grant_read_permission,
            grant_group_read_func=grant_group_read_permission,
        )

        status = result.pop('status', 200)
        if 'error' in result:
            return jsonify(result), status

        # Credentials fournis au body + sync reussie : persister comme credential
        # AD par defaut (modele v3) et lier les connexions lisibles (dont les
        # nouvelles RDWeb) pour qu'elles apparaissent "Pret" cote front.
        if body_had_credentials and result.get('apps'):
            try:
                store.save_default(username, body_login, body_password)
                store.apply_default_to_all(username)
            except Exception as e:
                logger.warning(f"Erreur persistance credential par defaut apres sync: {e}")

        return jsonify(result)

    @app.route('/api/applications/guacamole-web/remoteapps/cache', methods=['DELETE'])
    @verify_user_header
    def rdweb_clear_cache():
        """Vide le cache RDWeb pour l'utilisateur."""
        username = request.username
        if username in _rdweb_cache:
            del _rdweb_cache[username]
        return jsonify({'success': True, 'message': 'Cache vide'})


