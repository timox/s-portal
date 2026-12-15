#!/usr/bin/env python3
"""Routes binding (modele v3) — compte credential choisi par connexion.

Le binding est une PREFERENCE utilisateur : il associe un compte
('credential_account') a une connexion, SANS rien ecrire dans Guacamole. Au
lancement, credentials-api resout : binding explicite -> compte ; sinon compte
par defaut ('AD principal').

Propriete du User (credentials[] avec leur source), pas de la Connection :
d'ou le chemin sous /api/users/me/credentials.

  GET    /api/users/me/credentials/bindings/<source>/<id>  -> compte lie (ou 204)
  PUT    /api/users/me/credentials/bindings/<source>/<id>  -> associer un compte
  DELETE /api/users/me/credentials/bindings/<source>/<id>  -> retirer l'association
"""

import logging

from flask import Blueprint, request, jsonify

from auth import verify_user_header
from responses import error_response
import credential_store as store

logger = logging.getLogger(__name__)

binding_v3_bp = Blueprint('binding_v3', __name__, url_prefix='/api')


@binding_v3_bp.route('/users/me/credentials/bindings/<source>/<int:connection_id>', methods=['GET'])
@verify_user_header
def get_binding(source, connection_id):
    username = request.username
    try:
        bound = store.get_bound_credentials(username, [connection_id], source)
        b = bound.get(connection_id)
        if not b:
            return '', 204
        return jsonify({'binding': b}), 200
    except Exception:
        logger.exception("Erreur get_binding")
        return error_response("Internal server error", 500)


@binding_v3_bp.route('/users/me/credentials/bindings/<source>/<int:connection_id>', methods=['PUT'])
@verify_user_header
def put_binding(source, connection_id):
    username = request.username
    data = request.get_json() or {}
    account_id = data.get('credential_account_id')
    if not account_id:
        return error_response("credential_account_id requis", 400)
    try:
        if not store.set_binding(username, source, connection_id, int(account_id)):
            return error_response("Identifiant introuvable ou non autorise", 404)
        bound = store.get_bound_credentials(username, [connection_id], source)
        return jsonify({'binding': bound.get(connection_id)}), 200
    except (TypeError, ValueError):
        return error_response("credential_account_id invalide", 400)
    except Exception:
        logger.exception("Erreur put_binding")
        return error_response("Internal server error", 500)


@binding_v3_bp.route('/users/me/credentials/bindings/<source>/<int:connection_id>', methods=['DELETE'])
@verify_user_header
def delete_binding(source, connection_id):
    username = request.username
    try:
        store.clear_binding(username, source, connection_id)
        return '', 204
    except Exception:
        logger.exception("Erreur delete_binding")
        return error_response("Internal server error", 500)
