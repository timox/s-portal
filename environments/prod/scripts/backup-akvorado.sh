#!/bin/bash
# =============================================================================
# Sauvegarde de la CONFIGURATION d'Akvorado (pas des flux)
# =============================================================================
# Usage :
#   ./backup-akvorado.sh              # Sauvegarde
#   ./backup-akvorado.sh --cleanup 30 # Purger les sauvegardes > 30 jours
#   ./backup-akvorado.sh --list       # Lister les sauvegardes
#
# Donnees sauvegardees :
#   - config/*.yaml           configuration Akvorado, dont networks.yaml genere
#                             depuis phpIPAM (regenerable, mais on veut pouvoir
#                             restaurer un etat date)
#   - docker-compose.yml      definition des services
#   - console.sqlite          filtres enregistres par les utilisateurs — la
#                             SEULE donnee de cette VM qui n'existe nulle part
#                             ailleurs
#
# CE QUI N'EST PAS SAUVEGARDE, ET POURQUOI :
#   - les flux ClickHouse : donnee d'observation, volumineuse, a duree de vie
#     bornee (15 j en brut) et non reconstituable de toute facon — une
#     restauration ne rendrait pas les flux perdus pendant la panne. Voir
#     docs/01-guide-admin/AKVORADO-EXPLOITATION.md pour le dimensionnement et
#     la purge.
#   - Kafka : tampon de 24 h, sans valeur hors ligne.
#   - les bases GeoIP : retelechargeables depuis MaxMind par le role Ansible.
#
# Restauration :
#   tar xzf akvorado_TIMESTAMP.tar.gz -C /tmp/restore
#   puis recopier les fichiers voulus et relancer deploy-akvorado.yml
# =============================================================================

set -euo pipefail

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
DATE_DIR=$(date +%Y-%m-%d)

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[0;33m'; BLUE='\033[0;34m'; NC='\033[0m'
log_info()    { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[OK]${NC} $1"; }
log_warn()    { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error()   { echo -e "${RED}[ERROR]${NC} $1"; }

BACKUP_DIR="${AKVORADO_BACKUP_DIR:-/data/backups/akvorado}"
PROJECT_DIR="${PROJECT_DIR:-/data/pomeguac}"
AKVORADO_DIR="${AKVORADO_DIR:-/data/akvorado}"
CONFIG_DIR="${PROJECT_DIR}/environments/prod/akvorado"
CONSOLE_DB="${AKVORADO_CONSOLE_DB:-${AKVORADO_DIR}/console-db/console.sqlite}"
RETENTION_DAYS="${AKVORADO_RETENTION_DAYS:-30}"

# --- Sous-commandes ---------------------------------------------------------

if [ "${1:-}" = "--list" ]; then
    find "$BACKUP_DIR" -name 'akvorado_*.tar.gz' -printf '%TY-%Tm-%Td %TH:%TM  %10s  %p\n' 2>/dev/null | sort || {
        log_warn "Aucune sauvegarde dans $BACKUP_DIR"; exit 0; }
    exit 0
fi

if [ "${1:-}" = "--cleanup" ]; then
    jours="${2:-$RETENTION_DAYS}"
    n=$(find "$BACKUP_DIR" -name 'akvorado_*.tar.gz' -mtime "+$jours" -print -delete 2>/dev/null | wc -l)
    log_success "$n sauvegarde(s) de plus de $jours jours supprimee(s)"
    exit 0
fi

# --- Sauvegarde -------------------------------------------------------------

DEST="${BACKUP_DIR}/${DATE_DIR}"
mkdir -p "$DEST"
TRAVAIL=$(mktemp -d)
# shellcheck disable=SC2064
trap "rm -rf '$TRAVAIL'" EXIT

log_info "Sauvegarde de la configuration Akvorado"

# 1. Configuration et compose. Absents = anomalie, pas un cas tolerable :
#    sans eux l'archive n'a aucune valeur.
if [ ! -d "${CONFIG_DIR}/config" ]; then
    log_error "Repertoire de configuration introuvable : ${CONFIG_DIR}/config"
    exit 1
fi
mkdir -p "${TRAVAIL}/akvorado"
cp -a "${CONFIG_DIR}/config" "${TRAVAIL}/akvorado/"
[ -f "${CONFIG_DIR}/docker-compose.yml" ] && cp -a "${CONFIG_DIR}/docker-compose.yml" "${TRAVAIL}/akvorado/"
[ -d "${CONFIG_DIR}/scripts" ] && cp -a "${CONFIG_DIR}/scripts" "${TRAVAIL}/akvorado/"

nb_yaml=$(find "${TRAVAIL}/akvorado/config" -name '*.yaml' | wc -l)
if [ "$nb_yaml" -eq 0 ]; then
    log_error "Aucun fichier de configuration copie — abandon"
    exit 1
fi
log_success "${nb_yaml} fichier(s) de configuration"

# 2. Base de la console. `sqlite3 .backup` prend un instantane coherent meme si
#    la console ecrit pendant ce temps. Une simple copie du fichier ne le
#    garantit pas — c'est exactement ce qui a rendu muette la sauvegarde
#    d'OIDCWarden pendant deux semaines.
if [ -f "$CONSOLE_DB" ]; then
    if ! command -v sqlite3 >/dev/null 2>&1; then
        log_error "sqlite3 absent : impossible de sauvegarder ${CONSOLE_DB} de facon coherente"
        exit 1
    fi
    sqlite3 "$CONSOLE_DB" ".backup '${TRAVAIL}/akvorado/console.sqlite'"
    # On verifie ce qu'on vient d'ecrire, on ne le suppose pas.
    if [ "$(sqlite3 "${TRAVAIL}/akvorado/console.sqlite" 'PRAGMA integrity_check;')" != "ok" ]; then
        log_error "La copie de console.sqlite est corrompue — abandon"
        exit 1
    fi
    nb_filtres=$(sqlite3 "${TRAVAIL}/akvorado/console.sqlite" \
        "SELECT count(*) FROM saved_filters;" 2>/dev/null || echo '?')
    log_success "console.sqlite sauvegardee et verifiee (${nb_filtres} filtre(s))"
else
    log_warn "console.sqlite absente (${CONSOLE_DB}) — aucun filtre utilisateur a sauvegarder"
fi

# 3. Archive
ARCHIVE="${DEST}/akvorado_${TIMESTAMP}.tar.gz"
tar czf "$ARCHIVE" -C "$TRAVAIL" akvorado

# 4. Verification de l'archive produite. Une sauvegarde qui ne se relit pas
#    n'est pas une sauvegarde.
if ! tar tzf "$ARCHIVE" >/dev/null 2>&1; then
    log_error "Archive illisible : $ARCHIVE"
    rm -f "$ARCHIVE"
    exit 1
fi
nb_entrees=$(tar tzf "$ARCHIVE" | wc -l)
taille=$(stat -c%s "$ARCHIVE")
if [ "$nb_entrees" -lt 3 ] || [ "$taille" -lt 512 ]; then
    log_error "Archive suspecte : ${nb_entrees} entree(s), ${taille} octets — abandon"
    rm -f "$ARCHIVE"
    exit 1
fi

log_success "$(basename "$ARCHIVE") — ${nb_entrees} entrees, $(numfmt --to=iec "$taille")"

# 5. Retention
n=$(find "$BACKUP_DIR" -name 'akvorado_*.tar.gz' -mtime "+$RETENTION_DAYS" -print -delete 2>/dev/null | wc -l)
[ "$n" -gt 0 ] && log_info "$n sauvegarde(s) de plus de ${RETENTION_DAYS} jours purgee(s)"

exit 0
