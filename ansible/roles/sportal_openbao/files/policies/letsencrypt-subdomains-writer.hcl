# =============================================================================
# Policy OpenBao : écriture des certs Let's Encrypt par sous-domaine
# (secret/certs/subdomains/<fqdn>).
#
# Consommée par l'AppRole 'letsencrypt-subdomains', elle-même utilisée
# UNIQUEMENT par la capability `acme` de l'agent unifié
# (environments/prod/openbao/issue-letsencrypt-subdomain.sh, exécuté par
# environments/prod/agent/agent.py sur portal-sat0.example.lan — jamais depuis le
# contrôleur Ansible).
#
# Least-privilege : create/update sur secret/data/certs/subdomains/*, pas de
# read sur les données (le script n'a pas besoin de relire ce qu'il vient
# d'écrire), read sur les métadonnées uniquement (existence/versions).
#
# Lecture ultérieure : faite par l'AppRole dédiée 'certs-subdomains-reader'
# (policy certs-subdomains-reader), consommée par credentials-api pour la
# page admin Certificats — pas l'AppRole 'ansible' (hors Ansible).
#
# APPLICATION : posée par environments/prod/openbao/bootstrap-openbao.sh
# (section 5bis, heredoc — même convention que letsencrypt-writer.hcl dans ce
# répertoire). Ce fichier documente la policy réellement appliquée ; il n'est
# ni monté ni lu par le container.
# =============================================================================

path "secret/data/certs/subdomains/*" {
  capabilities = ["create", "update"]
}

path "secret/metadata/certs/subdomains/*" {
  capabilities = ["read", "list"]
}
