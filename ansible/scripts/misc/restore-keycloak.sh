#!/bin/bash
# =============================================================================
# Restauration Keycloak : realm via API ou dump PostgreSQL
# =============================================================================
# Usage :
#   ./restore-keycloak.sh --list                     # Lister les sauvegardes
#   ./restore-keycloak.sh --realm portal             # Restaurer config realm via API
#   ./restore-keycloak.sh --pgdump FILE              # Restaurer dump PostgreSQL complet
#   ./restore-keycloak.sh --realm portal --dry-run   # Simuler sans appliquer
#
# Modes :
#   --realm   : Importe la config (clients, roles, groupes, scopes, federation)
#               via l'API admin. NE restaure PAS les users/credentials.
#               Keycloak reste en ligne pendant l'import.
#
#   --pgdump  : Restaure le dump SQL complet (config + users + credentials).
#               Necessite un redemarrage de Keycloak apres restauration.
#               ECRASE toutes les donnees existantes.
#
# Configuration : backup-keycloak.conf (meme fichier que backup-keycloak.sh)
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_FILE="${SCRIPT_DIR}/backup-keycloak.conf"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[0;33m'; BLUE='\033[0;34m'; NC='\033[0m'
log_info()    { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[OK]${NC} $1"; }
log_warn()    { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error()   { echo -e "${RED}[ERROR]${NC} $1"; }

CURL_OPTS=""

# --- Charger la configuration ---
load_config() {
    if [ ! -f "$CONF_FILE" ]; then
        log_error "Fichier de configuration introuvable : $CONF_FILE"
        echo "  Creer depuis le template : cp backup-keycloak.conf.example ${CONF_FILE}"
        exit 1
    fi
    # shellcheck source=/dev/null
    source "$CONF_FILE"

    KC_ADMIN_USER="${KC_ADMIN_USER:-admin}"
    KC_URL="${KC_URL:-https://keycloak.example.com}"
    KC_INSECURE="${KC_INSECURE:-false}"
    KC_SAVE_DIR="${KC_SAVE_DIR:-/save/backups/keycloak}"
    PG_DUMP_DIR="${PG_DUMP_DIR:-/save/backups/keycloak-pg}"
    PG_USER="${PG_USER:-keycloak}"
    PG_DB="${PG_DB:-keycloak}"
    PG_DOCKER_CONTAINER="${PG_DOCKER_CONTAINER:-}"
    PG_HOST="${PG_HOST:-}"
    PG_PORT="${PG_PORT:-5432}"
    PG_PASSWORD="${PG_PASSWORD:-}"

    [ "$KC_INSECURE" = "true" ] && CURL_OPTS="-k"

    if [ -z "${KC_ADMIN_PASSWORD:-}" ]; then
        log_error "KC_ADMIN_PASSWORD non defini dans ${CONF_FILE}"
        exit 1
    fi
}

# --- Obtenir token admin ---
get_admin_token() {
    local token
    token=$(curl -sf ${CURL_OPTS} -X POST "${KC_URL}/realms/master/protocol/openid-connect/token" \
        -H "Content-Type: application/x-www-form-urlencoded" \
        -d "client_id=admin-cli" \
        -d "username=${KC_ADMIN_USER}" \
        -d "password=${KC_ADMIN_PASSWORD}" \
        -d "grant_type=password" 2>/dev/null | jq -r '.access_token // empty')

    if [ -z "$token" ]; then
        log_error "Impossible d'obtenir un token admin Keycloak (${KC_URL})"
        exit 1
    fi
    echo "$token"
}

# --- Trouver le dernier export d'un realm ---
find_latest_export() {
    local realm="$1"
    local realm_dir="${KC_SAVE_DIR}/${realm}"

    if [ ! -d "$realm_dir" ]; then
        log_error "Aucune sauvegarde trouvee pour le realm '${realm}' dans ${KC_SAVE_DIR}"
        exit 1
    fi

    local latest
    latest=$(find "$realm_dir" -name "realm-full-export_*.json" -not -path "*/sync/*" \
        -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)

    if [ -z "$latest" ]; then
        log_error "Aucun fichier realm-full-export_*.json dans ${realm_dir}"
        exit 1
    fi
    echo "$latest"
}

# --- Trouver le dernier dump PostgreSQL ---
find_latest_pgdump() {
    local latest
    latest=$(find "$PG_DUMP_DIR" -name "keycloak_*.sql.gz" ! -name "*schema*" \
        -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)

    if [ -z "$latest" ]; then
        log_error "Aucun dump PostgreSQL dans ${PG_DUMP_DIR}"
        exit 1
    fi
    echo "$latest"
}

# --- Verifier si un realm existe ---
realm_exists() {
    local realm="$1"
    local token="$2"
    local status
    status=$(curl -sf ${CURL_OPTS} -o /dev/null -w '%{http_code}' \
        -X GET "${KC_URL}/admin/realms/${realm}" \
        -H "Authorization: Bearer ${token}" 2>/dev/null)
    [ "$status" = "200" ]
}

# --- Restaurer un realm via API ---
restore_realm_api() {
    local realm="$1"
    local export_file="$2"
    local dry_run="${3:-false}"
    local token

    log_info "Connexion a Keycloak (${KC_URL})..."
    token=$(get_admin_token)
    log_success "Token admin obtenu"

    local file_date
    file_date=$(stat -c '%y' "$export_file" | cut -d'.' -f1)
    log_info "Fichier source : $(basename "$export_file")"
    log_info "Date sauvegarde : ${file_date}"

    # Compter les elements dans l'export
    local clients groups roles
    clients=$(jq '.clients | length // 0' "$export_file" 2>/dev/null)
    groups=$(jq '.groups | length // 0' "$export_file" 2>/dev/null)
    roles=$(jq '.roles.realm | length // 0' "$export_file" 2>/dev/null)

    echo ""
    log_info "Contenu de l'export :"
    log_info "  Clients : ${clients}"
    log_info "  Groupes : ${groups}"
    log_info "  Roles   : ${roles}"
    echo ""

    if [ "$dry_run" = "true" ]; then
        log_warn "DRY RUN : aucune modification appliquee"
        return 0
    fi

    # Verifier si le realm existe deja
    if realm_exists "$realm" "$token"; then
        log_warn "Le realm '${realm}' existe deja"
        echo ""
        echo "Options :"
        echo "  1. Ecraser (supprime puis reimporte) — PERTE DES USERS LOCAUX"
        echo "  2. Import partiel (ajoute/met a jour les clients, groupes, roles)"
        echo "  3. Annuler"
        echo ""
        read -r -p "Choix [1/2/3] : " choice

        case "$choice" in
            1)
                log_warn "Suppression du realm '${realm}'..."
                curl -sf ${CURL_OPTS} -X DELETE "${KC_URL}/admin/realms/${realm}" \
                    -H "Authorization: Bearer ${token}"
                log_success "Realm supprime"
                sleep 2

                log_info "Import complet du realm '${realm}'..."
                local http_code
                http_code=$(curl -sf ${CURL_OPTS} -o /tmp/kc-restore-output.json -w '%{http_code}' \
                    -X POST "${KC_URL}/admin/realms" \
                    -H "Authorization: Bearer ${token}" \
                    -H "Content-Type: application/json" \
                    -d @"$export_file" 2>/dev/null)

                if [ "$http_code" = "201" ] || [ "$http_code" = "204" ]; then
                    log_success "Realm '${realm}' restaure (${clients} clients, ${groups} groupes)"
                else
                    log_error "Echec import realm (HTTP ${http_code})"
                    [ -f /tmp/kc-restore-output.json ] && cat /tmp/kc-restore-output.json
                    return 1
                fi
                ;;
            2)
                log_info "Import partiel dans le realm existant '${realm}'..."
                local http_code
                http_code=$(curl -sf ${CURL_OPTS} -o /tmp/kc-restore-output.json -w '%{http_code}' \
                    -X POST "${KC_URL}/admin/realms/${realm}/partialImport" \
                    -H "Authorization: Bearer ${token}" \
                    -H "Content-Type: application/json" \
                    -d "{\"ifResourceExists\": \"OVERWRITE\", $(jq -c '{clients, groups, roles, identityProviders}' "$export_file" | sed 's/^{//;s/}$//')}" \
                    2>/dev/null)

                if [ "$http_code" = "200" ]; then
                    local added skipped overwritten
                    added=$(jq -r '.added // 0' /tmp/kc-restore-output.json 2>/dev/null)
                    skipped=$(jq -r '.skipped // 0' /tmp/kc-restore-output.json 2>/dev/null)
                    overwritten=$(jq -r '.overwritten // 0' /tmp/kc-restore-output.json 2>/dev/null)
                    log_success "Import partiel : ${added} ajoutes, ${overwritten} ecrases, ${skipped} ignores"
                else
                    log_error "Echec import partiel (HTTP ${http_code})"
                    [ -f /tmp/kc-restore-output.json ] && cat /tmp/kc-restore-output.json
                    return 1
                fi
                ;;
            *)
                log_info "Restauration annulee"
                return 0
                ;;
        esac
    else
        log_info "Import du nouveau realm '${realm}'..."
        local http_code
        http_code=$(curl -sf ${CURL_OPTS} -o /tmp/kc-restore-output.json -w '%{http_code}' \
            -X POST "${KC_URL}/admin/realms" \
            -H "Authorization: Bearer ${token}" \
            -H "Content-Type: application/json" \
            -d @"$export_file" 2>/dev/null)

        if [ "$http_code" = "201" ] || [ "$http_code" = "204" ]; then
            log_success "Realm '${realm}' cree (${clients} clients, ${groups} groupes)"
        else
            log_error "Echec creation realm (HTTP ${http_code})"
            [ -f /tmp/kc-restore-output.json ] && cat /tmp/kc-restore-output.json
            return 1
        fi
    fi

    # Restaurer les parametres de federation/sync si disponibles
    local sync_dir="${KC_SAVE_DIR}/${realm}/sync"
    local latest_federation
    latest_federation=$(find "$sync_dir" -name "federation-providers_*.json" \
        -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)

    if [ -n "$latest_federation" ]; then
        log_info "Federation LDAP trouvee : $(basename "$latest_federation")"
        log_warn "Les providers de federation doivent etre reimportes manuellement"
        log_warn "Fichier : ${latest_federation}"
    fi

    rm -f /tmp/kc-restore-output.json
}

# --- Restaurer un dump PostgreSQL ---
restore_pgdump() {
    local dump_file="$1"
    local dry_run="${2:-false}"

    if [ ! -f "$dump_file" ]; then
        log_error "Fichier introuvable : ${dump_file}"
        exit 1
    fi

    local file_size
    file_size=$(du -sh "$dump_file" | cut -f1)
    local file_date
    file_date=$(stat -c '%y' "$dump_file" | cut -d'.' -f1)

    echo ""
    log_warn "============================================"
    log_warn "  RESTAURATION PostgreSQL"
    log_warn "  Fichier : $(basename "$dump_file")"
    log_warn "  Taille  : ${file_size}"
    log_warn "  Date    : ${file_date}"
    log_warn ""
    log_warn "  ATTENTION : cette operation ECRASE"
    log_warn "  toutes les donnees Keycloak actuelles."
    log_warn "  Keycloak sera redemarrer apres."
    log_warn "============================================"
    echo ""

    if [ "$dry_run" = "true" ]; then
        log_warn "DRY RUN : aucune modification appliquee"
        return 0
    fi

    read -r -p "Confirmer la restauration ? (tapez 'oui' en entier) : " confirm
    if [ "$confirm" != "oui" ]; then
        log_info "Restauration annulee"
        return 0
    fi

    if [ -n "$PG_DOCKER_CONTAINER" ]; then
        if ! docker ps --format '{{.Names}}' | grep -q "^${PG_DOCKER_CONTAINER}$"; then
            log_error "Container '${PG_DOCKER_CONTAINER}' non demarre"
            exit 1
        fi

        log_info "Restauration via Docker (${PG_DOCKER_CONTAINER})..."
        zcat "$dump_file" | docker exec -i "$PG_DOCKER_CONTAINER" \
            psql -U "$PG_USER" -d "$PG_DB" --quiet 2>&1 | tail -5

    elif [ -n "$PG_HOST" ]; then
        if ! command -v psql &>/dev/null; then
            log_error "psql non installe (apt install postgresql-client)"
            exit 1
        fi

        log_info "Restauration via reseau (${PG_HOST}:${PG_PORT})..."
        PGPASSWORD="$PG_PASSWORD" zcat "$dump_file" | \
            psql -h "$PG_HOST" -p "$PG_PORT" -U "$PG_USER" -d "$PG_DB" --quiet 2>&1 | tail -5
    else
        log_error "Aucune methode PostgreSQL configuree (PG_DOCKER_CONTAINER ou PG_HOST)"
        exit 1
    fi

    log_success "Dump restaure"
    echo ""
    log_info "Redemarrage de Keycloak..."
    if docker ps --format '{{.Names}}' | grep -q "keycloak"; then
        docker restart keycloak
        log_success "Keycloak redemarre"
        log_info "Attente du demarrage (30s)..."
        sleep 30

        local health
        health=$(curl -sf ${CURL_OPTS} -o /dev/null -w '%{http_code}' \
            "${KC_URL}/realms/master" 2>/dev/null)
        if [ "$health" = "200" ]; then
            log_success "Keycloak operationnel"
        else
            log_warn "Keycloak ne repond pas encore (HTTP ${health}) — verifier les logs"
            log_info "  docker logs keycloak --tail 50"
        fi
    else
        log_warn "Container keycloak non trouve — redemarrer manuellement"
        log_info "  ansible-playbook ansible/manage.yml --tags 'restart,keycloak'"
    fi
}

# --- Lister les sauvegardes disponibles ---
do_list() {
    echo ""
    echo "=== Sauvegardes Keycloak disponibles ==="
    echo ""

    if [ -d "$KC_SAVE_DIR" ]; then
        echo "Exports realm (${KC_SAVE_DIR}) :"
        for realm_dir in "${KC_SAVE_DIR}"/*/; do
            [ -d "$realm_dir" ] || continue
            local realm_name
            realm_name=$(basename "$realm_dir")
            [ "$realm_name" = "*" ] && continue
            [ "$realm_name" = "sync" ] && continue

            local exports
            exports=$(find "$realm_dir" -name "realm-full-export_*.json" -not -path "*/sync/*" \
                -printf '%T@ %f\n' 2>/dev/null | sort -rn | head -5)

            if [ -n "$exports" ]; then
                echo "  ${realm_name} :"
                echo "$exports" | while read -r _ fname; do
                    echo "    ${fname}"
                done
            fi
        done
    fi

    echo ""
    if [ -d "$PG_DUMP_DIR" ]; then
        echo "Dumps PostgreSQL (${PG_DUMP_DIR}) :"
        find "$PG_DUMP_DIR" -name "keycloak_*.sql.gz" ! -name "*schema*" \
            -printf '  %f (%s bytes)\n' 2>/dev/null | sort -r | head -5
    fi
    echo ""
}

# --- Usage ---
usage() {
    echo "Usage: $(basename "$0") [OPTIONS]"
    echo ""
    echo "Restauration Keycloak depuis les sauvegardes."
    echo ""
    echo "Modes :"
    echo "  --realm <name>         Restaurer config realm via API (clients, roles, groupes)"
    echo "  --realm <name> --file FILE  Utiliser un export specifique"
    echo "  --pgdump [FILE]        Restaurer dump PostgreSQL (tout: config + users)"
    echo ""
    echo "Options :"
    echo "  --dry-run              Simuler sans appliquer"
    echo "  --list                 Lister les sauvegardes disponibles"
    echo "  --config <fichier>     Fichier de config alternatif"
    echo "  --help                 Cette aide"
    echo ""
    echo "Exemples :"
    echo "  $(basename "$0") --list"
    echo "  $(basename "$0") --realm portal"
    echo "  $(basename "$0") --realm portal --dry-run"
    echo "  $(basename "$0") --realm portal --file /save/backups/keycloak/portal/2026-04-07/realm-full-export_20260407.json"
    echo "  $(basename "$0") --pgdump"
    echo "  $(basename "$0") --pgdump /save/backups/keycloak-pg/2026-04-07/keycloak_20260407.sql.gz"
    exit 0
}

# --- Main ---
main() {
    local mode=""
    local realm=""
    local file=""
    local dry_run="false"

    while [ $# -gt 0 ]; do
        case "$1" in
            --realm)
                mode="realm"
                realm="$2"
                shift 2
                ;;
            --pgdump)
                mode="pgdump"
                if [ "${2:-}" != "" ] && [ "${2:0:1}" != "-" ]; then
                    file="$2"
                    shift
                fi
                shift
                ;;
            --file)
                file="$2"
                shift 2
                ;;
            --dry-run)
                dry_run="true"
                shift
                ;;
            --list)
                load_config
                do_list
                exit 0
                ;;
            --config)
                CONF_FILE="$2"
                shift 2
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

    if [ -z "$mode" ]; then
        log_error "Specifier --realm <name> ou --pgdump"
        echo ""
        usage
    fi

    load_config

    case "$mode" in
        realm)
            if [ -z "$realm" ]; then
                log_error "--realm necessite un nom de realm"
                exit 1
            fi
            if [ -z "$file" ]; then
                file=$(find_latest_export "$realm")
                log_info "Dernier export : $(basename "$file")"
            fi
            restore_realm_api "$realm" "$file" "$dry_run"
            ;;
        pgdump)
            if [ -z "$file" ]; then
                file=$(find_latest_pgdump)
                log_info "Dernier dump : $(basename "$file")"
            fi
            restore_pgdump "$file" "$dry_run"
            ;;
    esac
}

main "$@"
