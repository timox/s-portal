#!/bin/bash
# =============================================================================
# Sauvegarde des configurations du portail securise
# =============================================================================
# Usage :
#   ./backup-configs.sh              # Sauvegarde complete
#   ./backup-configs.sh --cleanup 30 # Purger sauvegardes > 30 jours
#   ./backup-configs.sh --list       # Lister les sauvegardes
#
# Donnees sauvegardees :
#   - .env (variables d'environnement)
#   - Certificats TLS (/data/certs/)
#   - Configs HAProxy, oauth2-proxy, nginx, syslog, guacamole
#   - Configs runtime dans /data (guacamole, headscale, portal, etc.)
#
# Restauration :
#   tar xzf configs_TIMESTAMP.tar.gz -C /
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
BACKUP_DIR="${CONFIG_BACKUP_DIR:-/data/backups/configs}"
PROJECT_DIR="${PROJECT_DIR:-/data/pomeguac}"
DATA_DIR="${DATA_DIR:-/data}"
RETENTION_DAYS="${CONFIG_RETENTION_DAYS:-30}"

PROD_DIR="${PROJECT_DIR}/environments/prod"

# --- Fonctions ---

usage() {
    echo "Usage: $0 [--cleanup DAYS] [--list] [--help]"
    echo "  (sans argument)   Sauvegarde complete des configs"
    echo "  --cleanup DAYS    Supprimer les sauvegardes de plus de DAYS jours"
    echo "  --list            Lister les sauvegardes existantes"
    exit 0
}

backup_configs() {
    local outdir="${BACKUP_DIR}/${DATE_DIR}"
    mkdir -p "$outdir"
    local outfile="${outdir}/configs_${TIMESTAMP}.tar.gz"

    # Construire la liste des fichiers a sauvegarder
    local tmplist
    tmplist=$(mktemp)

    # .env (secrets et configuration active)
    [ -f "${PROD_DIR}/.env" ] && echo "${PROD_DIR}/.env" >> "$tmplist"

    # Certificats TLS
    [ -d "${DATA_DIR}/certs" ] && echo "${DATA_DIR}/certs" >> "$tmplist"

    # HAProxy
    [ -f "${PROD_DIR}/haproxy/haproxy.cfg" ] && echo "${PROD_DIR}/haproxy/haproxy.cfg" >> "$tmplist"
    [ -d "${PROD_DIR}/haproxy/lua" ] && echo "${PROD_DIR}/haproxy/lua" >> "$tmplist"

    # oauth2-proxy
    for f in "${PROD_DIR}"/oauth2-proxy/*.cfg; do
        [ -f "$f" ] && echo "$f" >> "$tmplist"
    done
    [ -f "${PROD_DIR}/oauth2-proxy/nginx/nginx.conf" ] && echo "${PROD_DIR}/oauth2-proxy/nginx/nginx.conf" >> "$tmplist"

    # Portal
    [ -f "${PROD_DIR}/portal/nginx.conf" ] && echo "${PROD_DIR}/portal/nginx.conf" >> "$tmplist"
    [ -d "${PROD_DIR}/portal/www" ] && echo "${PROD_DIR}/portal/www" >> "$tmplist"

    # Guacamole
    [ -f "${DATA_DIR}/guacamole/guacamole.properties" ] && echo "${DATA_DIR}/guacamole/guacamole.properties" >> "$tmplist"
    [ -f "${PROD_DIR}/guacamole/guacd.conf" ] && echo "${PROD_DIR}/guacamole/guacd.conf" >> "$tmplist"

    # Intranet proxy
    [ -f "${PROD_DIR}/intranet-proxy/nginx.conf" ] && echo "${PROD_DIR}/intranet-proxy/nginx.conf" >> "$tmplist"

    # Syslog
    [ -d "${PROD_DIR}/syslog/config" ] && echo "${PROD_DIR}/syslog/config" >> "$tmplist"

    # Headscale
    [ -d "${DATA_DIR}/headscale" ] && echo "${DATA_DIR}/headscale" >> "$tmplist"

    # Keycloak realm exports
    [ -d "${PROD_DIR}/keycloak/realm-federation" ] && echo "${PROD_DIR}/keycloak/realm-federation" >> "$tmplist"
    [ -d "${DATA_DIR}/keycloak" ] && echo "${DATA_DIR}/keycloak" >> "$tmplist"

    # LinShare configs
    [ -d "${PROD_DIR}/linshare/config" ] && echo "${PROD_DIR}/linshare/config" >> "$tmplist"
    [ -d "${DATA_DIR}/linshare/config" ] && echo "${DATA_DIR}/linshare/config" >> "$tmplist"

    # Portal runtime data
    [ -d "${DATA_DIR}/portal" ] && echo "${DATA_DIR}/portal" >> "$tmplist"
    [ -f "${DATA_DIR}/applications.json" ] && echo "${DATA_DIR}/applications.json" >> "$tmplist"

    # Sync-in config
    [ -d "${DATA_DIR}/sync-in/config" ] && echo "${DATA_DIR}/sync-in/config" >> "$tmplist"

    local count
    count=$(wc -l < "$tmplist")

    if [ "$count" -eq 0 ]; then
        log_warn "Aucun fichier de configuration trouve"
        rm -f "$tmplist"
        return
    fi

    log_info "Archive configs (${count} elements) → ${outfile}"
    tar czf "$outfile" -T "$tmplist" 2>/dev/null || \
        tar czf "$outfile" --ignore-failed-read -T "$tmplist"
    chmod 600 "$outfile"
    rm -f "$tmplist"

    local size
    size=$(du -sh "$outfile" | cut -f1)
    log_success "Configs OK (${size}, ${count} elements)"
}

list_backups() {
    echo -e "${BLUE}=== Sauvegardes Configs ===${NC}"
    find "$BACKUP_DIR" -name "configs_*.tar.gz" 2>/dev/null \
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
    done < <(find "$BACKUP_DIR" -name "configs_*.tar.gz" -mtime +"$days" -print0 2>/dev/null)
    log_success "${count} fichier(s) supprime(s)"
}

# --- Main ---
case "${1:-backup}" in
    --help|-h) usage ;;
    --list)    list_backups ;;
    --cleanup) cleanup_backups "${2:-$RETENTION_DAYS}" ;;
    *)
        log_info "=== Sauvegarde Configs ${TIMESTAMP} ==="
        mkdir -p "$BACKUP_DIR"
        backup_configs
        cleanup_backups "$RETENTION_DAYS"
        log_success "=== Sauvegarde terminee ==="
        ;;
esac
