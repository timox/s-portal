# =============================================================================
# Policy OpenBao : credentials utilisateur (secret/users/<login>/creds/<account>).
#
# Consommée par l'AppRole `credentials-api` : le service credentials-api est le
# SEUL à lire/écrire les creds personnels (login + mot de passe) des utilisateurs.
# OpenBao EST le coffre — plus d'AES-GCM applicatif, plus d'ENCRYPTION_KEY : le
# secret vit uniquement ici (chiffré au repos par le seal).
#
# Périmètre STRICT : uniquement le sous-arbre users/. Pas d'accès à apps/
# (réservé api-v2) ni infra/ (Ansible). Moindre privilège.
#
# APPLICATION (bootstrap manuel, root token sur .84, une fois) :
#   bao policy write users-rw /openbao/policies/users-rw.hcl
#   bao write auth/approle/role/credentials-api token_policies="users-rw"
#   bao read  auth/approle/role/credentials-api/role-id
#   bao write -f auth/approle/role/credentials-api/secret-id
#   # -> role_id/secret_id injectés dans le .env de credentials-api (OPENBAO_*).
# =============================================================================

# Données KV v2 des creds utilisateur : CRUD complet (create/update/read/delete).
path "secret/data/users/*" {
  capabilities = ["create", "update", "read", "delete"]
}

# Métadonnées KV v2 :
#   - read/list  : lister les comptes d'un utilisateur, lire l'état des versions ;
#   - create/update : poser `delete_version_after` = TTL du compte. C'est le
#     coffre lui-même qui périme le secret, sans dépendre d'un job du portail ;
#   - delete     : destruction DÉFINITIVE de toutes les versions (suppression
#     d'un credential, et purge des comptes échus). `delete_version_after` ne
#     fait qu'un soft-delete côté KV v2 : seul ce delete efface la donnée.
path "secret/metadata/users/*" {
  capabilities = ["create", "update", "read", "list", "delete"]
}
