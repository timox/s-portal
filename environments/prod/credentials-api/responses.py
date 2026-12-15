#!/usr/bin/env python3
"""Modele d'erreur unifie partage par tous les blueprints."""

from flask import jsonify


def error_response(message, status=400, code=None, **extra):
    """Reponse d'erreur JSON au format canonique de l'API.

    Forme : {"error": "<code|message>", "message"?: "<texte humain>", ...extra}.
    - Sans `code` : {"error": message} (format historique dominant).
    - Avec `code` (machine, ex: "requires_clone") : {"error": code,
      "message": message} + champs additionnels (connection_id, ttl_hours...).

    A privilegier pour tout NOUVEAU code afin de converger vers un modele
    d'erreur homogene (cf. schema `Error` dans openapi.yaml). Les routes
    existantes ne sont pas reecrites pour ne pas casser les contrats front
    (requires_clone, credential_expired_hard, must_reset...).
    """
    body = {'error': code if code else message}
    if code:
        body['message'] = message
    body.update(extra)
    return jsonify(body), status
