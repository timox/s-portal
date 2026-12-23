#!/usr/bin/env python3
"""Configuration centrale de credentials-api.

Toute la lecture d'os.environ + constantes derivees vit ici. Importer ce module
charge la config et applique la verification des secrets obligatoires
(sys.exit(1) si ENCRYPTION_KEY/DB_PASS absents), exactement comme l'ancien
app.py au niveau module.
"""

import os
import sys
import hashlib
import logging

logger = logging.getLogger(__name__)

# Base PORTAIL — donnees PROPRES du portail (settings, credentials v3, ownership,
# scan-log). C'est la connexion PAR DEFAUT de credentials-api : get_db_connection()
# sans argument tape ici. Instance dediee (sportal-postgres), decouplee de Guacamole.
DB_HOST = os.environ.get('DB_HOST', 'sportal-postgres')
DB_PORT = os.environ.get('DB_PORT', '5432')
DB_NAME = os.environ.get('DB_NAME', 'sportal_portal')
DB_USER = os.environ.get('DB_USER', 'sportal')
DB_PASS = os.environ.get('DB_PASS')

# Source GUACAMOLE — base d'une app EXTERNE au portail (tables guacamole_*). Ce
# n'est PAS la base du portail : on y accede comme a une SOURCE explicite via
# get_guacamole_connection() / get_all_db_sources(), jamais via le defaut.
# Source Guacamole visee quand une requete n'en precise pas. Vient de
# l'INVENTAIRE (sportal_guacamole_default_source) : le nom de l'instance par
# defaut est une decision d'exploitation, pas une constante de code.
GUACAMOLE_DEFAULT_SOURCE = os.environ.get('GUACAMOLE_DEFAULT_SOURCE', 'local')
GUACAMOLE_DB_HOST = os.environ.get('GUACAMOLE_DB_HOST', 'guacamole-postgres')
GUACAMOLE_DB_PORT = os.environ.get('GUACAMOLE_DB_PORT', '5432')
GUACAMOLE_DB_NAME = os.environ.get('GUACAMOLE_DB_NAME', 'guacamole_db')
GUACAMOLE_DB_USER = os.environ.get('GUACAMOLE_DB_USER', 'guacamole_user')
GUACAMOLE_DB_PASS = os.environ.get('GUACAMOLE_DB_PASSWORD')
GUACAMOLE_DB_INFO = {
    'host': GUACAMOLE_DB_HOST, 'port': GUACAMOLE_DB_PORT, 'dbname': GUACAMOLE_DB_NAME,
    'user': GUACAMOLE_DB_USER, 'password': GUACAMOLE_DB_PASS,
} if GUACAMOLE_DB_PASS else None

# Bases de donnees Guacamole supplementaires
# Format: name:host:port:dbname:user:password[,name2:host2:port2:db2:user2:pass2]
GUACAMOLE_EXTRA_DBS_RAW = os.environ.get('GUACAMOLE_EXTRA_DBS', '')


def parse_extra_dbs(raw):
    """Parse GUACAMOLE_EXTRA_DBS en liste de dicts {name, host, port, dbname, user, password}"""
    dbs = []
    if not raw or not raw.strip():
        return dbs
    for entry in raw.split(','):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split(':')
        if len(parts) != 6:
            logger.warning(f"GUACAMOLE_EXTRA_DBS: entree invalide (attendu 6 champs) : {entry}")
            continue
        dbs.append({
            'name': parts[0],
            'host': parts[1],
            'port': parts[2],
            'dbname': parts[3],
            'user': parts[4],
            'password': parts[5],
        })
    return dbs


EXTRA_DBS = parse_extra_dbs(GUACAMOLE_EXTRA_DBS_RAW)
if EXTRA_DBS:
    logger.info(f"Bases Guacamole supplementaires configurees: {[db['name'] for db in EXTRA_DBS]}")

# Cle de chiffrement (32 bytes pour AES-256)
_ENCRYPTION_KEY_STR = os.environ.get('ENCRYPTION_KEY')

