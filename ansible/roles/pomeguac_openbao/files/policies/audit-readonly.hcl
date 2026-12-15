# =============================================================================
# Policy OpenBao : lecture seule pour l'audit de sécurité (P0-04/V06-V07).
#
# Créée manuellement le 20/09/2026 par l'exploitant (root token, jamais versé
# dans le dépôt) car ni l'AppRole ansible-read (policy ansible-read, lecture
# des secrets applicatifs) ni l'AppRole d'écriture (apps-writer/pomeguac-write)
# n'ont de capacité sur sys/auth ou sys/policies/acl — 403 confirmé sur les
# deux lors de l'audit P0-04.
#
# Consommée par l'AppRole "audit-readonly" (pomeguac_openbao_audit_role_id /
# pomeguac_openbao_audit_secret_id, secrets.yml). token_ttl=30m,
# secret_id_ttl=24h — à régénérer après expiration :
#   bao write -f auth/approle/role/audit-readonly/secret-id   (sur .84)
#
# Zéro capacité d'écriture, aucun accès aux secrets applicatifs (secret/*).
# =============================================================================

path "sys/auth" {
  capabilities = ["read"]
}

path "sys/auth/*" {
  capabilities = ["read"]
}

path "sys/policies/acl" {
  capabilities = ["read"]
}

path "sys/policies/acl/*" {
  capabilities = ["read"]
}

path "auth/approle/role/*" {
  capabilities = ["read", "list"]
}

path "sys/internal/counters/tokens" {
  capabilities = ["read"]
}
