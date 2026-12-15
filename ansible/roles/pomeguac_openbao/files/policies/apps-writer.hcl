# =============================================================================
# Policy OpenBao : écriture des creds admin d'application (secret/apps/<id>).
#
# Consommée par le write-approle (pomeguac_openbao_write_approle) pour que le
# seed Ansible des creds admin d'app (apps/<id>) puisse écrire
# secret/data/apps/*. Ces creds sont ensuite LUS par l'approle
# api-v2 (read-only sur apps/) pour le proxy générique /api/applications/<id>/api/*.
#
# Séparation des rôles : write-approle ÉCRIT les creds ; api-v2-approle les LIT.
#
# APPLICATION (bootstrap manuel, root token sur .84, une fois) :
#   bao policy write apps-writer /openbao/policies/apps-writer.hcl
#   # attacher au write-approle (ajouter, ne pas remplacer ses policies existantes) :
#   bao write auth/approle/role/<write-approle-name>/token_policies="<existantes>,apps-writer"
# =============================================================================

# Données KV v2 des creds d'app.
path "secret/data/apps/*" {
  capabilities = ["create", "update", "read"]
}

# Métadonnées KV v2 (versions, existence). Pas de delete (le seed ne supprime pas).
path "secret/metadata/apps/*" {
  capabilities = ["read", "list"]
}
