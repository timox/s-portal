#!/bin/bash
# =============================================================================
# Sauvegarde Keycloak : realms, federation/sync, dump PostgreSQL
# =============================================================================
# Usage :
#   ./backup-keycloak.sh                  # Sauvegarde tous les realms
#   ./backup-keycloak.sh --realm portal   # Un seul realm
#   ./backup-keycloak.sh --list           # Lister les sauvegardes
#   ./backup-keycloak.sh --cleanup 30     # Purger > 30 jours
#
# Configuration : backup-keycloak.conf (a cote du script)
#   cp backup-keycloak.conf.example backup-keycloak.conf
# =============================================================================

set -euo pipefail

# --- Chemins ---
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_FILE="${SCRIPT_DIR}/backup-keycloak.conf"

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
DATE_DIR=$(date +%Y-%m-%d)

# --- Couleurs ---
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info()    { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[OK]${NC} $1"; }
log_warn()    { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error()   { echo -e "${RED}[ERROR]${NC} $1"; }

# Options curl globales (peuplees par load_config)
CURL_OPTS=""

# --- Charger la configuration ---
load_config() {
    if [ ! -f "$CONF_FILE" ]; then
        log_error "Fichier de configuration introuvable : $CONF_FILE"
        echo ""
        echo "Creer le fichier a partir du template :"
        echo "  cp ${SCRIPT_DIR}/backup-keycloak.conf.example ${CONF_FILE}"
        echo "  chmod 600 ${CONF_FILE}"
        echo "  # Editer et renseigner KC_ADMIN_PASSWORD"
        exit 1
    fi

    # shellcheck source=/dev/null
    source "$CONF_FILE"

    # Valeurs par defaut
    KC_ADMIN_USER="${KC_ADMIN_USER:-admin}"
    KC_URL="${KC_URL:-https://keycloak.example.com}"
    KC_INSECURE="${KC_INSECURE:-false}"
    KC_SAVE_DIR="${KC_SAVE_DIR:-/save/backups/keycloak}"
    PG_DUMP_DIR="${PG_DUMP_DIR:-/save/backups/keycloak-pg}"
    PG_HOST="${PG_HOST:-}"
    PG_PORT="${PG_PORT:-5432}"
    PG_USER="${PG_USER:-keycloak}"
    PG_DB="${PG_DB:-keycloak}"
    PG_PASSWORD="${PG_PASSWORD:-}"
    PG_DOCKER_CONTAINER="${PG_DOCKER_CONTAINER:-}"

    # curl -k si certificats auto-signes
    if [ "$KC_INSECURE" = "true" ]; then
        CURL_OPTS="-k"
    fi

    # Validation
    if [ -z "${KC_ADMIN_PASSWORD:-}" ]; then
        log_error "KC_ADMIN_PASSWORD non defini dans ${CONF_FILE}"
        exit 1
    fi
}

# --- Verifier si pg_dump est disponible ---
pg_dump_available() {
    if [ -n "$PG_DOCKER_CONTAINER" ]; then
        # Mode Docker
        if command -v docker &>/dev/null && docker ps --format '{{.Names}}' 2>/dev/null | grep -q "^${PG_DOCKER_CONTAINER}$"; then
            return 0
        fi
        return 1
    elif [ -n "$PG_HOST" ]; then
        # Mode reseau direct
        if command -v pg_dump &>/dev/null; then
            return 0
        fi
        log_warn "pg_dump non installe (apt install postgresql-client)"
        return 1
    fi
    # Aucune config PostgreSQL
    return 1
}

# --- Obtenir token admin Keycloak ---
get_admin_token() {
    local token
    token=$(curl -sf ${CURL_OPTS} -X POST "${KC_URL}/realms/master/protocol/openid-connect/token" \
        -H "Content-Type: application/x-www-form-urlencoded" \
        -d "client_id=admin-cli" \
        -d "username=${KC_ADMIN_USER}" \
        -d "password=${KC_ADMIN_PASSWORD}" \
        -d "grant_type=password" 2>/dev/null | jq -r '.access_token // empty')

    if [ -z "$token" ]; then
        log_error "Impossible d'obtenir un token admin Keycloak"
        log_error "URL : ${KC_URL}"
        log_error "User : ${KC_ADMIN_USER}"
        log_error "Verifier que Keycloak est accessible et que les credentials sont corrects"
        exit 1
    fi

    echo "$token"
}

# --- Lister les realms disponibles ---
discover_realms() {
    local token="$1"

    curl -sf ${CURL_OPTS} -X GET "${KC_URL}/admin/realms" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" | jq -r '.[].realm'
}

# --- Export d'un realm (configuration complete) ---
export_realm() {
    local realm="$1"
    local token="$2"
    local output_dir="${KC_SAVE_DIR}/${realm}/${DATE_DIR}"

    mkdir -p "${output_dir}"

    log_info "Export realm '${realm}' ..."

    # 1. Configuration du realm (settings, tokens, login, themes)
    curl -sf ${CURL_OPTS} -X GET "${KC_URL}/admin/realms/${realm}" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" \
        | jq '.' > "${output_dir}/realm-config_${TIMESTAMP}.json"
    log_success "  realm-config_${TIMESTAMP}.json"

    # 2. Export partiel (clients, roles, groupes, scopes)
    curl -sf ${CURL_OPTS} -X POST "${KC_URL}/admin/realms/${realm}/partial-export?exportClients=true&exportGroupsAndRoles=true" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" \
        | jq '.' > "${output_dir}/realm-full-export_${TIMESTAMP}.json"
    log_success "  realm-full-export_${TIMESTAMP}.json"

    # 3. Clients (liste detaillee avec secrets)
    curl -sf ${CURL_OPTS} -X GET "${KC_URL}/admin/realms/${realm}/clients" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" \
        | jq '.' > "${output_dir}/clients_${TIMESTAMP}.json"
    log_success "  clients_${TIMESTAMP}.json"

    # 4. Identity Providers (brokers, federation sociale)
    curl -sf ${CURL_OPTS} -X GET "${KC_URL}/admin/realms/${realm}/identity-provider/instances" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" \
        | jq '.' > "${output_dir}/identity-providers_${TIMESTAMP}.json"
    log_success "  identity-providers_${TIMESTAMP}.json"

    # 5. Groupes
    curl -sf ${CURL_OPTS} -X GET "${KC_URL}/admin/realms/${realm}/groups?briefRepresentation=false" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" \
        | jq '.' > "${output_dir}/groups_${TIMESTAMP}.json"
    log_success "  groups_${TIMESTAMP}.json"

    # 6. Roles du realm
    curl -sf ${CURL_OPTS} -X GET "${KC_URL}/admin/realms/${realm}/roles" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" \
        | jq '.' > "${output_dir}/roles_${TIMESTAMP}.json"
    log_success "  roles_${TIMESTAMP}.json"
}

# --- Export des parametres de synchronisation (LDAP, federation) ---
export_sync_params() {
    local realm="$1"
    local token="$2"
    local output_dir="${KC_SAVE_DIR}/${realm}/sync/${DATE_DIR}"

    mkdir -p "${output_dir}"

    log_info "Export sync/federation realm '${realm}' ..."

    # 1. User Federation Providers (LDAP, Kerberos, custom)
    local providers
    providers=$(curl -sf ${CURL_OPTS} -X GET \
        "${KC_URL}/admin/realms/${realm}/components?type=org.keycloak.storage.UserStorageProvider" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json")

    echo "$providers" | jq '.' > "${output_dir}/federation-providers_${TIMESTAMP}.json"
    log_success "  federation-providers_${TIMESTAMP}.json"

    # 2. Pour chaque provider, exporter les mappers
    local provider_ids
    provider_ids=$(echo "$providers" | jq -r '.[].id // empty')

    for pid in $provider_ids; do
        local provider_name
        provider_name=$(echo "$providers" | jq -r ".[] | select(.id==\"${pid}\") | .name")
        local safe_name
        safe_name=$(echo "$provider_name" | tr ' /' '_-')

        curl -sf ${CURL_OPTS} -X GET \
            "${KC_URL}/admin/realms/${realm}/components?parent=${pid}" \
            -H "Authorization: Bearer ${token}" \
            -H "Content-Type: application/json" \
            | jq '.' > "${output_dir}/mappers_${safe_name}_${TIMESTAMP}.json"
        log_success "  mappers_${safe_name}_${TIMESTAMP}.json"
    done

    # 3. Authentication flows (contient les bindings LDAP/RADIUS)
    curl -sf ${CURL_OPTS} -X GET "${KC_URL}/admin/realms/${realm}/authentication/flows" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" \
        | jq '.' > "${output_dir}/auth-flows_${TIMESTAMP}.json"
    log_success "  auth-flows_${TIMESTAMP}.json"

    # 4. Required actions (OTP, email verification, etc.)
    curl -sf ${CURL_OPTS} -X GET "${KC_URL}/admin/realms/${realm}/authentication/required-actions" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" \
        | jq '.' > "${output_dir}/required-actions_${TIMESTAMP}.json"
    log_success "  required-actions_${TIMESTAMP}.json"

    # 5. Evenements (config audit logs)
    curl -sf ${CURL_OPTS} -X GET "${KC_URL}/admin/realms/${realm}/events/config" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" \
        | jq '.' > "${output_dir}/events-config_${TIMESTAMP}.json"
    log_success "  events-config_${TIMESTAMP}.json"

    if [ -z "$provider_ids" ]; then
        log_warn "  Aucun federation provider trouve pour le realm '${realm}'"
    fi
}

# --- Dump PostgreSQL ---
dump_postgres() {
    local output_dir="${PG_DUMP_DIR}/${DATE_DIR}"

    mkdir -p "${output_dir}"

    if [ -n "$PG_DOCKER_CONTAINER" ]; then
        # --- Mode Docker (container local) ---
        log_info "Dump PostgreSQL via Docker (${PG_DOCKER_CONTAINER}) ..."

        if ! docker ps --format '{{.Names}}' | grep -q "^${PG_DOCKER_CONTAINER}$"; then
            log_error "Container '${PG_DOCKER_CONTAINER}' non demarre"
            return 1
        fi

        local dump_file="${output_dir}/keycloak_${TIMESTAMP}.sql.gz"
        docker exec "${PG_DOCKER_CONTAINER}" pg_dump \
            -U "${PG_USER}" \
            -d "${PG_DB}" \
            --clean --if-exists --no-owner --no-privileges \
            | gzip > "${dump_file}"

        local dump_size
        dump_size=$(du -sh "${dump_file}" | cut -f1)
        log_success "  ${dump_file} (${dump_size})"

        docker exec "${PG_DOCKER_CONTAINER}" pg_dump \
            -U "${PG_USER}" \
            -d "${PG_DB}" \
            --schema-only \
            | gzip > "${output_dir}/keycloak_schema_${TIMESTAMP}.sql.gz"
        log_success "  keycloak_schema_${TIMESTAMP}.sql.gz"

    elif [ -n "$PG_HOST" ]; then
        # --- Mode reseau direct (pg_dump sur l'hote) ---
        log_info "Dump PostgreSQL via reseau (${PG_HOST}:${PG_PORT}) ..."

        if ! command -v pg_dump &>/dev/null; then
            log_error "pg_dump non installe (apt install postgresql-client)"
            return 1
        fi

        local dump_file="${output_dir}/keycloak_${TIMESTAMP}.sql.gz"
        PGPASSWORD="${PG_PASSWORD}" pg_dump \
            -h "${PG_HOST}" \
            -p "${PG_PORT}" \
            -U "${PG_USER}" \
            -d "${PG_DB}" \
            --clean --if-exists --no-owner --no-privileges \
            | gzip > "${dump_file}"

        local dump_size
        dump_size=$(du -sh "${dump_file}" | cut -f1)
        log_success "  ${dump_file} (${dump_size})"

        PGPASSWORD="${PG_PASSWORD}" pg_dump \
            -h "${PG_HOST}" \
            -p "${PG_PORT}" \
            -U "${PG_USER}" \
            -d "${PG_DB}" \
            --schema-only \
            | gzip > "${output_dir}/keycloak_schema_${TIMESTAMP}.sql.gz"
        log_success "  keycloak_schema_${TIMESTAMP}.sql.gz"

    else
        log_warn "PostgreSQL non configure (PG_HOST ou PG_DOCKER_CONTAINER vide)"
        return 1
    fi
}

# --- Lister les sauvegardes ---
do_list() {
    echo ""
    echo "=== Sauvegardes Keycloak ==="
    echo ""

    if [ -d "$KC_SAVE_DIR" ]; then
        echo "Realms (${KC_SAVE_DIR}) :"
        for realm_dir in "${KC_SAVE_DIR}"/*/; do
            [ -d "$realm_dir" ] || continue
            local realm_name
            realm_name=$(basename "$realm_dir")
            [ "$realm_name" = "*" ] && continue

            local count
            count=$(find "$realm_dir" -name "realm-full-export_*.json" 2>/dev/null | wc -l)
            local latest
            latest=$(find "$realm_dir" -name "realm-full-export_*.json" -printf '%T@ %p\n' 2>/dev/null \
                | sort -rn | head -1 | cut -d' ' -f2-)

            echo "  ${realm_name} : ${count} export(s)"
            [ -n "$latest" ] && echo "    dernier : $(basename "$latest")"

            # Sync
            local sync_count
            sync_count=$(find "${realm_dir}/sync" -name "federation-providers_*.json" 2>/dev/null | wc -l)
            [ "$sync_count" -gt 0 ] && echo "    sync : ${sync_count} sauvegarde(s)"
        done
    else
        echo "  (aucune sauvegarde realm)"
    fi

    echo ""
    if [ -d "$PG_DUMP_DIR" ]; then
        echo "Dumps PostgreSQL (${PG_DUMP_DIR}) :"
        local pg_count
        pg_count=$(find "$PG_DUMP_DIR" -name "keycloak_*.sql.gz" ! -name "*schema*" 2>/dev/null | wc -l)
        echo "  ${pg_count} dump(s)"

        local latest_pg
        latest_pg=$(find "$PG_DUMP_DIR" -name "keycloak_*.sql.gz" ! -name "*schema*" -printf '%T@ %p\n' 2>/dev/null \
            | sort -rn | head -1 | cut -d' ' -f2-)
        [ -n "$latest_pg" ] && echo "  dernier : $(basename "$latest_pg") ($(du -sh "$latest_pg" | cut -f1))"
    else
        echo "  (aucun dump PostgreSQL)"
    fi

    echo ""

    # Espace disque
    local kc_size="0"
    local pg_size="0"
    [ -d "$KC_SAVE_DIR" ] && kc_size=$(du -sh "$KC_SAVE_DIR" 2>/dev/null | cut -f1)
    [ -d "$PG_DUMP_DIR" ] && pg_size=$(du -sh "$PG_DUMP_DIR" 2>/dev/null | cut -f1)
    echo "Espace utilise : realms=${kc_size}, pgdump=${pg_size}"
}

# --- Purge des anciennes sauvegardes ---
do_cleanup() {
    local keep_days="${1:-30}"

    log_info "Purge des sauvegardes > ${keep_days} jours ..."

    local deleted=0

    # Purger exports realm
    if [ -d "$KC_SAVE_DIR" ]; then
        while IFS= read -r -d '' f; do
            rm -f "$f"
            deleted=$((deleted + 1))
        done < <(find "$KC_SAVE_DIR" -name "*.json" -type f -mtime +"${keep_days}" -print0 2>/dev/null)

        find "$KC_SAVE_DIR" -type d -empty -delete 2>/dev/null || true
    fi

    # Purger dumps PostgreSQL
    if [ -d "$PG_DUMP_DIR" ]; then
        while IFS= read -r -d '' f; do
            rm -f "$f"
            deleted=$((deleted + 1))
        done < <(find "$PG_DUMP_DIR" -name "*.sql.gz" -type f -mtime +"${keep_days}" -print0 2>/dev/null)

        find "$PG_DUMP_DIR" -type d -empty -delete 2>/dev/null || true
    fi

    log_success "Purge terminee : ${deleted} fichier(s) supprime(s)"
}

# --- Usage ---
usage() {
    echo "Usage: $(basename "$0") [OPTIONS]"
    echo ""
    echo "Sauvegarde des realms Keycloak, parametres de synchronisation et dump PostgreSQL."
    echo ""
    echo "Configuration : ${CONF_FILE}"
    echo "  cp backup-keycloak.conf.example backup-keycloak.conf"
    echo ""
    echo "Options:"
    echo "  (sans option)          Sauvegarde complete (tous les realms + sync + pgdump)"
    echo "  --realm <name>         Sauvegarder un seul realm"
    echo "  --realms <r1,r2>       Sauvegarder plusieurs realms (virgule)"
    echo "  --no-pgdump            Ne pas faire le dump PostgreSQL"
    echo "  --no-sync              Ne pas exporter les parametres de sync"
    echo "  --pgdump-only          Dump PostgreSQL uniquement"
    echo "  --list                 Lister les sauvegardes existantes"
    echo "  --cleanup [jours]      Purger les sauvegardes > N jours (defaut: 30)"
    echo "  --config <fichier>     Utiliser un fichier de config alternatif"
    echo "  --help                 Afficher cette aide"
    exit 0
}

# --- Main ---
main() {
    local target_realms=""
    local do_pgdump=true
    local do_sync=true
    local pgdump_only=false

    # Parse arguments
    while [ $# -gt 0 ]; do
        case "$1" in
            --realm)
                target_realms="$2"
                shift 2
                ;;
            --realms)
                target_realms="$2"
                shift 2
                ;;
            --no-pgdump)
                do_pgdump=false
                shift
                ;;
            --no-sync)
                do_sync=false
                shift
                ;;
            --pgdump-only)
                pgdump_only=true
                shift
                ;;
            --config)
                CONF_FILE="$2"
                shift 2
                ;;
            --list)
                load_config
                do_list
                exit 0
                ;;
            --cleanup)
                load_config
                local days="${2:-30}"
                do_cleanup "$days"
                exit 0
                ;;
            --help|-h)
                usage
                ;;
            *)
                log_error "Option inconnue : $1"
                usage
                ;;
        esac
    done

    echo "============================================"
    echo "  Sauvegarde Keycloak - ${TIMESTAMP}"
    echo "============================================"
    echo ""

    load_config

    # Dump PostgreSQL seul
    if [ "$pgdump_only" = true ]; then
        if pg_dump_available; then
            dump_postgres
        else
            log_error "PostgreSQL non accessible (verifier PG_HOST ou PG_DOCKER_CONTAINER dans ${CONF_FILE})"
            exit 1
        fi
        echo ""
        log_success "Dump PostgreSQL termine."
        exit 0
    fi

    # Obtenir token admin
    log_info "Connexion a Keycloak (${KC_URL}) ..."
    local token
    token=$(get_admin_token)
    log_success "Token admin obtenu"
    echo ""

    # Determiner les realms a sauvegarder
    local realms_list
    if [ -n "$target_realms" ]; then
        realms_list=$(echo "$target_realms" | tr ',' '\n')
    elif [ -n "${KC_REALMS:-}" ]; then
        realms_list=$(echo "${KC_REALMS}" | tr ',' '\n')
    else
        log_info "Decouverte automatique des realms ..."
        realms_list=$(discover_realms "$token")
    fi

    # Export de chaque realm
    for realm in $realms_list; do
        [ -z "$realm" ] && continue
        echo "--- Realm : ${realm} ---"
        export_realm "$realm" "$token"

        if [ "$do_sync" = true ]; then
            export_sync_params "$realm" "$token"
        fi
        echo ""
    done

    # Dump PostgreSQL
    if [ "$do_pgdump" = true ]; then
        if pg_dump_available; then
            echo "--- PostgreSQL ---"
            dump_postgres
            echo ""
        else
            log_warn "PostgreSQL non configure, dump ignore"
        fi
    fi

    # Resume
    echo "============================================"
    log_success "Sauvegarde terminee : ${TIMESTAMP}"
    echo ""
    echo "Realms   : ${KC_SAVE_DIR}/<realm>/${DATE_DIR}/"
    [ "$do_sync" = true ] && echo "Sync     : ${KC_SAVE_DIR}/<realm>/sync/${DATE_DIR}/"
    echo "============================================"
}

main "$@"
