#!/bin/bash
# =============================================================================
# Sauvegarde Guacamole : dump PostgreSQL + fichiers drive utilisateurs
# =============================================================================
# Usage :
#   ./backup-guacamole.sh              # Sauvegarde complète
#   ./backup-guacamole.sh --cleanup 30 # Purger sauvegardes > 30 jours
#   ./backup-guacamole.sh --list       # Lister les sauvegardes
#
# Données sauvegardées :
#   - Dump SQL de guacamole_db (connexions, utilisateurs, permissions)
#   - /data/guacamole/drive/ (fichiers partagés sessions RDP)
#
# Restauration :
#   docker exec -i guacamole-postgres psql -U guacamole_user guacamole_db \
#     < guacamole_TIMESTAMP.sql
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
DATE_DIR=$(date +%Y-%m-%d)

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[0;33m'; BLUE='\033[0;34m'; NC='\033[0m'
log_info()    { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[OK]${NC} $1"; }
log_warn()    { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error()   { echo -e "${RED}[ERROR]${NC} $1"; }

# --- Configuration (overridable via env) ---
BACKUP_DIR="${GUAC_BACKUP_DIR:-/data/backups/guacamole}"
DRIVE_DIR="${GUAC_DRIVE_DIR:-/data/guacamole/drive}"
PG_CONTAINER="${GUAC_PG_CONTAINER:-guacamole-postgres}"
PG_USER="${GUAC_PG_USER:-guacamole_user}"
PG_DB="${GUAC_PG_DB:-guacamole_db}"
RETENTION_DAYS="${GUAC_RETENTION_DAYS:-30}"

# --- Fonctions ---

usage() {
    echo "Usage: $0 [--cleanup DAYS] [--list] [--help]"
    echo "  (sans argument)   Sauvegarde complète"
    echo "  --cleanup DAYS    Supprimer les sauvegardes de plus de DAYS jours"
    echo "  --list            Lister les sauvegardes existantes"
    exit 0
}

check_container() {
    if ! docker ps --format '{{.Names}}' | grep -q "^${PG_CONTAINER}$"; then
        log_error "Container ${PG_CONTAINER} non trouvé ou arrêté"
        exit 1
    fi
}

backup_postgres() {
    local outdir="${BACKUP_DIR}/db/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/guacamole_${TIMESTAMP}.sql.gz"

    log_info "Dump PostgreSQL → ${outfile}"
    docker exec "$PG_CONTAINER" pg_dump -U "$PG_USER" "$PG_DB" | gzip > "$outfile"
    chmod 600 "$outfile"
    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Dump OK (${size})"
}

backup_drive() {
    if [ ! -d "$DRIVE_DIR" ]; then
        log_warn "Répertoire drive absent : ${DRIVE_DIR} (ignoré)"
        return
    fi
    local outdir="${BACKUP_DIR}/drive/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/guacamole_drive_${TIMESTAMP}.tar.gz"

    log_info "Archive drive → ${outfile}"
    tar czf "$outfile" -C "$(dirname "$DRIVE_DIR")" "$(basename "$DRIVE_DIR")"
    chmod 600 "$outfile"
    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Drive OK (${size})"
}

list_backups() {
    echo -e "${BLUE}=== Sauvegardes Guacamole ===${NC}"
    find "$BACKUP_DIR" -name "*.sql.gz" -o -name "*.tar.gz" 2>/dev/null \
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
    done < <(find "$BACKUP_DIR" \( -name "*.sql.gz" -o -name "*.tar.gz" \) \
        -mtime +"$days" -print0 2>/dev/null)
    log_success "${count} fichier(s) supprimé(s)"
}

# --- Main ---
case "${1:-backup}" in
    --help|-h) usage ;;
    --list)    list_backups ;;
    --cleanup) cleanup_backups "${2:-$RETENTION_DAYS}" ;;
    *)
        log_info "=== Sauvegarde Guacamole ${TIMESTAMP} ==="
        mkdir -p "$BACKUP_DIR"
        check_container
        backup_postgres
        backup_drive
        cleanup_backups "$RETENTION_DAYS"
        log_success "=== Sauvegarde terminée ==="
        ;;
esac
