#!/bin/bash
# =============================================================================
# Sauvegarde Etherpad : DirtyDB (contenu des pads) + donnees de travail
# =============================================================================
# Usage :
#   ./backup-etherpad.sh               # Sauvegarde complete
#   ./backup-etherpad.sh --cleanup 30  # Purger > 30 jours
#   ./backup-etherpad.sh --list        # Lister les sauvegardes
#
# Donnees sauvegardees :
#   - var/dirty.db            DirtyDB : TOUT le contenu des pads (texte,
#                              historique des revisions, auteurs). C'est
#                              l'unique base de donnees d'Etherpad (mono-
#                              container, pas de service DB separe) — sans
#                              elle, aucun pad n'est recuperable.
#   - var/installed_plugins.json, var/update-state.json, var/js/
#                              cache/etat des plugins, reproductible au
#                              redemarrage mais copie pour completude (faible
#                              volume).
#
# NON sauvegarde, deliberement :
#   - config/settings.json, config/APIKEY.txt  rendus par Ansible depuis
#     l'inventaire (secret OIDC, cle API) — reproductibles par un
#     `ansible-playbook deploy-etherpad.yml`, jamais une source de verite.
#
# Restauration :
#   tar xzf etherpad_TIMESTAMP.tar.gz -C /data/etherpad/
#   docker restart etherpad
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
BACKUP_DIR="${ETHERPAD_BACKUP_DIR:-/save/backups/etherpad}"
DATA_PATH="${ETHERPAD_DATA_PATH:-/data/etherpad}"
RETENTION_DAYS="${ETHERPAD_RETENTION_DAYS:-30}"

usage() { echo "Usage: $0 [--cleanup DAYS] [--list] [--help]"; exit 0; }

check_data() {
    if [ ! -d "$DATA_PATH" ]; then
        log_error "Repertoire de donnees introuvable : ${DATA_PATH}"
        exit 1
    fi
    if [ ! -f "${DATA_PATH}/var/dirty.db" ]; then
        log_error "DirtyDB introuvable : ${DATA_PATH}/var/dirty.db"
        exit 1
    fi
}

backup_etherpad() {
    local outdir="${BACKUP_DIR}/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/etherpad_${TIMESTAMP}.tar.gz"

    tmpdir=$(mktemp -d)
    trap "rm -rf '$tmpdir'" EXIT

    # DirtyDB est un fichier plat (pas un moteur SQL) : pas de mode ".backup"
    # coherent disponible. Etherpad l'ecrit en append + flush periodique ; une
    # copie brute pendant une ecriture est le meme risque qu'accepte deja
    # pingvin pour son WAL SQLite en l'absence de sqlite3 — inevitable sans
    # arreter le service, non traite ici pour rester coherent avec le reste
    # du projet (aucune sauvegarde ne stoppe son service).
    log_info "Copie de var/ (DirtyDB + etat plugins)..."
    cp -a "${DATA_PATH}/var" "${tmpdir}/"

    log_info "Archive -> ${outfile}"
    tar czf "$outfile" -C "$tmpdir" .
    chmod 600 "$outfile"

    # Une archive qui ne contient pas la base n'est pas une sauvegarde : on le
    # verifie plutot que de rapporter un succes sur un fichier vide.
    #
    # `grep -c` et NON `grep -q` : sous `set -o pipefail`, grep -q sort des la
    # premiere correspondance, tar recoit un SIGPIPE (rc 141) et le pipeline
    # est declare en echec — la verification annoncait alors « base absente »
    # alors que la base etait bien la. grep -c lit tout le flux, pas de
    # SIGPIPE.
    local found
    found=$(tar tzf "$outfile" | grep -c 'dirty.db' || true)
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
    echo -e "${BLUE}=== Sauvegardes Etherpad ===${NC}"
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
        log_info "=== Sauvegarde Etherpad ${TIMESTAMP} ==="
        mkdir -p "$BACKUP_DIR"
        check_data
        backup_etherpad
        cleanup_backups "$RETENTION_DAYS"
        log_success "=== Sauvegarde terminee ==="
        ;;
esac
