#!/bin/bash
# =============================================================================
# Sauvegarde MSS (ANSSI compliance) : dump PostgreSQL
# =============================================================================
# Usage :
#   ./backup-mss.sh              # Sauvegarde complete
#   ./backup-mss.sh --cleanup 30 # Purger sauvegardes > 30 jours
#   ./backup-mss.sh --list       # Lister les sauvegardes
#
# Donnees sauvegardees :
#   - Dump SQL de anssi_compliance (mesures, analyses, scores, regles)
#   - Archive tar.gz des documents (/data/ssi-example/data + /docs)
#
# Restauration :
#   # DB :
#   gunzip -c mss_TIMESTAMP.sql.gz | docker exec -i anssi-postgres \
#     psql -U anssi anssi_compliance
#   # Docs :
#   tar -xzf mss-docs_TIMESTAMP.tar.gz -C /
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
BACKUP_DIR="${MSS_BACKUP_DIR:-/data/backups/mss}"
PG_CONTAINER="${MSS_PG_CONTAINER:-anssi-postgres}"
PG_USER="${MSS_PG_USER:-anssi}"
PG_DB="${MSS_PG_DB:-anssi_compliance}"
RETENTION_DAYS="${MSS_RETENTION_DAYS:-30}"
# Chemins des documents (export_mss, referentiel, docs markdown...) a archiver
MSS_DATA_DIR="${MSS_DATA_DIR:-/data/ssi-example/data}"
MSS_DOCS_DIR="${MSS_DOCS_DIR:-/data/ssi-example/docs}"

# --- Fonctions ---

usage() {
    echo "Usage: $0 [--cleanup DAYS] [--list] [--help]"
    echo "  (sans argument)   Sauvegarde complete"
    echo "  --cleanup DAYS    Supprimer les sauvegardes de plus de DAYS jours"
    echo "  --list            Lister les sauvegardes existantes"
    exit 0
}

check_container() {
    if ! docker ps --format '{{.Names}}' | grep -q "^${PG_CONTAINER}$"; then
        log_error "Container ${PG_CONTAINER} non trouve ou arrete"
        exit 1
    fi
}

backup_postgres() {
    local outdir="${BACKUP_DIR}/db/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/mss_${TIMESTAMP}.sql.gz"

    log_info "Dump PostgreSQL → ${outfile}"
    docker exec "$PG_CONTAINER" pg_dump -U "$PG_USER" "$PG_DB" | gzip > "$outfile"
    chmod 600 "$outfile"
    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Dump OK (${size})"
}

backup_documents() {
    local outdir="${BACKUP_DIR}/docs/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/mss-docs_${TIMESTAMP}.tar.gz"

    local paths=()
    [ -d "$MSS_DATA_DIR" ] && paths+=("$MSS_DATA_DIR")
    [ -d "$MSS_DOCS_DIR" ] && paths+=("$MSS_DOCS_DIR")
    if [ ${#paths[@]} -eq 0 ]; then
        log_warn "Pas de repertoires documents a archiver (MSS_DATA_DIR/MSS_DOCS_DIR absents)"
        return 0
    fi

    log_info "Archive documents → ${outfile}"
    tar -czf "$outfile" --absolute-names "${paths[@]}" 2>/dev/null
    chmod 600 "$outfile"
    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Archive OK (${size})"
}

list_backups() {
    echo -e "${BLUE}=== Sauvegardes MSS ===${NC}"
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
    done < <(find "$BACKUP_DIR" \( -name "*.sql.gz" -o -name "*.tar.gz" \) -mtime +"$days" -print0 2>/dev/null)
    log_success "${count} fichier(s) supprime(s)"
}

# --- Main ---
case "${1:-backup}" in
    --help|-h) usage ;;
    --list)    list_backups ;;
    --cleanup) cleanup_backups "${2:-$RETENTION_DAYS}" ;;
    *)
        log_info "=== Sauvegarde MSS ${TIMESTAMP} ==="
        mkdir -p "$BACKUP_DIR"
        check_container
        backup_postgres
        backup_documents
        cleanup_backups "$RETENTION_DAYS"
        log_success "=== Sauvegarde terminee ==="
        ;;
esac
