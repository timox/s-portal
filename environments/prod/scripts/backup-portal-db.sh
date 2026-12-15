#!/bin/bash
# =============================================================================
# Sauvegarde de la base du PORTAIL (pomeguac-postgres)
# =============================================================================
# Usage :
#   ./backup-portal-db.sh               # Sauvegarde complete
#   ./backup-portal-db.sh --cleanup 30  # Purger > 30 jours
#   ./backup-portal-db.sh --list        # Lister les sauvegardes
#
# Ce que porte cette base, et pourquoi sa perte serait la plus lourde du parc :
#   - pomeguac_credential_account / _binding  les identifiants d'acces des
#       utilisateurs (le SECRET, lui, est dans OpenBao — cette base porte le
#       lien, le compte et son etat)
#   - pomeguac_connection_ownership           qui a droit a quelle connexion
#   - pomeguac_connection_pack_*              les paquets de connexions
#   - pomeguac_bastion_assignment             les affectations de navigateur confine
#   - pomeguac_settings                       les reglages du portail (seuils de
#       session, affichage) — modifies depuis l'interface, donc ABSENTS d'Ansible
#   - pomeguac_schema_version                 la version de schema
#
# Une reconstruction sans cette base rendrait un portail qui demarre et ne sait
# plus qui a droit a quoi.
#
# Restauration :
#   gunzip -c portal-db_TIMESTAMP.sql.gz | docker exec -i pomeguac-postgres \
#       psql -U pomeguac -d pomeguac_portal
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
BACKUP_DIR="${PORTAL_DB_BACKUP_DIR:-/save/backups/portal-db}"
PG_CONTAINER="${PORTAL_DB_CONTAINER:-pomeguac-postgres}"
PG_USER="${PORTAL_DB_USER:-pomeguac}"
PG_DB="${PORTAL_DB_NAME:-pomeguac_portal}"
RETENTION_DAYS="${PORTAL_DB_RETENTION_DAYS:-30}"

usage() { echo "Usage: $0 [--cleanup DAYS] [--list] [--help]"; exit 0; }

check_container() {
    if ! docker ps --format '{{.Names}}' | grep -q "^${PG_CONTAINER}$"; then
        log_error "Conteneur ${PG_CONTAINER} non trouve ou arrete"
        exit 1
    fi
}

backup_portal_db() {
    local outdir="${BACKUP_DIR}/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/portal-db_${TIMESTAMP}.sql.gz"

    log_info "pg_dump de ${PG_DB}..."
    # `set -o pipefail` est actif : un echec de pg_dump fait echouer la ligne
    # entiere, il ne peut pas produire une archive gzip vide en silence.
    docker exec "$PG_CONTAINER" pg_dump -U "$PG_USER" "$PG_DB" | gzip > "$outfile"
    chmod 600 "$outfile"

    # --- Verifications : une sauvegarde qui se declare reussie sans contenu
    # exploitable est pire que pas de sauvegarde du tout. ---

    # 1. L'archive est-elle un gzip intact ?
    if ! gzip -t "$outfile" 2>/dev/null; then
        log_error "Archive gzip corrompue — sauvegarde invalide"
        rm -f "$outfile"; exit 1
    fi

    # 2. Contient-elle un schema ? `grep -c` et NON `grep -q` : sous pipefail,
    #    grep -q sort a la premiere correspondance, zcat recoit un SIGPIPE et le
    #    pipeline est declare en echec alors que tout va bien.
    local tables
    tables=$(zcat "$outfile" | grep -c '^CREATE TABLE' || true)
    if [ "$tables" -eq 0 ]; then
        log_error "Dump sans aucune table — sauvegarde invalide"
        rm -f "$outfile"; exit 1
    fi

    # 3. La table de version de schema doit y etre : sa presence distingue un
    #    dump du portail d'un dump vide ou d'une autre base.
    local marker
    marker=$(zcat "$outfile" | grep -c 'pomeguac_schema_version' || true)
    if [ "$marker" -eq 0 ]; then
        log_error "Dump sans pomeguac_schema_version — base inattendue"
        rm -f "$outfile"; exit 1
    fi

    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Sauvegarde OK (${size}, ${tables} tables)"
}

list_backups() {
    echo -e "${BLUE}=== Sauvegardes base du portail ===${NC}"
    find "$BACKUP_DIR" -name "*.sql.gz" 2>/dev/null | sort | while read -r f; do
        echo "  $(du -sh "$f" | cut -f1)  $f"
    done
}

cleanup_backups() {
    local days="${1:-$RETENTION_DAYS}"
    log_info "Suppression des sauvegardes > ${days} jours..."
    local count=0
    while IFS= read -r -d '' f; do
        rm -f "$f"; ((count++)) || true
    done < <(find "$BACKUP_DIR" -name "*.sql.gz" -mtime +"$days" -print0 2>/dev/null)
    log_success "${count} fichier(s) supprime(s)"
}

case "${1:-backup}" in
    --help|-h) usage ;;
    --list)    list_backups ;;
    --cleanup) cleanup_backups "${2:-$RETENTION_DAYS}" ;;
    *)
        log_info "=== Sauvegarde base du portail ${TIMESTAMP} ==="
        mkdir -p "$BACKUP_DIR"
        check_container
        backup_portal_db
        cleanup_backups "$RETENTION_DAYS"
        log_success "=== Sauvegarde terminee ==="
        ;;
esac