# Vérification au démarrage : refuser de démarrer avec des secrets manquants
_missing = [name for name, val in [('DB_PASS', DB_PASS), ('GUACAMOLE_DB_PASSWORD', GUACAMOLE_DB_PASS), ('ENCRYPTION_KEY', _ENCRYPTION_KEY_STR)] if not val]
if _missing:
    logger.error(f"Variables d'environnement obligatoires manquantes : {', '.join(_missing)}")
    logger.error("Définissez ces variables dans .env et relancez via deploy.sh")
    sys.exit(1)

# KDF scrypt (memory-hard) au lieu d'un SHA-256 simple. NB: change la cle derivee
# -> les mots de passe deja chiffres deviennent illisibles (resaisie assumee).
ENCRYPTION_KEY = hashlib.scrypt(
    _ENCRYPTION_KEY_STR.encode(),
    salt=b'sportal-credentials-v1', n=2**14, r=8, p=1, dklen=32,
)

# Duree de validite des credentials (heures) — fallback si table
# sportal_settings absente ou clé credential_ttl_hours non posée.
# La valeur effective est lue via get_effective_ttl_hours() qui
# privilegie la valeur DB editable par l'admin.
CREDENTIALS_EXPIRY_HOURS = int(os.environ.get('CREDENTIALS_EXPIRY_HOURS', '8'))


# Bornes validation TTL admin
TTL_MIN_HOURS = 1
TTL_MAX_HOURS = 8760  # 1 an

# Configuration Keycloak pour API clients
KEYCLOAK_URL = os.environ.get('KEYCLOAK_URL', '')  # Ex: https://kc.example.com
KEYCLOAK_AUTH_REALM = os.environ.get('KEYCLOAK_AUTH_REALM', 'master')  # Realm pour auth service account
KEYCLOAK_REALMS = [r.strip() for r in os.environ.get('KEYCLOAK_REALMS', 'oidc').split(',') if r.strip()]  # Realms a interroger
KEYCLOAK_SERVICE_CLIENT_ID = os.environ.get('KEYCLOAK_SERVICE_CLIENT_ID', 'portal-api')
KEYCLOAK_SERVICE_CLIENT_SECRET = os.environ.get('KEYCLOAK_SERVICE_CLIENT_SECRET', '')

# Bastion ephemere (navigateur jetable xrdp) — broker sur la VM Guacamole.
# credentials-api delegue spawn/destroy/list au broker (agent privilegie) via
# une API HTTP authentifiee par token partage ; il ne touche jamais Docker.
# URL de l'agent .86 (capability bastion, ex: http://10.0.1.86:9099). Auth =
# allowlist IP cote agent (plus de token).
BASTION_BROKER_URL = os.environ.get('BASTION_BROKER_URL', '')

# Agent unifie de la VM OpenBao (capability `acme`) — emission de certs Let's
# Encrypt par sous-domaine (DNS-01 automatise). Meme mecanique que
# BASTION_BROKER_URL : auth = allowlist IP cote agent, pas de token.
ACME_AGENT_URL = os.environ.get('ACME_AGENT_URL', '')
# Agent de la VM Filestash : revocation des sessions Filestash dans la cascade de deconnexion.
FILESTASH_AGENT_URL = os.environ.get('FILESTASH_AGENT_URL', '').rstrip('/')
# Filestash est servi sous ce prefixe (FILESTASH_BASE) ; son cookie de session vit sous <prefixe>/api/
# et dure autant que general.cookie_timeout. Valeurs de l'inventaire (rendues dans le .env).
FILESTASH_BASE_PATH = '/' + os.environ.get('FILESTASH_BASE_PATH', '/filestash').strip('/')
FILESTASH_COOKIE_MINUTES = int(os.environ.get('FILESTASH_COOKIE_MINUTES', '30'))

# Compte ACME (email) qui emet les certs Let's Encrypt par sous-domaine.
# Affichage seul (page admin Certificats) : configure dans l'inventaire
# (sportal_agent_acme_email), jamais saisi/modifie depuis l'UI -- une seule
# valeur pour tout le portail (propriete du compte ACME, pas du certificat).
ACME_EMAIL = os.environ.get('ACME_EMAIL', '')

