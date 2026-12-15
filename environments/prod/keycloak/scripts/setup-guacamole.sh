#!/bin/bash
# =============================================================================
# KEYCLOAK - CONFIGURATION CLIENT(S) GUACAMOLE
# =============================================================================
# Configure les clients OIDC pour Guacamole (toutes instances).
# Supporte un client principal + N instances via GUACAMOLE_ALL_HOSTNAMES.
#
# Usage:
#   ./setup-guacamole.sh                    # Configure tous les clients
#   ./setup-guacamole.sh guacamole-1.6      # Configure un client specifique
#
# Variables .env:
#   GUACAMOLE_OIDC_CLIENT_ID   - Client principal (defaut: guacamole)
#   GUACAMOLE_ALL_HOSTNAMES    - Hostnames comma-separated (ex: guac.dom,guac16.dom)
#   GUACAMOLE_EXTRA_CLIENTS    - Clients supplementaires (ex: guacamole-1.6:guac16.dom)
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Charger les fonctions communes
source "$SCRIPT_DIR/configure-client.sh"

# Charger l'environnement
load_env || exit 1

echo ""
echo "=============================================="
echo "  KEYCLOAK - Configuration Client(s) Guacamole"
echo "=============================================="
echo ""

DOMAIN="${DOMAIN:-poc.local}"

# Fonction: configurer un client guacamole
setup_guac_client() {
    local client_id="$1"
    shift
    local hostnames=("$@")

    # Construire redirect URIs et web origins
    local redirect_uris=""
    local web_origins=""
    local logout_uris=""
    for h in "${hostnames[@]}"; do
        [ -z "$h" ] && continue
        [ -n "$redirect_uris" ] && redirect_uris="${redirect_uris},"
        redirect_uris="${redirect_uris}\"https://${h}/*\""
        [ -n "$web_origins" ] && web_origins="${web_origins},"
        web_origins="${web_origins}\"https://${h}\""
        [ -n "$logout_uris" ] && logout_uris="${logout_uris}##"
        logout_uris="${logout_uris}https://${h}/*"
    done

    log_info "Client '${client_id}' — hostnames: ${hostnames[*]}"

    local client_config
    client_config=$(cat <<EOF
{
    "clientId": "${client_id}",
    "name": "Guacamole (${client_id})",
    "description": "Client OIDC pour Guacamole - Bastion RDP/SSH/VNC",
    "enabled": true,
    "publicClient": true,
    "redirectUris": [${redirect_uris}],
    "webOrigins": [${web_origins}],
    "protocol": "openid-connect",
    "standardFlowEnabled": true,
    "implicitFlowEnabled": true,
    "directAccessGrantsEnabled": false,
    "attributes": {
        "post.logout.redirect.uris": "${logout_uris}"
    },
    "defaultClientScopes": [
        "web-origins",
        "acr",
        "profile",
        "roles",
        "email"
    ]
}
EOF
)

    local client_uuid
    client_uuid=$(configure_oidc_client "$client_id" "$client_config")

    if [ -z "$client_uuid" ]; then
        log_error "Impossible de configurer le client '${client_id}'"
        return 1
    fi

    # Ajouter les mappers
    add_groups_mapper "$client_uuid"
    log_success "Client '${client_id}' configure (${#hostnames[@]} hostname(s))"
}

# === Client principal ===
MAIN_CLIENT_ID="${GUACAMOLE_OIDC_CLIENT_ID:-guacamole}"
MAIN_HOSTNAME="${GUACAMOLE_HOSTNAME:-guacamole.${DOMAIN}}"

# Collecter tous les hostnames pour le client principal
MAIN_HOSTS=("$MAIN_HOSTNAME")
if [ -n "${GUACAMOLE_ALL_HOSTNAMES:-}" ]; then
    IFS=',' read -ra _all_hosts <<< "$GUACAMOLE_ALL_HOSTNAMES"
    for _h in "${_all_hosts[@]}"; do
        _h=$(echo "$_h" | xargs)
        [ -z "$_h" ] && continue
        # Ajouter seulement si pas deja dans la liste
        found=false
        for existing in "${MAIN_HOSTS[@]}"; do
            [ "$existing" = "$_h" ] && found=true
        done
        $found || MAIN_HOSTS+=("$_h")
    done
fi

# Si un client specifique est demande en argument
if [ -n "${1:-}" ]; then
    setup_guac_client "$1" "${MAIN_HOSTS[@]}"
    exit 0
fi

# Configurer le client principal avec tous les hostnames
setup_guac_client "$MAIN_CLIENT_ID" "$MAIN_HOSTNAME"

# === Clients supplementaires (GUACAMOLE_EXTRA_CLIENTS) ===
# Format: "client_id:hostname:backend_host:backend_port,..." (2 derniers champs optionnels, pour HAProxy)
# Exemple: GUACAMOLE_EXTRA_CLIENTS=guacamole-1.6:guac16.example.com:10.0.1.84:8443
if [ -n "${GUACAMOLE_EXTRA_CLIENTS:-}" ]; then
    IFS=',' read -ra _extra <<< "$GUACAMOLE_EXTRA_CLIENTS"
    for entry in "${_extra[@]}"; do
        entry=$(echo "$entry" | xargs)
        [ -z "$entry" ] && continue
        # Extraire client_id et hostname (ignorer backend_host:backend_port)
        IFS=':' read -r eid ehost _bhost _bport <<< "$entry"
        if [ -z "$eid" ] || [ -z "$ehost" ]; then
            log_warning "Entree invalide: '$entry' (format attendu: client_id:hostname[:backend_host:backend_port])"
            continue
        fi
        setup_guac_client "$eid" "$ehost"
    done
fi

echo ""
log_success "=============================================="
log_success "  Configuration Guacamole terminee"
log_success "=============================================="
echo ""
echo "Client principal: $MAIN_CLIENT_ID (hostnames: ${MAIN_HOSTS[*]})"
if [ -n "${GUACAMOLE_EXTRA_CLIENTS:-}" ]; then
    echo "Clients extra:    $GUACAMOLE_EXTRA_CLIENTS"
fi
echo "Type:             Public (implicit flow enabled)"
echo ""
