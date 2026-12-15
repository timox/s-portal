# =============================================================================
# Policy OpenBao : émission + suivi self-service des certificats PKI interne.
#
# Consommée par l'AppRole 'pki-issuer', utilisée par credentials-api
# (openbao_pki.py) pour la page admin Certificats (section PKI interne).
#
# Couvre TOUT le cycle self-service en un seul rôle (émission, révocation,
# lecture d'état, suivi métier) :
#   - pki/issue/internal, pki/issue/infra, pki/revoke : émettre / révoquer
#   - pki/crl/rotate : publier la révocation dans la CRL aussitôt
#   - pki/roles/internal, pki/roles/infra, pki/cert/ca, pki/cert/* (lecture), pki/certs (list) :
#     affichage d'état — jamais la clé privée de la CA, qu'aucun endpoint
#     Vault PKI n'expose de toute façon
#   - secret/data/pki-meta/*, secret/metadata/pki-meta/* : la métadonnée
#     humaine (usage, demandeur, date) qu'OpenBao PKI ne stocke pas lui-même
#
# APPLICATION : posée par environments/prod/openbao/bootstrap-openbao.sh
# (section 6, heredoc). Ce fichier documente la policy réellement appliquée ;
# il n'est ni monté ni lu par le container.
# =============================================================================

path "pki/issue/internal" {
  capabilities = ["create", "update"]
}

path "pki/issue/infra" {
  capabilities = ["create", "update"]
}

path "pki/revoke" {
  capabilities = ["create", "update"]
}

# auto_rebuild=true (pki/config/crl) : une révocation ne reconstruit plus la CRL.
# credentials-api la reconstruit juste après chaque révocation.
path "pki/crl/rotate" {
  capabilities = ["read"]
}

path "pki/roles/internal" {
  capabilities = ["read"]
}

path "pki/roles/infra" {
  capabilities = ["read"]
}

path "pki/cert/ca" {
  capabilities = ["read"]
}

path "pki/cert/*" {
  capabilities = ["read"]
}

path "pki/certs" {
  capabilities = ["list"]
}

path "secret/data/pki-meta/*" {
  capabilities = ["create", "update", "read"]
}

path "secret/metadata/pki-meta/*" {
  capabilities = ["read", "list", "delete"]
}
