#!/usr/bin/env python3
"""Blueprints Flask de credentials-api.

Surface front (contrat consomme par portal.js) = routes "v2" :
connections_bp / credentials_bp / launch_bp. Leur STOCKAGE credential a ete
repointe sur le modele v3 (credential_store -> credential_account + binding +
ownership) ; cf README.md / MIGRATION-V3.md.

API v3 additive (nouvelle, non-conflictuelle, pour usage futur) :
credentials_v3_bp (/api/users/me/credentials/accounts) + binding_v3_bp
(/api/users/me/credentials/bindings/<source>/<id>).

Les anciennes routes connections_v3 / launch_v3 / legacy_v3 (shapes
incompatibles avec le front : /api/launch/<source>/<id>, /api/connections
minimal) NE SONT PAS enregistrees — elles dupliquaient/cassaient le contrat.
"""

from routes.system import system_bp
from routes.keycloak import keycloak_bp
from routes.connections import connections_bp
from routes.credentials import credentials_bp
from routes.launch import launch_bp
from routes.credentials_v3 import credentials_v3_bp
from routes.binding_v3 import binding_v3_bp
from routes.admin import admin_bp
from routes.internal import internal_bp
from routes.bastion import bastion_bp
from routes.policy import policy_bp
from routes.drive import drive_bp
from routes.app_links import app_links_bp
from routes.links import links_bp
from routes.content import content_bp
from routes.session_lifecycle import session_lifecycle_bp
from routes.portal_apps import portal_apps_bp
from routes.correspondants import correspondants_bp
from routes.publications import publications_bp
from routes.certs import certs_bp
from routes.dns_check import dns_check_bp
from routes.anomalies import anomalies_bp
from routes.documents import documents_bp

ALL_BLUEPRINTS = (
    system_bp,
    keycloak_bp,
    # Contrat front (v2 surface, stockage v3)
    connections_bp,
    credentials_bp,
    launch_bp,
    # API v3 additive
    credentials_v3_bp,
    binding_v3_bp,
    # Transverse
    admin_bp,
    internal_bp,
    bastion_bp,
    policy_bp,
    drive_bp,
    app_links_bp,
    # Liens libres : raccourcis simples que l'admin ajoute depuis l'UI
    # (objet possédé par le portail ; l'inventaire prime sur collision d'id).
    links_bp,
    # Contenu éditable du portail : textes (overrides) + pages d'aide.
    content_bp,
    # Cycle de vie des sessions : Keycloak dicte, l'API observe et force.
    session_lifecycle_bp,
    # Routes absorbees de portal-api (catalogue, portail-ui,
    # haproxy/config, {id}/state) — contrat identique au Node.
    portal_apps_bp,
    # Niveau 1 : voir qui est connecte, publier des connexions aupres de groupes.
    correspondants_bp,
    publications_bp,
    # Page admin Certificats : LE par sous-domaine + PKI interne self-service.
    certs_bp,
    # Constats DNS des noms exposes en externe (capability dns de l'agent + Policy).
    dns_check_bp,
    # Declaration d'anomalie par un correspondant -> conversion en changelog.
    anomalies_bp,
    # Documents utiles : fichiers des correspondants, liés depuis l'aide.
    documents_bp,
)


def register_all(app):
    """Enregistre tous les blueprints sur l'application Flask."""
    for bp in ALL_BLUEPRINTS:
        app.register_blueprint(bp)
