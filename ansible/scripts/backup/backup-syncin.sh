#!/bin/bash
# =============================================================================
# Sauvegarde Sync-in : dump MariaDB
# =============================================================================
# Usage :
#   ./backup-syncin.sh              # Sauvegarde complete
#   ./backup-syncin.sh --cleanup 30 # Purger sauvegardes > 30 jours
#   ./backup-syncin.sh --list       # Lister les sauvegardes
#
# Donnees sauvegardees :
#   - Dump SQL de la base Sync-in (MariaDB)
#
# Restauration :
#   docker exec -i syncin-db mariadb -u root -p"$PASSWORD" syncin \
#     < syncin_TIMESTAMP.sql
# =============================================================================

set -euo pipefail

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
DATE_DIR=$(date +%Y-%m-%d)

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[0;33m'; BLUE='\033[0;34m'; NC='\033[0m'
log_info()    { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[OK]${NC} $1"; }
log_warn()    { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error()   { echo -e "${RED}[ERROR]${NC} $1"; }

# --- Configuration (overridable via env) ---
BACKUP_DIR="${SYNCIN_BACKUP_DIR:-/data/backups/syncin}"
DB_CONTAINER="${SYNCIN_DB_CONTAINER:-syncin-db}"
DB_USER="${SYNCIN_DB_USER:-root}"
DB_PASSWORD="${SYNCIN_DB_ROOT_PASSWORD:-}"
DB_NAME="${SYNCIN_DB_NAME:-syncin}"
RETENTION_DAYS="${SYNCIN_RETENTION_DAYS:-30}"

# --- Fonctions ---

usage() {
    echo "Usage: $0 [--cleanup DAYS] [--list] [--help]"
    echo "  (sans argument)   Sauvegarde complete"
    echo "  --cleanup DAYS    Supprimer les sauvegardes de plus de DAYS jours"
    echo "  --list            Lister les sauvegardes existantes"
    exit 0
}

check_container() {
    if ! docker ps --format '{{.Names}}' | grep -q "^${DB_CONTAINER}$"; then
        log_error "Container ${DB_CONTAINER} non trouve ou arrete"
        exit 1
    fi
}

backup_mariadb() {
    local outdir="${BACKUP_DIR}/db/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/syncin_${TIMESTAMP}.sql.gz"

    log_info "Dump MariaDB → ${outfile}"
    docker exec "$DB_CONTAINER" mariadb-dump -u "$DB_USER" \
        ${DB_PASSWORD:+-p"$DB_PASSWORD"} --all-databases | gzip > "$outfile"
    chmod 600 "$outfile"
    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Dump OK (${size})"
}

list_backups() {
    echo -e "${BLUE}=== Sauvegardes Sync-in ===${NC}"
    find "$BACKUP_DIR" -name "*.sql.gz" 2>/dev/null \
        | sort | while read -r f; do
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
    done < <(find "$BACKUP_DIR" -name "*.sql.gz" -mtime +"$days" -print0 2>/dev/null)
    log_success "${count} fichier(s) supprime(s)"
}

# --- Main ---
case "${1:-backup}" in
    --help|-h) usage ;;
    --list)    list_backups ;;
    --cleanup) cleanup_backups "${2:-$RETENTION_DAYS}" ;;
    *)
        log_info "=== Sauvegarde Sync-in ${TIMESTAMP} ==="
        mkdir -p "$BACKUP_DIR"
        check_container
        backup_mariadb
        cleanup_backups "$RETENTION_DAYS"
        log_success "=== Sauvegarde terminee ==="
        ;;
esac
