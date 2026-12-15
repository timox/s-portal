#!/usr/bin/env python3
"""
API de gestion des credentials pour Guacamole
Stocke les mots de passe chiffres en AES-256
Supporte plusieurs credentials par utilisateur (un par connexion)

Entrypoint mince (gunicorn app:app). La logique est decoupee en modules :
  - config.py       : lecture os.environ + constantes + check secrets (sys.exit)
  - log_filter.py   : scrubber de secrets sur les logs
  - crypto.py       : chiffrement AES-256-GCM
  - db.py           : connexions PostgreSQL multi-sources + schema credentials
  - guacamole.py    : helpers schema Guacamole + JSON Auth token
  - auth.py         : verify_user_header + garde admin
  - responses.py    : modele d'erreur unifie
  - routes/         : blueprints Flask (system, keycloak, credentials,
                      connections, admin, launch, internal)
  - rdweb.py        : module RemoteApp (charge en best-effort)
"""

import os
import sys
import time
import logging
import threading

from flask import Flask, request
from flask_cors import CORS

# Configuration logging with password scrubber
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    stream=sys.stdout
)
logger = logging.getLogger(__name__)

# Le scrubber doit etre installe avant tout log sensible.
from log_filter import install_log_scrubber, _redact_secret_text  # noqa: E402,F401
install_log_scrubber()

# Importer config charge la conf + applique le check des secrets obligatoires
# (sys.exit(1) si ENCRYPTION_KEY/DB_PASS manquants).
import config  # noqa: E402,F401

# Re-exports pour compatibilite (tests unitaires + usages externes via `app.X`).
from crypto import encrypt_password, decrypt_password  # noqa: E402,F401
from responses import error_response  # noqa: E402,F401
from auth import verify_user_header  # noqa: E402

# Dependances injectees dans rdweb + bootstrap schema au demarrage.
from db import get_db_connection, bootstrap_schema  # noqa: E402
import session_trace  # noqa: E402
from guacamole import (  # noqa: E402
    _find_or_create_user_group, _grant_read_permission, _grant_group_read_permission,
)

app = Flask(__name__)
_cors_raw = os.environ.get('CORS_ORIGINS', '')
_cors_origins = [o.strip() for o in _cors_raw.split(',') if o.strip()] if _cors_raw else []
CORS(app, origins=_cors_origins, supports_credentials=True)

# Enregistrement des blueprints
from routes import register_all  # noqa: E402
register_all(app)

# Synchro RDWeb <-> Guacamole (vue admin) : blueprint dedie, enregistre comme
# les autres. Best-effort a l'import (depend de rdweb.py + config RDWEB_SA_*).
try:
    from routes.rdweb_sync import rdweb_sync_bp  # noqa: E402
    app.register_blueprint(rdweb_sync_bp)
    logger.info("Blueprint rdweb_sync enregistre")
except Exception as e:
    logger.error(f"Erreur enregistrement blueprint rdweb_sync: {e}")


# ============================================
# MODULE RDWEB - Synchronisation RemoteApp
# ============================================
try:
    from rdweb import register_rdweb_routes
    register_rdweb_routes(
        app=app,
        verify_user_header=verify_user_header,
        decrypt_password_func=decrypt_password,
        encrypt_password_func=encrypt_password,
        find_or_create_user_group=_find_or_create_user_group,
        grant_read_permission=_grant_read_permission,
        grant_group_read_permission=_grant_group_read_permission,
    )
    logger.info("Module RDWeb charge avec succes")
except ImportError:
    logger.warning("Module RDWeb non disponible (rdweb.py absent)")
except Exception as e:
    logger.error(f"Erreur chargement module RDWeb: {e}")


