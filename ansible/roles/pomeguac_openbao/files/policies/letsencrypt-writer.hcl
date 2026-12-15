# =============================================================================
# Policy OpenBao : écriture du cert wildcard Let's Encrypt (secret/certs/wildcard).
#
# Consommée par l'AppRole 'letsencrypt', elle-même utilisée UNIQUEMENT par
# environments/prod/openbao/scripts/renew-letsencrypt.sh (exécuté à la main
# sur portal-sat0.example.lan, jamais depuis le contrôleur Ansible).
#
# Least-privilege : create/update sur le seul chemin secret/certs/wildcard,
# pas de read sur les données (le script n'a pas besoin de relire ce qu'il
# vient d'écrire), read sur les métadonnées uniquement (existence/versions).
#
# Lecture ultérieure : faite par l'AppRole 'ansible' existant (policy
# ansible-read, deja read/list sur secret/data/* + secret/metadata/*) —
# aucune policy de lecture dediee necessaire.
#
# APPLICATION : posée par environments/prod/openbao/bootstrap-openbao.sh
# (section 5, heredoc — même convention que credentials-api/ansible-read dans
# ce script, PAS le mécanisme d'application manuelle des autres .hcl de ce
# répertoire). Ce fichier documente la policy réellement appliquée ; il n'est
# ni monté ni lu par le container.
# =============================================================================

path "secret/data/certs/wildcard" {
  capabilities = ["create", "update"]
}

path "secret/metadata/certs/wildcard" {
  capabilities = ["read"]
}