# Seuils de l'inventaire des certificats (jours restants). Lus dans
# l'inventaire Ansible ; vide => la route d'inventaire répond 503, sans valeur
# de remplacement.
CERT_THRESHOLDS = {k: os.environ.get('CERT_%s_DAYS' % k.split('_')[0].upper(), '')
                   for k in ('info_days', 'plan_days', 'critical_days')}

# Guacamole DEDIE au bastion (VM .90, contexte web /ephnav, json-auth-only : PAS
# de base JDBC). Le launch POSTe le token json-auth a l'endpoint interne puis
# redirige le navigateur vers la base PUBLIQUE. Pas de fallback silencieux : si
# ces URLs sont vides, le launch renvoie 503 explicite (dependance non configuree).
#   - TOKEN_URL : endpoint INTERNE ou POSTER le token (ex http://10.0.1.90:8080)
#   - PUBLIC_URL : base PUBLIQUE de redirection navigateur (ex https://portail.example.com/ephnav)
BASTION_GUAC_TOKEN_URL = os.environ.get('BASTION_GUAC_TOKEN_URL', '')
BASTION_GUAC_PUBLIC_URL = os.environ.get('BASTION_GUAC_PUBLIC_URL', '')

# --- Bastion SELF-SERVICE (un navigateur par user, cree a la demande) ----------
# Distinct du chemin ADMIN (affectation manuelle, INCHANGE). Quand active, un user
# peut creer/relancer SON navigateur (idempotent : un seul par user) depuis le
# portail, sans admin. Le cap global reste celui de l'agent (.90). Le menage TTL
# ferme les navigateurs self-service inactifs pour liberer la place.
BASTION_SELFSERVICE_ENABLED = os.environ.get('BASTION_SELFSERVICE_ENABLED', 'false').lower() == 'true'
# URL ouverte par le navigateur self-service (le site interne a proteger).
BASTION_SELFSERVICE_URL = os.environ.get('BASTION_SELFSERVICE_URL', '')
# Variant d'image : 'chromium' (defaut, --disable-gpu, sans 3D) ou 'firefox'.
BASTION_SELFSERVICE_VARIANT = os.environ.get('BASTION_SELFSERVICE_VARIANT', 'chromium')
# Filtre de navigation (JSON array) applique a la creation. Vide = defaut de l'image.
BASTION_SELFSERVICE_ALLOWED_DOMAINS = os.environ.get('BASTION_SELFSERVICE_ALLOWED_DOMAINS', '')
# Plafond de la liste blanche saisie au lancement par un admin/correspondant
# (JSON array de domaines nus : chacun couvre aussi ses sous-domaines).
BASTION_SELFSERVICE_CUSTOM_DOMAINS = os.environ.get('BASTION_SELFSERVICE_CUSTOM_DOMAINS', '')
# Groupe Keycloak autorise a se creer un navigateur (vide = tout utilisateur authentifie).
BASTION_SELFSERVICE_GROUP = os.environ.get('BASTION_SELFSERVICE_GROUP', '')
# Menage : ferme un navigateur self-service plus vieux que TTL minutes (0 = jamais).
try:
    BASTION_SELFSERVICE_TTL_MINUTES = int(os.environ.get('BASTION_SELFSERVICE_TTL_MINUTES', '30'))
except (TypeError, ValueError):
    BASTION_SELFSERVICE_TTL_MINUTES = 30
# Periode du reaper (secondes). Le reaper reconcilie carnet<->conteneurs vivants
# et applique le TTL. 0 = reaper desactive.
try:
    BASTION_REAPER_INTERVAL_SECONDS = int(os.environ.get('BASTION_REAPER_INTERVAL_SECONDS', '60'))
except (TypeError, ValueError):
    BASTION_REAPER_INTERVAL_SECONDS = 60

# Agent hote-Guacamole (generique, distinct du bastion) — service token-authentifie
# sur l'hote Guacamole, proprietaire des operations cote disque (drives RDP).
# credentials-api delegue list/purge des drives via une API HTTP ; il ne touche
# jamais le systeme de fichiers distant. URL interne (ex: http://10.0.1.86:8765).
GUAC_AGENT_URL = os.environ.get('GUAC_AGENT_URL', '')

