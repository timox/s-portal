#!/bin/bash
# =============================================================================
# Sauvegarde Arbitrage VLAN : decisions instruites et pieces deposees
# =============================================================================
# Usage :
#   ./backup-arbtvlan.sh               # Sauvegarde complete
#   ./backup-arbtvlan.sh --cleanup 30  # Purger > 30 jours
#   ./backup-arbtvlan.sh --list        # Lister les sauvegardes
#
# Donnees sauvegardees :
#   - decisions/  les arbitrages instruits
#   - depot/      les pieces jointes aux arbitrages
#
# Ce sont les SEULES donnees de ce service qui n'existent nulle part ailleurs :
# le code et les fiches de reference vivent dans le depot git. Leur perte serait
# definitive.
#
# Restauration :
#   tar xzf arbtvlan_TIMESTAMP.tar.gz -C /data/vlan/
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
BACKUP_DIR="${ARBTVLAN_BACKUP_DIR:-/save/backups/arbtvlan}"
DATA_DIR="${ARBTVLAN_DATA_DIR:-/data/vlan}"
RETENTION_DAYS="${ARBTVLAN_RETENTION_DAYS:-30}"

usage() { echo "Usage: $0 [--cleanup DAYS] [--list] [--help]"; exit 0; }

check_data() {
    if [ ! -d "$DATA_DIR" ]; then
        log_error "Repertoire de donnees introuvable : ${DATA_DIR}"
        exit 1
    fi
    if [ ! -d "${DATA_DIR}/decisions" ] && [ ! -d "${DATA_DIR}/depot" ]; then
        log_error "Ni ${DATA_DIR}/decisions ni ${DATA_DIR}/depot — rien a sauvegarder"
        exit 1
    fi
}

backup_arbtvlan() {
    local outdir="${BACKUP_DIR}/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/arbtvlan_${TIMESTAMP}.tar.gz"

    local sources=()
    [ -d "${DATA_DIR}/decisions" ] && sources+=("decisions")
    [ -d "${DATA_DIR}/depot" ]     && sources+=("depot")

    log_info "Archive de ${sources[*]} -> ${outfile}"
    tar czf "$outfile" -C "$DATA_DIR" "${sources[@]}"
    chmod 600 "$outfile"

    # Une archive vide n'est pas une sauvegarde. Le service peut legitimement
    # n'avoir aucune decision instruite : on le DIT, au lieu de rapporter un
    # succes qui laisserait croire a une couverture.
    local entries
    entries=$(tar tzf "$outfile" | grep -c -v '/$' || true)
    if [ "$entries" -eq 0 ]; then
        log_warn "Aucun fichier dans l'archive — le service n'a encore rien produit"
    fi

    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Sauvegarde OK (${size}, ${entries} fichier(s))"
}

list_backups() {
    echo -e "${BLUE}=== Sauvegardes Arbitrage VLAN ===${NC}"
    find "$BACKUP_DIR" -name "*.tar.gz" 2>/dev/null | sort | while read -r f; do
        echo "  $(du -sh "$f" | cut -f1)  $f"
    done
}

cleanup_backups() {
    local days="${1:-$RETENTION_DAYS}"
    log_info "Suppression des sauvegardes > ${days} jours..."
    local count=0
    while IFS= read -r -d '' f; do
        rm -f "$f"; ((count++)) || true
    done < <(find "$BACKUP_DIR" -name "*.tar.gz" -mtime +"$days" -print0 2>/dev/null)
    log_success "${count} fichier(s) supprime(s)"
}

case "${1:-backup}" in
    --help|-h) usage ;;
    --list)    list_backups ;;
    --cleanup) cleanup_backups "${2:-$RETENTION_DAYS}" ;;
    *)
        log_info "=== Sauvegarde Arbitrage VLAN ${TIMESTAMP} ==="
        mkdir -p "$BACKUP_DIR"
        check_data
        backup_arbtvlan
        cleanup_backups "$RETENTION_DAYS"
        log_success "=== Sauvegarde terminee ==="
        ;;
esac
