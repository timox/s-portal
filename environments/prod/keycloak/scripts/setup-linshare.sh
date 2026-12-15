#!/bin/bash
# =============================================================================
# KEYCLOAK - CONFIGURATION CLIENT LINSHARE
# =============================================================================
# Configure le client OIDC pour LinShare avec:
# - Client confidential (sans PKCE - incompatible LinShare 6.0)
# - Mapper domain_discriminator (requis pour OIDC User Provider)
# - Mapper groups
#
# Usage:
#   ./setup-linshare.sh
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Charger les fonctions communes
source "$SCRIPT_DIR/configure-client.sh"

# Charger l'environnement
load_env || exit 1

echo ""
echo "=============================================="
echo "  KEYCLOAK - Configuration Client LinShare"
echo "=============================================="
echo ""

# Variables
CLIENT_ID="${LINSHARE_OIDC_CLIENT_ID:-linshare}"
CLIENT_SECRET="${LINSHARE_OIDC_CLIENT_SECRET}"
DOMAIN="${DOMAIN:-poc.local}"
LINSHARE_HOSTNAME="${LINSHARE_HOSTNAME:-linshare.${DOMAIN}}"
LINSHARE_ADMIN_HOSTNAME="${LINSHARE_ADMIN_HOSTNAME:-linshare-admin.${DOMAIN}}"
GUACAMOLE_HOSTNAME="${GUACAMOLE_HOSTNAME:-guacamole.${DOMAIN}}"

# Generer un secret si non fourni
if [ -z "$CLIENT_SECRET" ]; then
    CLIENT_SECRET=$(openssl rand -base64 32 | tr -d '/+=' | head -c 32)
    log_warning "Secret genere: $CLIENT_SECRET"
    log_warning "Ajoutez dans .env: LINSHARE_OIDC_CLIENT_SECRET=$CLIENT_SECRET"
fi

# Construire les redirect URIs et web origins
# Inclut LinShare + toutes les instances Guacamole (extension LinShare)
REDIRECT_URIS="\"https://${LINSHARE_HOSTNAME}/*\", \"https://${LINSHARE_ADMIN_HOSTNAME}/*\""
WEB_ORIGINS="\"https://${LINSHARE_HOSTNAME}\", \"https://${LINSHARE_ADMIN_HOSTNAME}\""

# Ajouter le callback de l'extension LinShare pour chaque instance Guacamole
REDIRECT_URIS="${REDIRECT_URIS}, \"https://${GUACAMOLE_HOSTNAME}/guacamole/api/ext/linshare/oidc/callback\""
WEB_ORIGINS="${WEB_ORIGINS}, \"https://${GUACAMOLE_HOSTNAME}\""

# Instances Guacamole supplementaires (GUACAMOLE_ALL_HOSTNAMES)
if [ -n "${GUACAMOLE_ALL_HOSTNAMES:-}" ]; then
    IFS=',' read -ra _guac_hosts <<< "$GUACAMOLE_ALL_HOSTNAMES"
    for _gh in "${_guac_hosts[@]}"; do
        _gh=$(echo "$_gh" | xargs)  # trim
        [ -z "$_gh" ] && continue
        [ "$_gh" = "$GUACAMOLE_HOSTNAME" ] && continue  # deja ajoute
        REDIRECT_URIS="${REDIRECT_URIS}, \"https://${_gh}/guacamole/api/ext/linshare/oidc/callback\""
        WEB_ORIGINS="${WEB_ORIGINS}, \"https://${_gh}\""
    done
fi

echo "Redirect URIs: ${REDIRECT_URIS}"

# Configuration du client
CLIENT_CONFIG=$(cat <<EOF
{
    "clientId": "${CLIENT_ID}",
    "name": "LinShare",
    "description": "Client OIDC pour LinShare + extension Guacamole",
    "enabled": true,
    "clientAuthenticatorType": "client-secret",
    "secret": "${CLIENT_SECRET}",
    "redirectUris": [${REDIRECT_URIS}],
    "webOrigins": [${WEB_ORIGINS}],
    "protocol": "openid-connect",
    "publicClient": false,
    "serviceAccountsEnabled": true,
    "standardFlowEnabled": true,
    "implicitFlowEnabled": false,
    "directAccessGrantsEnabled": true,
    "attributes": {
        "post.logout.redirect.uris": "https://linshare.${DOMAIN}/"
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
add_domain_discriminator_mapper "$client_uuid" "$DOMAIN"
add_groups_mapper "$client_uuid"

echo ""
log_success "=============================================="
log_success "  Configuration LinShare terminee"
log_success "=============================================="
echo ""
echo "Client ID:             $CLIENT_ID"
echo "Client Secret:         $CLIENT_SECRET"
echo "Domain Discriminator:  $DOMAIN"
echo ""
echo "IMPORTANT: Le domainDiscriminator '$DOMAIN' doit correspondre"
echo "a la valeur configuree dans LinShare Admin (OIDC User Provider)"
echo ""
