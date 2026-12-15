#!/bin/bash
# =============================================================================
# KEYCLOAK - CONFIGURATION CLIENT HEADSCALE
# =============================================================================
# Configure le client OIDC pour Headscale VPN + Headplane UI:
# - Client confidential (Headscale + Headplane partagent le meme client)
# - PKCE S256
# - Mapper groups
# - Genere et sauvegarde le secret dans .env
#
# Redirect URIs:
#   - https://tailnet.DOMAIN/oidc/callback (Headscale - enregistrement clients VPN)
#   - https://tailnet.DOMAIN/admin/oidc/callback (Headplane - UI web)
#
# Usage:
#   ./setup-headscale.sh
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Charger les fonctions communes
source "$SCRIPT_DIR/configure-client.sh"

# Charger l'environnement
load_env || exit 1

echo ""
echo "=============================================="
echo "  KEYCLOAK - Configuration Client Headscale"
echo "=============================================="
echo ""

# Variables
CLIENT_ID="${HEADSCALE_OIDC_CLIENT_ID:-headscale}"
DOMAIN="${DOMAIN:-example.com}"
ENV_FILE="$SCRIPT_DIR/../../.env"

# Generer un secret si non fourni
if [ -z "${HEADSCALE_OIDC_CLIENT_SECRET:-}" ]; then
    HEADSCALE_OIDC_CLIENT_SECRET=$(openssl rand -base64 32 | tr -d '/+=' | head -c 32)
    log_info "Secret genere pour Headscale"
fi

# Configuration du client (confidential pour Headscale + Headplane)
CLIENT_CONFIG=$(cat <<EOF
{
    "clientId": "${CLIENT_ID}",
    "name": "Headscale VPN",
    "description": "Client OIDC pour Headscale VPN mesh et Headplane UI",
    "enabled": true,
    "clientAuthenticatorType": "client-secret",
    "secret": "${HEADSCALE_OIDC_CLIENT_SECRET}",
    "publicClient": false,
    "redirectUris": [
        "https://tailnet.${DOMAIN}/oidc/callback",
        "https://tailnet.${DOMAIN}/admin/oidc/callback"
    ],
    "webOrigins": [
        "https://tailnet.${DOMAIN}"
    ],
    "protocol": "openid-connect",
    "serviceAccountsEnabled": false,
    "standardFlowEnabled": true,
    "implicitFlowEnabled": false,
    "directAccessGrantsEnabled": true,
    "attributes": {
        "pkce.code.challenge.method": "S256",
        "post.logout.redirect.uris": "https://tailnet.${DOMAIN}/*"
    },
    "defaultClientScopes": [
        "web-origins",
        "acr",
        "profile",
        "roles",
        "email",
        "openid"
    ],
    "optionalClientScopes": [
        "address",
        "phone",
        "offline_access",
        "microprofile-jwt"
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

# Ajouter le mapper groups
log_info "Configuration des mappers..."
add_groups_mapper "$client_uuid"

# Sauvegarder le secret dans .env
if [ -f "$ENV_FILE" ]; then
    if grep -q "^HEADSCALE_OIDC_CLIENT_SECRET=" "$ENV_FILE"; then
        # Mettre a jour la valeur existante
        sed -i "s|^HEADSCALE_OIDC_CLIENT_SECRET=.*|HEADSCALE_OIDC_CLIENT_SECRET=${HEADSCALE_OIDC_CLIENT_SECRET}|" "$ENV_FILE"
    else
        # Ajouter la variable
        echo "" >> "$ENV_FILE"
        echo "# Headscale OIDC (genere par setup-headscale.sh)" >> "$ENV_FILE"
        echo "HEADSCALE_OIDC_CLIENT_SECRET=${HEADSCALE_OIDC_CLIENT_SECRET}" >> "$ENV_FILE"
    fi
    log_success "Secret sauvegarde dans .env"
fi

echo ""
log_success "=============================================="
log_success "  Configuration Headscale terminee"
log_success "=============================================="
echo ""
echo "Client ID:     $CLIENT_ID"
echo "Client Secret: ${HEADSCALE_OIDC_CLIENT_SECRET:0:8}..."
echo "Type:          Confidential (PKCE S256)"
echo "Realm:         ${KEYCLOAK_REALM}"
echo ""
echo "Redirect URIs:"
echo "  - https://tailnet.${DOMAIN}/oidc/callback     (Headscale clients VPN)"
echo "  - https://tailnet.${DOMAIN}/admin/oidc/callback (Headplane UI)"
echo ""
echo "Prochaine etape:"
echo "  ansible-playbook ansible/deploy.yml --tags headscale"
echo ""
