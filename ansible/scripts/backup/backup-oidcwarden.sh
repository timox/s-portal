#!/bin/bash
# =============================================================================
# Sauvegarde du coffre-fort OIDCWarden (Vaultwarden) : base SQLite + secrets
# =============================================================================
# Usage :
#   ./backup-oidcwarden.sh               # Sauvegarde complete
#   ./backup-oidcwarden.sh --cleanup 30  # Purger > 30 jours
#   ./backup-oidcwarden.sh --list        # Lister les sauvegardes
#
# -----------------------------------------------------------------------------
# REECRIT LE 23/08/2026 — la version precedente produisait des archives INUTILES.
#
# Elle tentait `docker exec <conteneur> sqlite3 ... .backup`, mais sqlite3 est
# ABSENT de l'image `timshel/oidcwarden`. Elle retombait donc sur son plan B :
# `docker exec cp db.sqlite3`. Or la base est en mode WAL — les ecritures vont
# d'abord dans `db.sqlite3-wal` et ne sont fusionnees dans le fichier principal
# qu'au checkpoint. Copier `db.sqlite3` seul, c'est copier l'etat du dernier
# checkpoint.
#
# Constat du 23/08/2026 sur 10.0.1.88 :
#   db.sqlite3      2 035 712 o   dernier ecrit le 27/07/2026 01:49
#   db.sqlite3-wal    667 472 o   dernier ecrit le 19/08/2026 09:27
# Les archives des 21, 22 et 23 aout portaient toutes le MEME md5 que ce fichier
# fige du 27/07, pendant que le journal affichait « Sauvegarde OK » chaque nuit.
#
# CE QUE CELA A REELLEMENT COUTE, mesure et non suppose : la comparaison table
# par table entre l'archive figee et la base vivante ne montre que deux ecarts —
# `devices` 14 -> 16 (deux enregistrements d'appareil) et `sso_auth` 1 -> 0 (une
# ligne transitoire). Les 1 525 entrees de coffre etaient identiques. La perte
# potentielle etait donc FAIBLE, parce que le coffre a peu servi sur la periode.
#
# Ce qui etait grave, c'est le MECANISME, pas le dommage constate : toute
# modification faite apres le dernier checkpoint restait dans le WAL et
# n'apparaissait dans aucune archive. Le jour ou le coffre sert vraiment, la
# meme sauvegarde aurait rendu une base amputee, sans qu'aucun journal ne le
# signale.
#
# Deux corrections :
#   1. le `.backup` SQLite se fait depuis l'HOTE (sqlite3 y est present), sur le
#      repertoire monte — il fusionne le WAL et rend un fichier coherent ;
#   2. `rsa_key.pem` entre au perimetre. C'est la cle de signature des jetons :
#      sans elle, une restauration invalide toutes les sessions.
# -----------------------------------------------------------------------------
#
# Donnees sauvegardees :
#   - db.sqlite3     coffres chiffres, comptes, organisations (WAL fusionne)
#   - rsa_key.pem    cle de signature des jetons du serveur
#   - attachments/   pieces jointes
#   - sends/         envois ephemeres (si presents)
#   - config.json    configuration d'execution (si presente)
#
# NON sauvegarde, deliberement : icon_cache/ (retelechargeable) et tmp/.
#
# Restauration :
#   tar xzf vaultwarden_TIMESTAMP.tar.gz -C /data/vaultwarden/
#   docker restart vaultwarden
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
BACKUP_DIR="${VW_BACKUP_DIR:-/save/backups/oidcwarden}"
DATA_DIR="${VW_DATA_DIR:-/data/vaultwarden}"
RETENTION_DAYS="${VW_RETENTION_DAYS:-30}"

usage() { echo "Usage: $0 [--cleanup DAYS] [--list] [--help]"; exit 0; }

check_prereqs() {
    if [ ! -f "${DATA_DIR}/db.sqlite3" ]; then
        log_error "Base introuvable : ${DATA_DIR}/db.sqlite3"
        exit 1
    fi
    if ! command -v sqlite3 >/dev/null 2>&1; then
        log_error "sqlite3 absent de l'hote — indispensable pour fusionner le WAL"
        exit 1
    fi
}

backup_vault() {
    local outdir="${BACKUP_DIR}/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/vaultwarden_${TIMESTAMP}.tar.gz"

    tmpdir=$(mktemp -d)
    trap "rm -rf '$tmpdir'" EXIT

    # `.backup` prend un verrou de lecture, suit les ecritures en cours et
    # FUSIONNE LE WAL : c'est ce qui manquait a la version precedente.
    log_info "Sauvegarde SQLite depuis l'hote (WAL fusionne)..."
    sqlite3 "${DATA_DIR}/db.sqlite3" ".backup '${tmpdir}/db.sqlite3'"

    # La copie doit etre exploitable, pas seulement presente.
    local integrity
    integrity=$(sqlite3 "${tmpdir}/db.sqlite3" 'pragma integrity_check' 2>&1 | head -1)
    if [ "$integrity" != "ok" ]; then
        log_error "Copie corrompue (integrity_check : ${integrity})"
        rm -f "$outfile"; exit 1
    fi
    local tables
    tables=$(sqlite3 "${tmpdir}/db.sqlite3" "select count(*) from sqlite_master where type='table'")
    if [ "$tables" -eq 0 ]; then
        log_error "Copie sans aucune table — sauvegarde invalide"
        exit 1
    fi

    log_info "Copie des secrets et des pieces jointes..."
    for item in rsa_key.pem attachments sends config.json; do
        [ -e "${DATA_DIR}/${item}" ] && cp -a "${DATA_DIR}/${item}" "${tmpdir}/"
    done

    log_info "Archive -> ${outfile}"
    tar czf "$outfile" -C "$tmpdir" .
    chmod 600 "$outfile"

    # Verification finale. `grep -c` et NON `grep -q` : sous pipefail, grep -q
    # sort a la premiere correspondance, tar recoit un SIGPIPE et le pipeline est
    # declare en echec alors que le contenu est bon.
    local has_db has_key
    has_db=$(tar tzf "$outfile" | grep -c 'db.sqlite3' || true)
    has_key=$(tar tzf "$outfile" | grep -c 'rsa_key.pem' || true)
    if [ "$has_db" -eq 0 ]; then
        log_error "Archive SANS la base — sauvegarde invalide"
        rm -f "$outfile"; exit 1
    fi
    [ "$has_key" -eq 0 ] && log_warn "rsa_key.pem absent : une restauration invaliderait les sessions"

    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Sauvegarde OK (${size}, ${tables} tables, integrite verifiee)"
}

list_backups() {
    echo -e "${BLUE}=== Sauvegardes du coffre-fort ===${NC}"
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
        log_info "=== Sauvegarde coffre-fort ${TIMESTAMP} ==="
        mkdir -p "$BACKUP_DIR"
        check_prereqs
        backup_vault
        cleanup_backups "$RETENTION_DAYS"
        log_success "=== Sauvegarde terminee ==="
        ;;
esac
