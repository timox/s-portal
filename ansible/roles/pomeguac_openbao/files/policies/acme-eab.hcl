# =============================================================================
# Policy OpenBao : création d'une liaison de compte ACME (EAB) de la PKI interne.
#
# Consommée par l'AppRole 'acme-eab', utilisé UNIQUEMENT par le rôle
# pomeguac_acme_client (depuis le contrôleur) pour inscrire un client ACME.
# Aucune lecture, aucun autre chemin : ne délivre ni certificat ni clé.
#
# Appliquée par roles/pomeguac_openbao/tasks/approle-acme.yml (--tags openbao_acme).
# =============================================================================

path "pki/acme/new-eab" {
  capabilities = ["update"]
}