# Agent UNIFIE de la VM Guacamole (port 9099, network_mode host, allowlist IP
# limitee au coeur). Distinct de GUAC_AGENT_URL (agent des drives, 9098). Il doit
# tourner sur la VM de guacd, seule a voir le reseau que guacd voit — le coeur est
# sur une autre machine, avec son propre resolveur et ses propres regles de
# filtrage. (La capability `rds-preflight` a ete retiree avec le prevol RDS.)
GUAC_HOST_AGENT_URL = os.environ.get('GUAC_HOST_AGENT_URL', '')
GUAC_AGENT_TOKEN = os.environ.get('GUAC_AGENT_TOKEN', '')
# Taille max d'un upload drive (octets). MÊME source que l'agent (guac-agent
# MAX_UPLOAD) via l'inventaire. Sert a valider le Content-Length AVANT de streamer
# (413 propre) et est exposee au front (rejet cote client -> pas de reset opaque).
try:
    DRIVE_MAX_UPLOAD_BYTES = int(os.environ.get('DRIVE_MAX_UPLOAD_BYTES', 524288000))
except (TypeError, ValueError):
    DRIVE_MAX_UPLOAD_BYTES = 524288000

# Fichiers (La Suite Drive) : destination de « Transférer vers Fichiers ».
# FICHIERS_URL = frontal interne (http://<VM Fichiers>:8085), appelé en direct ;
# FICHIERS_HOSTNAME = nom public, envoyé en Host : Django le filtre et l'URL de
# dépôt S3 est signée pour lui. Vides = fonction indisponible (503).
FICHIERS_URL = os.environ.get('FICHIERS_URL', '').rstrip('/')
FICHIERS_HOSTNAME = os.environ.get('FICHIERS_HOSTNAME', '')

# JSON Auth - generation de tokens pour lancement direct Guacamole
JSON_SECRET_KEY = os.environ.get('JSON_SECRET_KEY', '')
GUACAMOLE_INTERNAL_URL = os.environ.get('GUACAMOLE_INTERNAL_URL', 'http://guacamole-web:8080')
# Compte de service admin Guacamole (login LOCAL JDBC) : sert UNIQUEMENT a lire les
# sessions REELLEMENT actives (API activeConnections, source in-memory de guacd),
# a l'oppose de l'historique (end_date IS NULL) qui accumule des orphelines a chaque
# recreate de conteneur. Doit avoir SYSTEM ADMINISTER. Vide -> lecture indisponible
# (erreur explicite cote vue, pas de repli sur l'historique).
GUAC_ADMIN_USERNAME = os.environ.get('GUAC_ADMIN_USERNAME', '')
GUAC_ADMIN_PASSWORD = os.environ.get('GUAC_ADMIN_PASSWORD', '')
GUAC_DATASOURCE = os.environ.get('GUAC_DATASOURCE', 'postgresql')
# Mapping instances Guacamole: source_name -> URL publique
# Format: local:https://guacamole.example.com,guac16:https://guac16.example.com
_guac_urls_raw = os.environ.get('GUACAMOLE_INSTANCE_URLS', '')
GUACAMOLE_INSTANCE_URLS = {}
if _guac_urls_raw:
    for entry in _guac_urls_raw.split(','):
        parts = entry.strip().split(':', 1)
        if len(parts) == 2:
            GUACAMOLE_INSTANCE_URLS[parts[0]] = parts[1]

# Timeouts DB : sans eux, un worker gunicorn (il n'y en a que 2) qui ouvre une
# connexion vers une base satellite injoignable (VM down, firewall) reste
# bloque jusqu'au timeout TCP de l'OS (~minutes) -> 2 requetes concurrentes
# dans cet etat = service entierement indisponible. connect_timeout borne
# l'etablissement TCP ; statement_timeout (ms) borne la duree d'une requete.
DB_CONNECT_TIMEOUT = int(os.environ.get('DB_CONNECT_TIMEOUT', '5'))
DB_STATEMENT_TIMEOUT_MS = int(os.environ.get('DB_STATEMENT_TIMEOUT_MS', '15000'))