# ============================================
# TRACE ACTIVITE SERVEUR (before_request)
# ============================================
# Une requete HTTP authentifiee REELLE = activite serveur. On la trace (best-effort)
# pour distinguer, dans la trace de session, l'activite cote serveur (une action a
# frappe l'API) de l'activite cote client (interaction DOM sans requete). Throttle
# 1/60 s PAR UTILISATEUR. On ne fait QUE tracer : aucun cablage vers le reset/verrou.
#
# EXCLUSIONS (faux positifs = requetes automatiques, pas de l'activite utilisateur) :
#   - /api/users/me/sessions : le poll d'idle (CRUCIAL a exclure, sinon la session
#     ne s'endort jamais) ;
#   - /api/session-events    : la trace elle-meme ;
#   - /api/announcement      : le sondage du bandeau d'annonce ;
#   - /health, /api/health, /api/openapi, /api/docs : sondes / doc.
_ACTIVITY_EXCLUDE_PREFIXES = (
    '/api/users/me/sessions',
    '/api/session-events',
    '/api/announcement',          # sondage du bandeau d'annonce
    '/health',
    '/api/health',
    '/api/openapi',
    '/api/docs',
)
_activity_last = {}                 # username -> epoch de la derniere trace emise
_activity_lock = threading.Lock()
_ACTIVITY_THROTTLE_SECS = 60


@app.before_request
def _trace_server_activity():
    """Trace 'activity' (client='server') sur requete authentifiee reelle.
    Best-effort strict : ne casse JAMAIS la requete, ne renvoie rien."""
    try:
        if request.method == 'OPTIONS':
            return
        # Authentifie = header pose par oauth2-proxy. Le decorateur qui pose
        # request.username n'a pas encore tourne dans before_request, d'ou
        # l'appel a la forme FONCTION de verify_user_header.
        #
        # NE PAS lire X-Forwarded-User directement : oauth2-proxy y met le claim
        # `sub`, c'est-a-dire l'identifiant Keycloak (b8a03436-a693-...), pas le
        # login. La trace affichait donc un UUID la ou tous les autres evenements
        # affichent `jdupont` — meme personne, deux identites, aucun
        # rapprochement possible dans la vue Surveillance. verify_user_header
        # applique le bon ordre (Preferred-Username, puis User, puis la partie
        # locale du courriel) et reste le SEUL endroit ou cet ordre est defini.
        user = verify_user_header(request)
        if not user:
            return
        path = request.path or ''
        for pref in _ACTIVITY_EXCLUDE_PREFIXES:
            if path.startswith(pref):
                return
        now = time.time()
        with _activity_lock:
            last = _activity_last.get(user, 0)
            if now - last < _ACTIVITY_THROTTLE_SECS:
                return
            _activity_last[user] = now
        xff = request.headers.get('X-Forwarded-For', '')
        ip = (xff.split(',')[0].strip() if xff else '') or request.remote_addr or None
        session_trace.record('activity', username=user, client='server', ip=ip,
                             detail={'source': 'http', 'path': path, 'method': request.method})
    except Exception:  # best-effort : une trace ne doit jamais impacter la requete
        pass


# Applique le schema canonique au demarrage (sous gunicorn : a l'import de
# chaque worker ; idempotent). Best-effort, ne bloque pas si une source est down.
# CREDAPI_SKIP_BOOTSTRAP=1 : desactive (tests unitaires sans DB).
if os.environ.get('CREDAPI_SKIP_BOOTSTRAP', '') != '1':
    bootstrap_schema()
    # Pas de purge du magasin de liens au demarrage : il n'y a plus de magasin.
    # Les liens de l'accueil sont la projection de l'inventaire (policy-manifest),
    # lue a chaque requete — rien a reconcilier. Cf. routes/app_links.py.

    # Menage des navigateurs self-service (bastion) : thread de fond, verrou
    # consultatif pour dedup multi-worker. No-op si self-service desactive.
    from config import BASTION_SELFSERVICE_ENABLED
    if BASTION_SELFSERVICE_ENABLED:
        try:
            from bastion_reaper import start_reaper
            start_reaper()
        except Exception:
            logging.getLogger(__name__).warning("bastion reaper: demarrage impossible", exc_info=True)


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
