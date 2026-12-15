#!/bin/bash
# =============================================================================
# Sauvegarde Headscale + Headplane : base SQLite + config
# =============================================================================
# Usage :
#   ./backup-headscale.sh              # Sauvegarde complète
#   ./backup-headscale.sh --cleanup 30 # Purger > 30 jours
#   ./backup-headscale.sh --list       # Lister les sauvegardes
#
# Données sauvegardées :
#   - /data/headscale/db.sqlite (machines, users, préauthkeys, ACLs database)
#   - /data/headplane/ (sessions Headplane UI)
#   - Config générée (config.yaml, headplane.yaml) - pour référence
#
# Restauration :
#   tar xzf headscale_TIMESTAMP.tar.gz -C /
#   docker restart headscale headplane
#
# Note : Les clés privées Headscale sont régénérées automatiquement.
#        Les clients VPN devront se ré-enregistrer si les clés changent.
# =============================================================================

set -euo pipefail

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
DATE_DIR=$(date +%Y-%m-%d)

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[0;33m'; BLUE='\033[0;34m'; NC='\033[0m'
log_info()    { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[OK]${NC} $1"; }
log_warn()    { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error()   { echo -e "${RED}[ERROR]${NC} $1"; }

# --- Configuration ---
BACKUP_DIR="${HS_BACKUP_DIR:-/data/backups/headscale}"
HS_DATA_DIR="${HS_DATA_DIR:-/data/headscale}"
HP_DATA_DIR="${HP_DATA_DIR:-/data/headplane}"
HS_CONTAINER="${HS_CONTAINER:-headscale}"
HS_CONFIG_DIR="${HS_CONFIG_DIR:-}"  # Optionnel: répertoire config déployée
RETENTION_DAYS="${HS_RETENTION_DAYS:-30}"

usage() {
    echo "Usage: $0 [--cleanup DAYS] [--list] [--help]"
    exit 0
}

backup_headscale() {
    local outdir="${BACKUP_DIR}/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/headscale_${TIMESTAMP}.tar.gz"

    log_info "Sauvegarde SQLite (online backup)..."
    if docker ps --format '{{.Names}}' | grep -q "^${HS_CONTAINER}$"; then
        # SQLite online backup via headscale container
        docker exec "$HS_CONTAINER" sqlite3 /var/lib/headscale/db.sqlite \
            ".backup /tmp/hs_backup_${TIMESTAMP}.db" 2>/dev/null \
            && docker cp "${HS_CONTAINER}:/tmp/hs_backup_${TIMESTAMP}.db" \
                "${outdir}/db.sqlite" \
            && docker exec "$HS_CONTAINER" rm -f "/tmp/hs_backup_${TIMESTAMP}.db" \
            || {
                log_warn "Backup online échoué, copie directe depuis ${HS_DATA_DIR}..."
                [ -f "${HS_DATA_DIR}/db.sqlite" ] \
                    && cp "${HS_DATA_DIR}/db.sqlite" "${outdir}/db.sqlite" \
                    || log_warn "db.sqlite absent dans ${HS_DATA_DIR}"
            }
    else
        log_warn "Container ${HS_CONTAINER} arrêté, copie directe..."
        [ -f "${HS_DATA_DIR}/db.sqlite" ] \
            && cp "${HS_DATA_DIR}/db.sqlite" "${outdir}/db.sqlite" \
            || log_warn "db.sqlite absent"
    fi

    log_info "Archive → ${outfile}"
    # tmpdir au scope du script (pas "local") pour rester defini quand le
    # trap EXIT s'execute, sinon "set -u" leve "variable sans liaison".
    tmpdir=$(mktemp -d)
    trap "rm -rf '$tmpdir'" EXIT

    # Headscale data (db + clés privées si présentes)
    [ -d "$HS_DATA_DIR" ] && cp -r "$HS_DATA_DIR" "${tmpdir}/headscale" || true
    # Écraser avec le backup cohérent si disponible
    [ -f "${outdir}/db.sqlite" ] \
        && cp "${outdir}/db.sqlite" "${tmpdir}/headscale/db.sqlite" \
        && rm -f "${outdir}/db.sqlite" || true

    # Headplane data (sessions)
    [ -d "$HP_DATA_DIR" ] && cp -r "$HP_DATA_DIR" "${tmpdir}/headplane" || true

    tar czf "$outfile" -C "$tmpdir" .
    chmod 600 "$outfile"
    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Sauvegarde OK (${size})"
}

list_backups() {
    echo -e "${BLUE}=== Sauvegardes Headscale ===${NC}"
    find "$BACKUP_DIR" -name "*.tar.gz" 2>/dev/null | sort | while read -r f; do
        echo "  $(du -sh "$f" | cut -f1)  $f"
    done
}

cleanup_backups() {
    local days="${1:-$RETENTION_DAYS}"
    log_info "Suppression des sauvegardes > ${days} jours..."
    local count=0
    while IFS= read -r -d '' f; do
        rm -f "$f"
        ((count++)) || true
    done < <(find "$BACKUP_DIR" -name "*.tar.gz" -mtime +"$days" -print0 2>/dev/null)
    log_success "${count} fichier(s) supprimé(s)"
}

case "${1:-backup}" in
    --help|-h) usage ;;
    --list)    list_backups ;;
    --cleanup) cleanup_backups "${2:-$RETENTION_DAYS}" ;;
    *)
        log_info "=== Sauvegarde Headscale ${TIMESTAMP} ==="
        mkdir -p "$BACKUP_DIR"
        backup_headscale
        cleanup_backups "$RETENTION_DAYS"
        log_success "=== Sauvegarde terminée ==="
        ;;
esac