# Nom du groupe "Templates" dans Guacamole (configurable)
TEMPLATES_GROUP_NAME = os.environ.get('GUAC_TEMPLATES_GROUP', 'Templates')
# Conteneur des packs sous TEMPLATES : ses sous-groupes (PACK-*) sont les packs
# distribuables (copie ciblee de sous-branche vers le dossier utilisateur).
PACKS_GROUP_NAME = os.environ.get('GUAC_PACKS_GROUP', 'PACKS')
# Vivier RDWeb sous TEMPLATES : catalogue technique depuis lequel on copie des
# connexions pour composer les packs (lien conserve via le param remote-app).
RDWEB_GROUP_NAME = os.environ.get('GUAC_RDWEB_GROUP', 'RDWEB')
# Modeles de BASE sous TEMPLATES : les cinq modeles fondateurs (RemoteApp,
# RemoteSession, RDP hors ferme, SSH, VNC), ranges a part des imports RDWeb pour
# qu'un menage cote RDWEB ne les emporte pas. Frere de RDWEB et PACKS, donc
# DANS le sous-arbre TEMPLATES : c'est lui qui porte le droit de cloner
# (_connection_is_in_templates_subtree) et le drapeau is_template.
BASE_MODELES_GROUP_NAME = os.environ.get('GUAC_BASE_MODELES_GROUP', 'BASE_MODELES')
# Groupe SPECIFIQUE (a la racine ROOT) : connexions ponctuelles (bastions...)
# copiables dans les packs au meme titre que RDWeb.
SPECIFIQUE_GROUP_NAME = os.environ.get('GUAC_SPECIFIQUE_GROUP', 'SPECIFIQUE')
# Nom du groupe parent pour les dossiers utilisateurs (defaut: ROOT)
USERS_PARENT_GROUP = os.environ.get('GUAC_USERS_PARENT_GROUP', '')

# Intranet-proxy (interception .rdp -> import Guacamole)
INTRANET_PROXY_SHARED_SECRET = os.environ.get('INTRANET_PROXY_SHARED_SECRET', '')
INTRANET_RDP_GROUP_NAME = os.environ.get('INTRANET_RDP_GROUP_NAME', 'intranet-rdp')

# Compte de service RDWeb (Synchro RDWeb <-> Guacamole, vue admin). Enumere
# TOUTES les collections publiees (racine + sous-dossiers) sans dependre d'un
# credential utilisateur. Secret : rendu au .env depuis secrets.yml, jamais
# affiche ni baké. Absent => /api/admin/rdweb/state renvoie 503 (non configure).
RDWEB_SA_USER = os.environ.get('RDWEB_SA_USER', '')
RDWEB_SA_PASSWORD = os.environ.get('RDWEB_SA_PASSWORD', '')

# Manifeste de politique (GET /api/policy/manifest) : fichier JSON genere par
# Ansible (sportal_access_matrix + arch + chaine de regles HAProxy), monte en
# lecture seule. L'API ne fait que le lire et le servir (gate admin).
# Defaut = sous-dossier du repertoire monte (cf docker-compose.yml : on monte le
# REPERTOIRE /data/credentials-api, pas le fichier, a cause du rename atomique
# d'Ansible qui change l'inode). Surchargeable via env POLICY_MANIFEST_PATH.
POLICY_MANIFEST_PATH = os.environ.get('POLICY_MANIFEST_PATH', '/app/policy/policy-manifest.json')

# Carte d'infrastructure (GET /api/admin/infra) : topologie rendue depuis
# l'inventaire (meme volume monte que le manifeste). Enrichie de metriques live
# via les agents joignables. HOST_AGENT_URL = agent du cœur ; le bastion .86 est
# atteint via BASTION_BROKER_URL (deja defini ci-dessus).
INFRA_MAP_PATH = os.environ.get('INFRA_MAP_PATH', '/app/policy/infra-map.json')
# Cœur : agent atteint par son nom docker (même hôte/réseau). Satellites : agent
# host atteint par http://<ip>:AGENT_PORT (le port d'écoute de l'agent systemd).
HOST_AGENT_URL = os.environ.get('HOST_AGENT_URL', 'http://agent:9099')
AGENT_PORT = int(os.environ.get('AGENT_PORT', '9099'))

