#!/usr/bin/env python3
"""Route launch : lancement direct d'une connexion via JSON Auth token Guacamole."""

import base64
import logging
import os

from flask import Blueprint, request, jsonify
import requests as http_requests

from config import (
    JSON_SECRET_KEY, GUACAMOLE_INTERNAL_URL, GUACAMOLE_INSTANCE_URLS,
)
from auth import verify_user_header
from db import (
    get_db_connection, find_db_for_connection,
    user_can_read_connection, is_published_connection,
)
from guacamole import (
    build_launch_payload, generate_json_auth_token, session_identity,
    sync_user_groups,
)
# Resolution template -> copie perso : on REUTILISE l'implementation des endpoints
# de clone (meme module API), pas de logique de clonage hors-API dupliquee ici.
from routes.connections import _perform_clone, _connection_is_in_templates_subtree
import credential_store as store

logger = logging.getLogger(__name__)

launch_bp = Blueprint('launch', __name__)


@launch_bp.route('/api/sessions', methods=['POST'])
@verify_user_header
def launch_connection():
    """Lance une connexion Guacamole via JSON Auth token (objet Session).
    1. Recupere les credentials stockes pour cet utilisateur
    2. Lit les parametres de la connexion depuis PostgreSQL
    3. Genere un token JSON Auth (AES-128-CBC + HMAC-SHA256)
    4. POST le token vers Guacamole /api/tokens
    5. Retourne l'URL de redirection avec authToken

    connection_id (et source optionnel) sont lus dans le CORPS JSON
    (auparavant dans l'URL /api/launch/<connection_id>).
    """
    if not JSON_SECRET_KEY:
        return jsonify({'error': 'JSON Auth non configure (JSON_SECRET_KEY manquant)'}), 503

    body = request.get_json(silent=True) or {}
    connection_id = body.get('connection_id')
    if not isinstance(connection_id, int) or isinstance(connection_id, bool) or connection_id <= 0:
        return jsonify({'error': 'connection_id (entier) requis dans le corps'}), 400

    username = request.username
    source = body.get('source') or request.args.get('source', 'local')

    # 1. Trouver la base de donnees
    try:
        db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400

    conn = None
    cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()

        # Lire la connexion cible (nom/protocole/dossier).
        cur.execute("""
            SELECT connection_name, protocol, parent_id
            FROM guacamole_connection WHERE connection_id = %s
        """, (connection_id,))
        connection = cur.fetchone()
        if not connection:
            return jsonify({'error': 'Connexion introuvable'}), 404

        # RESOLUTION TEMPLATE -> COPIE PERSO (« ca marche tout seul »).
        # AUCUN user (admin inclus) ne lance jamais un template directement : on
        # materialise (ou retrouve, idempotent) SA copie perso dans son dossier
        # dedie, avec son login AD par defaut, puis on lance cette copie. Cloner un
        # template est deja une operation autorisee a tout user (cf. clone) -> aucune
        # elevation de privilege.
        #
        # Avant 2026-08-13 : l'admin passait ce bloc et lancait le template brut --
        # mais un template synchronise (ex. RDWeb) n'a AUCUNE permission accordee
        # (verifie : 0 ligne dans guacamole_connection_permission) et build_launch_payload
        # ne renseigne le parametre RDP 'username' QUE depuis le login STOCKE sur la
        # connexion (jamais de fallback vers le credential) -- un template sans login
        # stocke (cas courant RDWeb) lancait donc systematiquement soit un 403 (pas de
        # permission), soit une session RDP sans identifiant. Le clone-on-launch donne
        # tout de suite un login AD reel, cote admin comme cote user.
        if _connection_is_in_templates_subtree(cur, connection_id):
            default_login = None
            try:
                _dl, _dp = store.get_default_decrypted(username)
                default_login = _dl or None
            except Exception:
                default_login = None
            try:
                new_id, _name, _created, _proto = _perform_clone(
                    cur, connection_id, username, verbatim_name=True, ad_login=default_login)
            except ValueError:
                return jsonify({'error': 'Connexion introuvable'}), 404
            conn.commit()
            try:
                store.create_ownership(
                    source=src_name, connection_id=new_id, owner_username=username,
                    origin_source=src_name, origin_template_id=connection_id, created_by=username)
            except Exception:
                logger.exception("Erreur ownership post clone-on-launch")
            logger.info(f"Launch: template {connection_id} -> copie perso {new_id} de {username}")
            connection_id = new_id
            cur.execute("""
                SELECT connection_name, protocol, parent_id
                FROM guacamole_connection WHERE connection_id = %s
            """, (connection_id,))
            connection = cur.fetchone()
            if not connection:
                return jsonify({'error': 'Connexion introuvable'}), 404

        # SECURITE (anti-IDOR) : refuser de lancer une connexion sur laquelle l'user
        # n'a pas de permission READ (mouvement lateral via le credential par defaut).
        # La copie perso ci-dessus a deja accorde READ a l'user ; un admin lancant un
        # template passe ici directement.
        # Un droit porte par un groupe (connexion publiee) n'atteint l'user que si
        # son appartenance est en base : projeter les groupes du jeton d'abord.
        # Un raccourci se lance sans passer par /api/connections, qui le fait aussi.
        try:
            sync_user_groups(cur, username, getattr(request, 'groups', []))
            conn.commit()
        except Exception:
            conn.rollback()
            logger.warning("Projection des groupes impossible pour %s", username, exc_info=True)
        if not user_can_read_connection(cur, username, connection_id):
            logger.warning(f"Acces refuse launch: user={username} conn={connection_id} (pas de permission READ)")
            return jsonify({'error': 'Acces refuse a cette connexion'}), 403

        # 2. Resoudre le credential a injecter. credential_account_id fourni =
        #    choix EXPLICITE au lancement (picker « avec quel identifiant ? ») ;
        #    sinon binding sur la connexion, sinon defaut. Deja dechiffre
        #    (password depuis OpenBao).
        account_id = body.get('credential_account_id')
        try:
            account_id = int(account_id) if account_id else None
        except (TypeError, ValueError):
            return jsonify({'error': 'credential_account_id invalide'}), 400
        # Plus de branche 'indechiffrable' : il n'y a plus de chiffrement
        # applicatif. Le secret vient d'OpenBao ; coffre KO => OpenBaoError
        # remonte en 500, secret absent => 409 credential_no_password ci-dessous.
        cred = store.resolve_for_launch(username, src_name, connection_id, account_id=account_id)
        if not cred:
            if account_id:
                return jsonify({'error': 'Compte credential introuvable ou non autorise.'}), 400
            return jsonify({'error': 'Aucun credential configure. Enregistrez votre compte AD depuis la page Connexions.'}), 400

        # Pas de controle de TTL ici. Le TTL d'un credential est une duree de
        # RETENTION du secret, appliquee la ou le secret vit : OpenBao le perime
        # (delete_version_after) et la purge le detruit. Passe l'echeance il n'y
        # a donc plus rien a injecter -> on tombe sur le 409 ci-dessous. Un
        # minuteur applicatif en doublon ne ferait que reintroduire deux verites
        # sur le meme etat (cf. « modeliser l'etat, pas de fallback »).

        # Fail loudly (#coherence OpenBao) : le compte existe (SQLite) mais son
        # secret est ABSENT du coffre (ni mot de passe ni cle SSH selon la
        # methode) -> ne PAS injecter un secret vide (echec opaque « invalid
        # credentials »). Erreur explicite : le front ouvre la re-saisie. Le
        # TTL SQLite (is_valid) ne garantit PAS la presence du secret coffre.
        if not (cred.get('has_password') or cred.get('has_private_key')):
            method_label = 'cle SSH' if cred.get('auth_method') == 'ssh_key' else 'mot de passe'
            return jsonify({
                'error': 'credential_no_password',
                'must_reset': True,
                'account_id': cred.get('account_id'),
                'message': "Le compte « %s » n'a pas de %s dans le coffre. Resaisissez ce credential." % (cred.get('label') or cred.get('ad_login') or '', method_label),
            }), 409

        # Le credential ne fournit QUE le secret (mot de passe OU cle SSH) :
        # le login est celui STOCKE dans la connexion (jamais l'identite du
        # credential -> anti-usurpation).
        password = cred['password']
        private_key = cred.get('private_key')
        passphrase = cred.get('passphrase')

        # Recuperer tous les parametres de la connexion effective (la copie perso si
        # on a resolu un template, sinon la connexion demandee).
        cur.execute("""
            SELECT parameter_name, parameter_value
            FROM guacamole_connection_parameter
            WHERE connection_id = %s
        """, (connection_id,))
        params = {row['parameter_name']: row['parameter_value'] for row in cur.fetchall()}

        # Application publiee : elle ne stocke aucun login (retire a la
        # publication). Le lanceur se connecte avec SON compte : login et secret
        # viennent du meme credential, le sien -> aucune usurpation possible.
        if not (params.get('username') or '').strip() and is_published_connection(cur, connection_id):
            params['username'] = cred.get('ad_login') or ''
            if params.get('gateway-hostname') and not (params.get('gateway-username') or '').strip():
                params['gateway-username'] = cred.get('ad_login') or ''

        # 4. Construire et chiffrer le token.
        # SECURITE (anti-usurpation) : l'identite de session Guacamole
        # (${GUAC_USERNAME} -> dossier drive + extension transfert) = le LOGIN
        # STOCKE dans la connexion, JAMAIS l'identite du credential du lanceur.
        # A defaut de login stocke (template dynamique) -> login du credential ;
        # a defaut -> compte portail. Coherent avec build_launch_payload.
        stored_login = (params.get('username') or '').strip()
        guac_session_user = session_identity(stored_login) or username
        payload = build_launch_payload(
            username=guac_session_user,
            connection_name=connection['connection_name'],
            protocol=connection['protocol'],
            params=params,
            password=password,
            private_key=private_key,
            passphrase=passphrase,
            expires_minutes=5
        )

        token = generate_json_auth_token(payload, JSON_SECRET_KEY)

        # 5. POST vers Guacamole pour obtenir un authToken
        # Determiner l'URL interne de Guacamole pour cette source
        guac_internal = GUACAMOLE_INTERNAL_URL
        if src_name != 'local' and src_name in GUACAMOLE_INSTANCE_URLS:
            # Pour les instances distantes, utiliser l'URL publique (pas d'acces interne)
            guac_internal = GUACAMOLE_INSTANCE_URLS[src_name]

        token_url = f"{guac_internal}/guacamole/api/tokens"
        logger.info(f"POST JSON Auth token vers {token_url} pour user={username}, conn={connection_id}")

        resp = http_requests.post(
            token_url,
            data={'data': token},
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            timeout=10,
            verify=False  # Certificat interne potentiellement auto-signe
        )

        if resp.status_code != 200:
            logger.error(f"Guacamole token API erreur {resp.status_code}: {resp.text[:200]}")
            return jsonify({'error': f'Guacamole a refuse le token (HTTP {resp.status_code})'}), 502

        guac_data = resp.json()
        auth_token = guac_data.get('authToken')

        if not auth_token:
            return jsonify({'error': 'Pas de authToken dans la reponse Guacamole'}), 502

        # 6. Construire l'URL de redirection
        # Client ID = base64("connection_name\0c\0json")
        client_id_raw = f"{connection['connection_name']}\x00c\x00json"
        client_id = base64.b64encode(client_id_raw.encode('utf-8')).decode()

        # URL publique de Guacamole
        guac_public = GUACAMOLE_INSTANCE_URLS.get(src_name, '')
        if not guac_public:
            # Construire depuis DOMAIN
            domain = os.environ.get('DOMAIN', '')
            if domain:
                guac_public = f"https://guacamole.{domain}"
            else:
                guac_public = guac_internal

        redirect_url = f"{guac_public}/guacamole/#/client/{client_id}?token={auth_token}"

        logger.info(f"Lancement reussi: portail={username} session_guac={guac_session_user} "
                    f"conn={connection['connection_name']}, source={src_name}")

        return jsonify({
            'success': True,
            'url': redirect_url,
            'authToken': auth_token,
            'connection_name': connection['connection_name'],
            'source': src_name
        })

    except Exception:
        logger.exception("Erreur launch_connection")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
