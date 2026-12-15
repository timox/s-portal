#!/bin/bash
# =============================================================================
# Sauvegarde Pingvin Share : base SQLite + fichiers partages + images
# =============================================================================
# Usage :
#   ./backup-pingvin.sh               # Sauvegarde complete
#   ./backup-pingvin.sh --cleanup 30  # Purger > 30 jours
#   ./backup-pingvin.sh --list        # Lister les sauvegardes
#
# Donnees sauvegardees :
#   - data/pingvin-share.db  base SQLite : comptes, partages, ET LA
#                            CONFIGURATION OIDC, qui n'existe nulle part
#                            ailleurs (saisie dans l'UI, pas dans Ansible)
#   - data/uploads/          fichiers deposes
#   - images/                images de l'interface
#
# NON sauvegarde, deliberement :
#   - clamav/  ~168 Mio de signatures antivirus, retelechargeables par
#              freshclam. Les archiver chaque nuit couterait 100 fois la
#              taille des donnees utiles pour zero valeur de restauration.
#
# Restauration :
#   tar xzf pingvin_TIMESTAMP.tar.gz -C /data/pingvin-share/
#   docker restart pingvin-share-x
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
BACKUP_DIR="${PINGVIN_BACKUP_DIR:-/save/backups/pingvin}"
DATA_PATH="${PINGVIN_DATA_PATH:-/data/pingvin-share}"
RETENTION_DAYS="${PINGVIN_RETENTION_DAYS:-30}"

usage() { echo "Usage: $0 [--cleanup DAYS] [--list] [--help]"; exit 0; }

check_data() {
    if [ ! -d "$DATA_PATH" ]; then
        log_error "Repertoire de donnees introuvable : ${DATA_PATH}"
        exit 1
    fi
    if [ ! -f "${DATA_PATH}/data/pingvin-share.db" ]; then
        log_error "Base SQLite introuvable : ${DATA_PATH}/data/pingvin-share.db"
        exit 1
    fi
}

backup_pingvin() {
    local outdir="${BACKUP_DIR}/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/pingvin_${TIMESTAMP}.tar.gz"

    tmpdir=$(mktemp -d)
    trap "rm -rf '$tmpdir'" EXIT
    mkdir -p "${tmpdir}/data"

    # Copie COHERENTE de la base, meme si l'application ecrit pendant ce temps.
    # `.backup` de SQLite prend un verrou de lecture et suit les ecritures ; un
    # `cp` brut peut capturer un fichier a moitie ecrit, restaurable en apparence
    # et corrompu en pratique.
    log_info "Sauvegarde SQLite (online backup)..."
    if command -v sqlite3 >/dev/null 2>&1; then
        sqlite3 "${DATA_PATH}/data/pingvin-share.db" \
            ".backup '${tmpdir}/data/pingvin-share.db'"
    else
        log_warn "sqlite3 absent : copie du fichier ET de son journal WAL"
        cp -a "${DATA_PATH}/data/pingvin-share.db"* "${tmpdir}/data/" 2>/dev/null || \
            cp -a "${DATA_PATH}/data/pingvin-share.db" "${tmpdir}/data/"
    fi

    log_info "Copie des fichiers partages et des images..."
    [ -d "${DATA_PATH}/data/uploads" ] && cp -a "${DATA_PATH}/data/uploads" "${tmpdir}/data/"
    [ -d "${DATA_PATH}/images" ]       && cp -a "${DATA_PATH}/images"       "${tmpdir}/"

    log_info "Archive -> ${outfile}"
    tar czf "$outfile" -C "$tmpdir" .
    chmod 600 "$outfile"

    # Une archive qui ne contient pas la base n'est pas une sauvegarde : on le
    # verifie plutot que de rapporter un succes sur un fichier vide.
    #
    # `grep -c` et NON `grep -q` : sous `set -o pipefail`, grep -q sort des la
    # premiere correspondance, tar recoit un SIGPIPE (rc 141) et le pipeline est
    # declare en echec — la verification annoncait alors « base absente » alors
    # que la base etait bien la. grep -c lit tout le flux, pas de SIGPIPE.
    local found
    found=$(tar tzf "$outfile" | grep -c 'pingvin-share.db' || true)
    if [ "$found" -eq 0 ]; then
        log_error "Archive produite SANS la base — sauvegarde invalide"
        rm -f "$outfile"
        exit 1
    fi

    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Sauvegarde OK (${size})"
}

list_backups() {
    echo -e "${BLUE}=== Sauvegardes Pingvin ===${NC}"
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
        log_info "=== Sauvegarde Pingvin ${TIMESTAMP} ==="
        mkdir -p "$BACKUP_DIR"
        check_data
        backup_pingvin
        cleanup_backups "$RETENTION_DAYS"
        log_success "=== Sauvegarde terminee ==="
        ;;
esac
