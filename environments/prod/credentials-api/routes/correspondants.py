#!/usr/bin/env python3
"""Correspondants — niveau 1 entre les administrateurs et les utilisateurs.

Le correspondant agit sur des utilisateurs, jamais sur l'infrastructure. La
publication des connexions comme applications est reservee aux admins
(routes/publications.py).

Chaque operation exige une CAPACITE (roles.py) et ne vise que des cibles du
perimetre de l'appelant (regle de visibilite, spec
2026-10-20-roles-a-perimetre-design.md).
"""
import logging

from flask import Blueprint, request, jsonify

import roles
import session_trace
from auth import verify_user_header
from guac_agent import provision_drive

logger = logging.getLogger(__name__)

correspondants_bp = Blueprint('correspondants', __name__)

# Categorie de log des actions des correspondants (api-v2 : LOG_CATEGORY_PROGRAM['affectation']).
TRACE_APP = 'affectation-trace'


@correspondants_bp.route('/api/users/<login>/provision-drive', methods=['POST'])
@verify_user_header
def provision_user_drive(login):
    """Provisionne le partage drive d'un utilisateur (capacite drive.provision).

    Garde metier RE-VERIFIEE cote serveur (le front ne fait jamais foi) : le user
    CIBLE doit appartenir a un groupe qui donne acces au portail
    (roles.portal_access_groups, meme derivation que la matrice d'acces `portal`).

    Lecture des groupes = une seule resolution Keycloak (roles.resolve_user).
    Erreurs fermees : 503 si le compte de service KC est indisponible, 404 si le
    user n'existe pas, 403 hors perimetre ou hors groupes d'acces, 502 si l'agent
    hote-Guacamole ne peut pas creer le partage (pas de faux succes).
    Tracee (categorie affectation) -> Journal des actions."""
    refus = roles.require_capability('drive.provision')
    if refus:
        return refus
    login = (login or '').strip()
    if not login:
        return jsonify({'error': 'login requis'}), 400

    try:
        cible = roles.resolve_user(login)
    except roles.KeycloakUnavailable:
        return roles.kc_unavailable()
    if cible is None:
        return roles.target_not_found()
    if not roles.target_visible(cible['groups']):
        return roles.out_of_scope()
    if not (roles.portal_access_groups() & cible['groups']):
        return jsonify({
            'error': ("Provisionnement refuse : %s n'appartient a aucun groupe "
                      "qui donne acces au portail." % login),
            'code': 'group_required'}), 403

    ok, detail = provision_drive(login)
    session_trace.record('provision_drive', username=getattr(request, 'username', None),
                         detail={'cible': login, 'ok': ok, 'detail': detail},
                         app_name=TRACE_APP)
    if not ok:
        return jsonify({'error': 'Provisionnement impossible : %s' % detail,
                        'code': 'provision_failed'}), 502
    logger.info("provision-drive %s par %s -> %s", login, getattr(request, 'username', None), detail)
    return jsonify({'provisioned': True, 'login': login, 'detail': detail})
