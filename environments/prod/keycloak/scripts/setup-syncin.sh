#!/bin/bash
# =============================================================================
# KEYCLOAK - CONFIGURATION CLIENT SYNC-IN
# =============================================================================
# Configure le client OIDC pour Sync-in v2.0 avec:
# - Client confidential (OIDC natif)
# - Mapper groups
# - Sauvegarde automatique du secret dans .env
#
# Usage:
#   ./setup-syncin.sh
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Charger les fonctions communes
source "$SCRIPT_DIR/configure-client.sh"

# Charger l'environnement
load_env || exit 1

echo ""
echo "=============================================="
echo "  KEYCLOAK - Configuration Client Sync-in"
echo "=============================================="
echo ""

# Variables
CLIENT_ID="${SYNCIN_OIDC_CLIENT_ID:-sync-in}"
CLIENT_SECRET="${SYNCIN_OIDC_CLIENT_SECRET}"
DOMAIN="${DOMAIN:-poc.local}"

# Generer un secret si non fourni
if [ -z "$CLIENT_SECRET" ]; then
    CLIENT_SECRET=$(openssl rand -base64 32 | tr -d '/+=' | head -c 32)
    log_warning "Secret genere: $CLIENT_SECRET"

    # Sauvegarder dans .env
    ENV_FILE="$SCRIPT_DIR/../../.env"
    if [ -f "$ENV_FILE" ]; then
        if grep -q "^SYNCIN_OIDC_CLIENT_SECRET=" "$ENV_FILE"; then
            sed -i "s|^SYNCIN_OIDC_CLIENT_SECRET=.*|SYNCIN_OIDC_CLIENT_SECRET=${CLIENT_SECRET}|" "$ENV_FILE"
        else
            echo "SYNCIN_OIDC_CLIENT_SECRET=${CLIENT_SECRET}" >> "$ENV_FILE"
        fi
        log_success "Secret sauvegarde dans .env"
    else
        log_warning "Ajoutez dans .env: SYNCIN_OIDC_CLIENT_SECRET=$CLIENT_SECRET"
    fi
fi

# Configuration du client
CLIENT_CONFIG=$(cat <<EOF
{
    "clientId": "${CLIENT_ID}",
    "name": "Sync-in",
    "description": "Client OIDC pour Sync-in - Synchronisation de fichiers",
    "enabled": true,
    "clientAuthenticatorType": "client-secret",
    "secret": "${CLIENT_SECRET}",
    "redirectUris": [
        "https://sync.${DOMAIN}/*"
    ],
    "webOrigins": [
        "https://sync.${DOMAIN}"
    ],
    "protocol": "openid-connect",
    "publicClient": false,
    "serviceAccountsEnabled": false,
    "standardFlowEnabled": true,
    "implicitFlowEnabled": false,
    "directAccessGrantsEnabled": true,
    "attributes": {
        "pkce.code.challenge.method": "S256",
        "post.logout.redirect.uris": "https://sync.${DOMAIN}/"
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

# Configurer le client
client_uuid=$(configure_oidc_client "$CLIENT_ID" "$CLIENT_CONFIG")

if [ -z "$client_uuid" ]; then
    log_error "Impossible de configurer le client"
    exit 1
fi

# Ajouter les mappers
log_info "Configuration des mappers..."
add_groups_mapper "$client_uuid"

echo ""
log_success "=============================================="
log_success "  Configuration Sync-in terminee"
log_success "=============================================="
echo ""
echo "Client ID:     $CLIENT_ID"
echo "Client Secret: $CLIENT_SECRET"
echo ""
