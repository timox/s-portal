#!/usr/bin/env bash
# =============================================================================
# Sauvegarde OpenBao — snapshot RAFT consistant vers /save + rétention.
#
# Exécuté LOCALEMENT sur la VM OpenBao (.84) par cron (pomeguac_backup, scope
# openbao). Un snapshot raft est la SEULE sauvegarde cohérente d'un stockage raft
# (copier vault.db à chaud = BoltDB incohérent).
#
# Auth : AppRole dédié `openbao-backup` (policy = read sys/storage/raft/snapshot,
# moindre privilège), creds dans /etc/pomeguac/openbao-backup.env (0600, déposé par
# Ansible depuis secrets.yml — le backup du coffre ne peut pas vivre DANS le coffre).
#
# ⚠️ DR : un snapshot est INEXPLOITABLE sans la clé static d'unseal
# (pomeguac_openbao_unseal_key). Conserver la clé hors-bande.
# =============================================================================
set -euo pipefail

[ -f /etc/pomeguac/openbao-backup.env ] && . /etc/pomeguac/openbao-backup.env

: "${OPENBAO_BACKUP_DIR:=/save/backups/openbao}"
: "${OPENBAO_RETENTION_DAYS:=30}"
: "${OPENBAO_CONTAINER:=openbao}"
: "${OPENBAO_ADDR:=https://127.0.0.1:8200}"
: "${OPENBAO_ROLE_ID:?OPENBAO_ROLE_ID manquant (/etc/pomeguac/openbao-backup.env)}"
: "${OPENBAO_SECRET_ID:?OPENBAO_SECRET_ID manquant (/etc/pomeguac/openbao-backup.env)}"

mkdir -p "$OPENBAO_BACKUP_DIR"
ts=$(date +%Y%m%d-%H%M%S)
out="$OPENBAO_BACKUP_DIR/openbao-$ts.snap"

dexec() { docker exec -e BAO_ADDR="$OPENBAO_ADDR" -e BAO_SKIP_VERIFY=true "$@"; }

# 1. Login AppRole → token court (snapshot-read only)
token=$(dexec "$OPENBAO_CONTAINER" bao write -field=token auth/approle/login \
          role_id="$OPENBAO_ROLE_ID" secret_id="$OPENBAO_SECRET_ID")

# 2. Snapshot raft consistant (dans le conteneur) puis extraction sur /save
dexec -e BAO_TOKEN="$token" "$OPENBAO_CONTAINER" \
  bao operator raft snapshot save /tmp/openbao.snap
docker cp "$OPENBAO_CONTAINER:/tmp/openbao.snap" "$out"
dexec "$OPENBAO_CONTAINER" rm -f /tmp/openbao.snap
chmod 0600 "$out"

# 3. Rétention
find "$OPENBAO_BACKUP_DIR" -maxdepth 1 -name 'openbao-*.snap' \
  -mtime +"$OPENBAO_RETENTION_DAYS" -delete

echo "$(date -Is) OpenBao snapshot OK -> $out ($(du -h "$out" | cut -f1))"
