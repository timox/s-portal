"""Réglages Django de Docs et de Fichiers (La Suite numérique), vus du portail.

Chargé par DJANGO_SETTINGS_MODULE=pomeguac_lasuite_settings. Le module de
l'application d'origine est désigné par POMEGUAC_LASUITE_SETTINGS
(impress.settings pour Docs, drive.settings pour Fichiers) ; tout en est hérité.

Seul écart : le backend OIDC, remplacé par pomeguac_lasuite_auth (droits
d'administration Django tirés des groupes Keycloak). Les comptes locaux
(createsuperuser) restent possibles par ModelBackend.
"""

import importlib
import os

_base = importlib.import_module(os.environ["POMEGUAC_LASUITE_SETTINGS"])


class Production(_base.Production):
    """Production de l'amont, backend OIDC du portail."""

    AUTHENTICATION_BACKENDS = [
        "django.contrib.auth.backends.ModelBackend",
        "pomeguac_lasuite_auth.OIDCAuthenticationBackend",
    ]
