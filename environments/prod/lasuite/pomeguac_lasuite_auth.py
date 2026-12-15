"""Backend OIDC de Docs et de Fichiers : droits d'administration par groupe.

Hérite du backend de l'application (core.authentication.backends, même chemin
dans Docs et dans Fichiers). À chaque connexion par Keycloak, is_staff et
is_superuser valent l'appartenance à l'un des groupes de POMEGUAC_ADMIN_GROUPS
(liste séparée par des virgules), lue dans le claim « groups ». Le groupe AD
est la seule source : sortir du groupe retire les droits à la connexion
suivante. Sans groupe déclaré, personne n'est administrateur par OIDC.
"""

import os

from core.authentication.backends import (
    OIDCAuthenticationBackend as ApplicationOIDCAuthenticationBackend,
)

ADMIN_GROUPS = frozenset(
    group.strip()
    for group in os.environ.get("POMEGUAC_ADMIN_GROUPS", "").split(",")
    if group.strip()
)


class OIDCAuthenticationBackend(ApplicationOIDCAuthenticationBackend):
    """Backend de l'application, plus les droits d'administration par groupe."""

    def get_userinfo(self, access_token, id_token, payload):
        user_info = super().get_userinfo(access_token, id_token, payload)
        self._groups = frozenset(user_info.get("groups") or ())
        return user_info

    def post_get_or_create_user(self, user, claims, is_new_user):
        super().post_get_or_create_user(user, claims, is_new_user)
        is_admin = bool(ADMIN_GROUPS & self._groups)
        if user.is_staff != is_admin or user.is_superuser != is_admin:
            user.is_staff = is_admin
            user.is_superuser = is_admin
            user.save(update_fields=["is_staff", "is_superuser"])
