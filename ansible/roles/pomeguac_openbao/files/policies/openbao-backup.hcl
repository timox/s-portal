# Policy OpenBao : sauvegarde (snapshot raft) — moindre privilège.
#
# Consommée par l'AppRole `openbao-backup` (creds dans /etc/pomeguac/openbao-backup.env
# sur la VM OpenBao, rendus depuis secrets.yml). Le script backup-openbao.sh se
# logue avec cet AppRole puis lance `bao operator raft snapshot save`.
#
# Attribution :
#   bao policy write openbao-backup /openbao/policies/openbao-backup.hcl
#   bao write auth/approle/role/openbao-backup token_policies="openbao-backup" \
#     token_ttl=10m token_max_ttl=30m secret_id_ttl=0
#   bao read  -field=role_id   auth/approle/role/openbao-backup/role-id
#   bao write -f -field=secret_id auth/approle/role/openbao-backup/secret-id
#   # -> pomeguac_openbao_backup_approle_role_id / _secret_id (secrets.yml, hors git)

# Snapshot raft : lecture seule sur l'endpoint de snapshot.
path "sys/storage/raft/snapshot" {
  capabilities = ["read"]
}