# ============================================
# Absorption portal-api (routes/portal_apps.py)
# ============================================
# Groupes portail : superAdmin (gate des routes admin absorbees + expose par
# /api/applications/portail-ui/config) et users.
# Obligatoire, sans repli : un nom de groupe ecrit ici divergerait de l'inventaire.
PORTAL_ADMIN_GROUP = os.environ.get('PORTAL_ADMIN_GROUP')
if not PORTAL_ADMIN_GROUP:
    raise RuntimeError('PORTAL_ADMIN_GROUP absent : rendu par sportal_config (dot_env.j2)')
PORTAL_USER_GROUP = os.environ.get('PORTAL_USER_GROUP', 'example-user-portail')
# Groupe des correspondants. Il ne sert PLUS a autoriser : les droits viennent
# des capacites des roles (PORTAL_ROLES, roles.py). Restent deux usages
# d'affichage : le seed `groups.correspondants` de portail-ui/config (jusqu'a
# l'etape 5, front) et l'audience par defaut d'une anomalie convertie en
# changelog (routes/anomalies.py).
PORTAL_CORRESPONDANTS_GROUP = os.environ.get('PORTAL_CORRESPONDANTS_GROUP',
                                             'example-correspondants-portail')
# Groupe EXIGE pour voir ses connexions distantes. C'est un prerequis invisible :
# quelqu'un peut etre dans example-user-portail et n'avoir aucune connexion, faute
# d'appartenir a celui-ci. Il etait ecrit en dur dans routes/connections.py.
GUACAMOLE_USER_GROUP = os.environ.get('GUACAMOLE_USER_GROUP', 'example-user-guacamole')
# Domaine public du portail (rendu par l'inventaire, deja passe au conteneur).
DOMAIN = os.environ.get('DOMAIN', '')

# Donnees portail montees depuis /data/portal (cf docker-compose.yml) :
#   - applications.json           : catalogue inventaire (GET/POST /api/applications)
#   - portal/portal-apps-config.js: config apps rendue par Ansible (portail-ui/config)
# Montage en ECRITURE : POST /api/applications et POST categories persistent ici.
PORTAL_DATA_DIR = os.environ.get('PORTAL_DATA_DIR', '/app/portal-data')

# haproxy.cfg RENDU, monte en lecture seule depuis le checkout du coeur
# (/data/sportal/environments/prod/haproxy/haproxy.cfg). Remplace le
# `docker exec haproxy cat` du portal-api Node : l'API ne touche jamais Docker.
HAPROXY_CFG_PATH = os.environ.get('HAPROXY_CFG_PATH', '/app/haproxy/haproxy.cfg')

# api-v2 : agregateur de flotte. /api/applications/{id}/state lit un fait
# rapporte par les agents, jamais un docker local.
API_V2_URL = os.environ.get('API_V2_URL', 'http://api-v2:9100').rstrip('/')
CORE_AGENT_NAME = os.environ.get('CORE_AGENT_NAME', 'portail-ansible')

# DNS check (portail-ui/dns-check) : NS externe interroge pour verifier
# l'exposition publique ; NS interne optionnel (vide = resolveur systeme).
DNS_EXTERNAL_NS = os.environ.get('DNS_EXTERNAL_NS', '1.1.1.1')
DNS_INTERNAL_NS = os.environ.get('DNS_INTERNAL_NS', '')

# Version applicative = version repo-wide (monorepo, tags vX.Y.Z). La
# consolidation credentials-api a ete publiee en v3.3.1 ; ce defaut suit la
# release du depot. Surchargeable via env pour injecter le tag exact du build
# (CI). Exposee par /health et openapi.yaml (info.version).
VERSION = os.environ.get('CREDENTIALS_API_VERSION', '3.11.1')
