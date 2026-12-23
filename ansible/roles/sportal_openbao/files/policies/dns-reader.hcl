# =============================================================================
# Policy OpenBao : lecture de la clé d'API DNS du fournisseur
# (secret/apps/dns-provider : api_url, server_name, api_key).
#
# Consommée par l'AppRole 'dns-reader', utilisée UNIQUEMENT par la capability
# `dns` de l'agent unifié sur portal-sat0 (environments/prod/agent/dns_check.py)
# pour des constats DNS en lecture seule. Aucune écriture, un seul chemin.
#
# APPLICATION : posée par environments/prod/openbao/bootstrap-openbao.sh
# (section 5ter, heredoc). Ce fichier documente la policy réellement appliquée
# et doit rester identique à ce heredoc ; il n'est ni monté ni lu par le
# container. Une policy modifiée se réapplique sur .84 :
# `bao policy write dns-reader <ce fichier>`.
# =============================================================================

path "secret/data/apps/dns-provider" {
  capabilities = ["read"]
}
