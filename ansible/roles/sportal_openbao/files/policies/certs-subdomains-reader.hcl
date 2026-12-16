# =============================================================================
# Policy OpenBao : certificats gérés par la page admin Certificats
# (credentials-api) : suivi Let's Encrypt par sous-domaine
# (secret/certs/subdomains/*) et wildcard envoyé depuis le portail
# (secret/certs/wildcard-upload, distinct de secret/certs/wildcard lu par Ansible).
#
# Consommée par l'AppRole 'certs-subdomains-reader', utilisée par
# credentials-api (openbao_certs.py). Sous certs/subdomains : lecture seule,
# plus delete du suivi (l'écriture reste réservée à la capability `acme` de
# l'agent, policy letsencrypt-subdomains-writer.hcl). Sous certs/wildcard-upload :
# écriture, lecture et suppression (le wildcard est écrit par le portail).
#
# APPLICATION : posée par environments/prod/openbao/bootstrap-openbao.sh
# (heredoc). Ce fichier documente la policy réellement appliquée et doit rester
# identique à ce heredoc ; il n'est ni monté ni lu par le container. Une policy
# modifiée se réapplique sur .84 : `bao policy write certs-subdomains-reader <ce fichier>`.
# =============================================================================

path "secret/data/certs/subdomains/*" {
  capabilities = ["read", "list"]
}

path "secret/metadata/certs/subdomains/*" {
  capabilities = ["read", "list", "delete"]
}

path "secret/data/certs/wildcard-upload" {
  capabilities = ["create", "read", "update"]
}

path "secret/metadata/certs/wildcard-upload" {
  capabilities = ["read", "delete"]
}
