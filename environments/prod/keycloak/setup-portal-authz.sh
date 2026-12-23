#!/bin/bash
# =============================================================================
# KEYCLOAK - Configuration Authorization Services pour le Portail
# =============================================================================
# Configure :
#   - Client scope "groups" (mapper group-membership) + assignation oauth2-proxy
#   - Client portal-authz avec Authorization Services
#   - Service Account Roles (realm-management)
#   - Resources = applications du portail
#   - Policies = basees sur les groupes Keycloak
#   - Permissions = association resources <-> policies
#
# Usage: ./setup-portal-authz.sh
#
# Pre-requis:
#   - Keycloak demarre et accessible
#   - Realm "tailnet" existant
#   - Groupes "admin" et "users" existants dans le realm
#   - jq installe
# =============================================================================

set -e

# Couleurs
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info()    { echo -e "${BLUE}[INFO]${NC} $1" >&2; }
log_success() { echo -e "${GREEN}[OK]${NC} $1" >&2; }
log_warning() { echo -e "${YELLOW}[WARN]${NC} $1" >&2; }
log_error()   { echo -e "${RED}[ERROR]${NC} $1" >&2; }

# --- Configuration -----------------------------------------------------------

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Charger .env principal (toutes les variables)
PROD_ENV="$SCRIPT_DIR/../.env"
if [ -f "$PROD_ENV" ]; then
    set -a; source "$PROD_ENV"; set +a
fi
PORTAL_ENV="$PROD_ENV"

# Variables (overridable par env)
KC_BASE_URL="${KEYCLOAK_BACKEND_URL:-https://kc.example.com}"
KC_INTERNAL_URL="${KEYCLOAK_BACKEND_URL:-https://kc.example.com}"
REALM="${KEYCLOAK_REALM:-POC}"
ADMIN_USER="${KEYCLOAK_ADMIN:-admin}"
ADMIN_PASSWORD="${KEYCLOAK_ADMIN_PASSWORD}"
CLIENT_ID="${KC_AUTHZ_CLIENT_ID:-portal-authz}"

if [ -z "$ADMIN_PASSWORD" ]; then
    log_error "KEYCLOAK_ADMIN_PASSWORD non defini dans .env"
    exit 1
fi

command -v jq >/dev/null 2>&1 || { log_error "jq requis: apt install jq"; exit 1; }

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  Keycloak AuthZ - Portail${NC}"
echo -e "${BLUE}========================================${NC}"
echo ""
log_info "Keycloak API : $KC_INTERNAL_URL"
log_info "Realm         : $REALM"
log_info "Client        : $CLIENT_ID"
echo ""

# --- Fonctions utilitaires ---------------------------------------------------

get_token() {
    local resp
    resp=$(curl -sk -X POST "${KC_INTERNAL_URL}/realms/master/protocol/openid-connect/token" \
        -H "Content-Type: application/x-www-form-urlencoded" \
        -d "username=${ADMIN_USER}" \
        -d "password=${ADMIN_PASSWORD}" \
        -d "grant_type=password" \
        -d "client_id=admin-cli")

    local token
    token=$(echo "$resp" | jq -r '.access_token // empty')
    if [ -z "$token" ]; then
        log_error "Impossible d'obtenir le token admin"
        log_error "$(echo "$resp" | jq -r '.error_description // .error // "connexion impossible"')"
        exit 1
    fi
    echo "$token"
}

api() {
    local method=$1 path=$2 data=${3:-}
    local args=(-sk --connect-timeout 10 -w "\n%{http_code}" -X "$method"
        "${KC_INTERNAL_URL}/admin/realms/${REALM}${path}"
        -H "Authorization: Bearer ${TOKEN}"
        -H "Content-Type: application/json")
    [ -n "$data" ] && args+=(-d "$data")
    curl "${args[@]}"
}

api_get() {
    curl -sk "${KC_INTERNAL_URL}/admin/realms/${REALM}${1}" \
        -H "Authorization: Bearer ${TOKEN}"
}

check_http() {
    local response=$1 context=$2
    local http_code body
    http_code=$(echo "$response" | tail -n1)
    body=$(echo "$response" | head -n -1)
    if [ "$http_code" -ge 200 ] && [ "$http_code" -lt 300 ]; then
        return 0
    elif [ "$http_code" = "409" ]; then
        return 0  # deja existant = OK
    else
        log_error "$context (HTTP $http_code)"
        echo "$body" | jq -r '.errorMessage // .error // .' 2>/dev/null || echo "$body"
        return 1
    fi
}

# --- Obtenir token admin -----------------------------------------------------

log_info "Connexion a Keycloak..."
TOKEN=$(get_token)
log_success "Token admin obtenu"

# --- Verifier que le realm existe --------------------------------------------

realm_check=$(api_get "")
if echo "$realm_check" | jq -e '.error' >/dev/null 2>&1; then
    log_error "Realm '$REALM' introuvable"
    exit 1
fi
log_success "Realm '$REALM' OK"

# --- Client scope "groups" (requis par oauth2-proxy scope=openid email profile groups)

log_info "Configuration du client scope 'groups'..."

# Verifier si le scope existe deja
GROUPS_SCOPE_ID=$(api_get "/client-scopes" | jq -r '.[] | select(.name == "groups") | .id // empty')

GROUPS_SCOPE_CONFIG=$(cat <<EOF
{
    "name": "groups",
    "description": "Expose group membership as a claim",
    "protocol": "openid-connect",
    "attributes": {
        "include.in.token.scope": "true",
        "display.on.consent.screen": "false"
    }
}
EOF
)

if [ -n "$GROUPS_SCOPE_ID" ]; then
    log_info "Client scope 'groups' existe (ID: $GROUPS_SCOPE_ID), mise a jour..."
    resp=$(api PUT "/client-scopes/${GROUPS_SCOPE_ID}" "$GROUPS_SCOPE_CONFIG")
    check_http "$resp" "Mise a jour scope groups" || exit 1
else
    log_info "Creation du client scope 'groups'..."
    resp=$(api POST "/client-scopes" "$GROUPS_SCOPE_CONFIG")
    check_http "$resp" "Creation scope groups" || exit 1
    GROUPS_SCOPE_ID=$(api_get "/client-scopes" | jq -r '.[] | select(.name == "groups") | .id // empty')
fi
log_success "Client scope 'groups' (ID: $GROUPS_SCOPE_ID)"

# Ajouter le mapper group-membership au scope
GROUPS_MAPPER_ID=$(api_get "/client-scopes/${GROUPS_SCOPE_ID}/protocol-mappers/models" \
    | jq -r '.[] | select(.name == "groups") | .id // empty')

GROUPS_MAPPER_CONFIG=$(cat <<EOF
{
    "name": "groups",
    "protocol": "openid-connect",
    "protocolMapper": "oidc-group-membership-mapper",
    "consentRequired": false,
    "config": {
        "full.path": "false",
        "id.token.claim": "true",
        "access.token.claim": "true",
        "claim.name": "groups",
        "userinfo.token.claim": "true"
    }
}
EOF
)

if [ -n "$GROUPS_MAPPER_ID" ]; then
    log_info "Mapper 'groups' existe, skip (deja configure)"
else
    log_info "Creation du mapper 'groups' dans le scope..."
    resp=$(api POST "/client-scopes/${GROUPS_SCOPE_ID}/protocol-mappers/models" "$GROUPS_MAPPER_CONFIG")
    check_http "$resp" "Mapper groups" || exit 1
fi
log_success "Mapper 'groups' configure dans le scope"

# Ajouter le scope au realm comme optional scope (disponible pour tous les clients)
# On l'ajoute en "default" pour qu'il soit automatiquement inclus
resp=$(api PUT "/default-optional-client-scopes/${GROUPS_SCOPE_ID}" "")
# Ignorer erreur si deja assigne
log_success "Scope 'groups' ajoute aux optional scopes du realm"

# S'assurer que le scope est assigne aux clients qui en ont besoin
assign_scope_to_client() {
    local target_client_id=$1
    local target_uuid
    target_uuid=$(api_get "/clients?clientId=${target_client_id}" | jq -r '.[0].id // empty')
    if [ -z "$target_uuid" ]; then
        log_warning "Client '${target_client_id}' non trouve, skip"
        return
    fi
    # Ajouter comme optional scope au client
    resp=$(api PUT "/clients/${target_uuid}/optional-client-scopes/${GROUPS_SCOPE_ID}" "")
    log_success "Scope 'groups' assigne au client '${target_client_id}'"
}

assign_scope_to_client "oauth2-proxy"

# --- Configurer post_logout_redirect_uris sur oauth2-proxy -------------------

log_info "Configuration post_logout_redirect_uris sur oauth2-proxy..."

O2P_UUID=$(api_get "/clients?clientId=oauth2-proxy" | jq -r '.[0].id // empty')
if [ -n "$O2P_UUID" ]; then
    resp=$(api PUT "/clients/${O2P_UUID}" "$(cat <<EOF
{
    "clientId": "oauth2-proxy",
    "attributes": {
        "post.logout.redirect.uris": "https://portail.${DOMAIN}/*"
    }
}
EOF
)")
    check_http "$resp" "post_logout_redirect_uris" || log_warning "Echec config post_logout_redirect_uris"
    log_success "post_logout_redirect_uris configure sur oauth2-proxy"
else
    log_warning "Client oauth2-proxy non trouve, skip post_logout_redirect_uris"
fi

# --- Creer/mettre a jour le client portal-authz ------------------------------

log_info "Configuration du client '$CLIENT_ID'..."

CLIENT_CONFIG=$(cat <<EOF
{
    "clientId": "${CLIENT_ID}",
    "name": "Portal Authorization",
    "description": "Authorization Services pour le portail — controle d'acces fin par application",
    "enabled": true,
    "protocol": "openid-connect",
    "publicClient": false,
    "serviceAccountsEnabled": true,
    "authorizationServicesEnabled": true,
    "standardFlowEnabled": false,
    "directAccessGrantsEnabled": false,
    "attributes": {
        "oauth2.device.authorization.grant.enabled": "false"
    }
}
EOF
)

# Verifier si client existe
existing_uuid=$(api_get "/clients?clientId=${CLIENT_ID}" | jq -r '.[0].id // empty')

if [ -n "$existing_uuid" ]; then
    log_info "Client existe (UUID: $existing_uuid), mise a jour..."
    resp=$(api PUT "/clients/${existing_uuid}" "$CLIENT_CONFIG")
    check_http "$resp" "Mise a jour client" || exit 1
    CLIENT_UUID="$existing_uuid"
else
    log_info "Creation du client..."
    resp=$(api POST "/clients" "$CLIENT_CONFIG")
    check_http "$resp" "Creation client" || exit 1
    CLIENT_UUID=$(api_get "/clients?clientId=${CLIENT_ID}" | jq -r '.[0].id // empty')
fi

if [ -z "$CLIENT_UUID" ]; then
    log_error "Impossible de recuperer l'UUID du client"
    exit 1
fi
log_success "Client '$CLIENT_ID' (UUID: $CLIENT_UUID)"

# --- Recuperer le secret -----------------------------------------------------

CLIENT_SECRET=$(api_get "/clients/${CLIENT_UUID}/client-secret" | jq -r '.value // empty')
if [ -z "$CLIENT_SECRET" ]; then
    log_warning "Impossible de recuperer le secret du client"
else
    log_success "Secret: ${CLIENT_SECRET}"
fi

# --- Attribuer les roles Service Account (realm-management) ------------------

log_info "Configuration roles Service Account..."

# Recuperer le service account user
SA_USER_ID=$(api_get "/clients/${CLIENT_UUID}/service-account-user" | jq -r '.id // empty')
if [ -z "$SA_USER_ID" ]; then
    log_error "Service Account non trouve (authorizationServicesEnabled doit etre true)"
    exit 1
fi

# Trouver le client realm-management
RM_CLIENT_UUID=$(api_get "/clients?clientId=realm-management" | jq -r '.[0].id // empty')
if [ -z "$RM_CLIENT_UUID" ]; then
    log_warning "Client realm-management non trouve — roles admin non assignes"
else
    # Roles necessaires pour l'evaluation des permissions + logout via Admin API
    REQUIRED_ROLES=("view-users" "query-users" "view-clients" "manage-authorization" "manage-users")

    # Recuperer les roles disponibles du client realm-management
    AVAILABLE_ROLES=$(api_get "/clients/${RM_CLIENT_UUID}/roles")

    for role_name in "${REQUIRED_ROLES[@]}"; do
        role_id=$(echo "$AVAILABLE_ROLES" | jq -r ".[] | select(.name == \"${role_name}\") | .id")
        if [ -n "$role_id" ]; then
            resp=$(api POST "/users/${SA_USER_ID}/role-mappings/clients/${RM_CLIENT_UUID}" \
                "[{\"id\": \"${role_id}\", \"name\": \"${role_name}\"}]")
            # 204 = OK, 409 = deja assigne
            log_success "Role '${role_name}' assigne au service account"
        else
            log_warning "Role '${role_name}' non trouve dans realm-management"
        fi
    done
fi

# --- Verifier/creer les groupes ACL ------------------------------------------
# Convention: example-[admin|user]-[app] (cf docs/GROUPES-ACL.md)

log_info "Verification des groupes ACL..."

GROUPS_LIST=$(api_get "/groups")

ensure_group() {
    local group_name=$1
    local group_id
    group_id=$(echo "$GROUPS_LIST" | jq -r ".[] | select(.name == \"${group_name}\") | .id")
    if [ -z "$group_id" ]; then
        log_info "Creation du groupe '${group_name}'..."
        resp=$(api POST "/groups" "{\"name\": \"${group_name}\"}")
        check_http "$resp" "Creation groupe $group_name" || return 1
        # Re-fetcher pour obtenir l'ID
        GROUPS_LIST=$(api_get "/groups")
        group_id=$(echo "$GROUPS_LIST" | jq -r ".[] | select(.name == \"${group_name}\") | .id")
    fi
    log_success "Groupe '${group_name}' (ID: $group_id)"
    echo "$group_id"
}

# Tous les groupes de la convention example-[admin|user]-[app]
ACL_GROUPS=(
    "example-admin-portail"
    "example-user-portail"
    "example-admin-guacamole"
    "example-user-guacamole"
    "example-admin-linshare"
    "example-user-linshare"
    "example-admin-vaultwarden"
    "example-user-vaultwarden"
    "example-admin-grafana"
    "example-user-grafana"
    "example-admin-vpn"
    "example-admin-mss"
    "example-user-mss"
    "example-admin-syncin"
    "example-user-syncin"
)

for grp in "${ACL_GROUPS[@]}"; do
    ensure_group "$grp" > /dev/null
done

# Recharger la liste apres creation eventuelle de nouveaux groupes
GROUPS_LIST=$(api_get "/groups")

ADMIN_GROUP_NAME="example-admin-portail"
ADMIN_GROUP_ID=$(echo "$GROUPS_LIST" | jq -r '.[] | select(.name == "example-admin-portail") | .id')

# --- Assigner realm-admin aux membres du groupe admin ------------------------

log_info "Assignation realm-admin aux utilisateurs du groupe admin..."

if [ -n "$RM_CLIENT_UUID" ] && [ -n "$ADMIN_GROUP_ID" ]; then
    REALM_ADMIN_ROLE=$(api_get "/clients/${RM_CLIENT_UUID}/roles" \
        | jq -c '.[] | select(.name == "realm-admin") | {id, name}')

    if [ -n "$REALM_ADMIN_ROLE" ]; then
        ADMIN_MEMBERS=$(api_get "/groups/${ADMIN_GROUP_ID}/members")
        MEMBER_COUNT=$(echo "$ADMIN_MEMBERS" | jq 'length')

        for i in $(seq 0 $((MEMBER_COUNT - 1))); do
            member_id=$(echo "$ADMIN_MEMBERS" | jq -r ".[$i].id")
            member_name=$(echo "$ADMIN_MEMBERS" | jq -r ".[$i].username")
            has_role=$(api_get "/users/${member_id}/role-mappings/clients/${RM_CLIENT_UUID}" \
                | jq -r '.[] | select(.name == "realm-admin") | .name')
            if [ -z "$has_role" ]; then
                resp=$(api POST "/users/${member_id}/role-mappings/clients/${RM_CLIENT_UUID}" "[$REALM_ADMIN_ROLE]")
                log_success "realm-admin assigne a '${member_name}'"
            else
                log_success "'${member_name}' a deja realm-admin"
            fi
        done
    else
        log_warning "Role realm-admin non trouve"
    fi
fi

# --- Configurer les Resources ------------------------------------------------

log_info "Configuration des resources AuthZ..."

AUTHZ_BASE="/clients/${CLIENT_UUID}/authz/resource-server"

# Les resources correspondent aux app.id du portail (canAccessApp fait le matching)
# Format: name|displayName|uri
RESOURCES_LIST=(
    "guacamole|Acces bureaux distants (RDP, VNC, SSH)|https://guacamole.${DOMAIN}/*"
    "guac16|Bastion distant (Guacamole 16)|https://guac16.${DOMAIN}/*"
    "linshare|Partage de fichiers securise|https://linshare.${DOMAIN}/*"
    "linshareAdmin|Administration LinShare|https://linshare-admin.${DOMAIN}/*"
    "vaultwarden|Gestionnaire de mots de passe|https://vault.${DOMAIN}/*"
    "grafana|Monitoring et tableaux de bord|https://${GRAFANA_HOSTNAME:-grafana.${DOMAIN}}/*"
    "headscaleUI|Gestion du VPN mesh Headscale|https://${HEADSCALE_HOSTNAME:-tailnet.${DOMAIN}}/admin/*"
    "syncin|Synchronisation et partage de fichiers|https://sync.${DOMAIN}/*"
    "mss|Mesures de securite (MSS)|https://portail.${DOMAIN}/mss/*"
    "keycloakAccount|Gerer son compte et securite|https://kc.${DOMAIN}/realms/${REALM}/account/*"
    "keycloakAdmin|Administration SSO et utilisateurs|https://kc.${DOMAIN}/admin/${REALM}/console/*"
)

create_resource() {
    local name=$1 display=$2 uri=$3

    local existing
    existing=$(api_get "${AUTHZ_BASE}/resource?name=${name}&exactName=true" | jq -r '.[0]._id // empty')

    local uris_json="[]"
    [ -n "$uri" ] && uris_json="[\"${uri}\"]"

    local resource_json
    resource_json=$(cat <<EOF
{
    "name": "${name}",
    "displayName": "${display}",
    "type": "portal:application",
    "uris": ${uris_json},
    "ownerManagedAccess": false
}
EOF
)

    if [ -n "$existing" ]; then
        log_info "Resource '${name}' existe, mise a jour..."
        resp=$(api PUT "${AUTHZ_BASE}/resource/${existing}" "$resource_json")
    else
        log_info "Creation resource '${name}'..."
        resp=$(api POST "${AUTHZ_BASE}/resource" "$resource_json")
    fi
    check_http "$resp" "Resource $name" || return 1
    log_success "Resource '${name}'"
}

for entry in "${RESOURCES_LIST[@]}"; do
    IFS='|' read -r res_name res_display res_uri <<< "$entry"
    create_resource "$res_name" "$res_display" "$res_uri"
done

# --- Configurer les Policies (une par groupe ACL) ----------------------------
# Convention Option A : 1 policy = 1 groupe Keycloak

log_info "Configuration des policies AuthZ (1 policy par groupe)..."

create_group_policy() {
    local policy_name=$1 group_path=$2 description=$3

    local existing
    existing=$(api_get "${AUTHZ_BASE}/policy?name=${policy_name}" \
        | jq -r ".[] | select(.name == \"${policy_name}\") | .id // empty")

    local policy_json
    policy_json=$(cat <<EOF
{
    "name": "${policy_name}",
    "description": "${description}",
    "type": "group",
    "logic": "POSITIVE",
    "decisionStrategy": "UNANIMOUS",
    "groups": [{"path": "${group_path}", "extendChildren": true}]
}
EOF
)

    if [ -n "$existing" ]; then
        log_info "Policy '${policy_name}' existe, mise a jour..."
        resp=$(api PUT "${AUTHZ_BASE}/policy/group/${existing}" "$policy_json")
    else
        log_info "Creation policy '${policy_name}'..."
        resp=$(api POST "${AUTHZ_BASE}/policy/group" "$policy_json")
    fi
    check_http "$resp" "Policy $policy_name" || return 1
    log_success "Policy '${policy_name}'"
}

# Creer une policy pour chaque groupe ACL
for grp in "${ACL_GROUPS[@]}"; do
    policy_name="policy-${grp}"
    create_group_policy "$policy_name" "/${grp}" "Membres du groupe ${grp}"
done

# --- Configurer les Permissions (une par application) ------------------------
# Chaque permission lie une resource aux policies (groupes) autorises
# decisionStrategy AFFIRMATIVE = au moins un groupe suffit

log_info "Configuration des permissions AuthZ (1 permission par application)..."

get_resource_id() {
    api_get "${AUTHZ_BASE}/resource?name=${1}&exactName=true" | jq -r '.[0]._id // empty'
}

get_policy_id() {
    api_get "${AUTHZ_BASE}/policy?name=${1}" \
        | jq -r ".[] | select(.name == \"${1}\") | .id // empty"
}

create_permission() {
    local perm_name=$1 description=$2 resource_name=$3
    shift 3
    local policy_names=("$@")

    # Resource ID
    local rid
    rid=$(get_resource_id "$resource_name")
    if [ -z "$rid" ]; then
        log_warning "Resource '$resource_name' non trouvee pour '$perm_name', skip"
        return
    fi

    # Policy IDs
    local policy_ids=()
    for pn in "${policy_names[@]}"; do
        local pid
        pid=$(get_policy_id "$pn")
        if [ -n "$pid" ]; then
            policy_ids+=("\"$pid\"")
        else
            log_warning "Policy '$pn' non trouvee pour '$perm_name'"
        fi
    done

    if [ ${#policy_ids[@]} -eq 0 ]; then
        log_warning "Aucune policy pour '$perm_name', skip"
        return
    fi

    local policies_arr
    policies_arr=$(IFS=,; echo "${policy_ids[*]}")

    local perm_json
    perm_json=$(cat <<EOF
{
    "name": "${perm_name}",
    "description": "${description}",
    "type": "resource",
    "decisionStrategy": "AFFIRMATIVE",
    "resources": ["${rid}"],
    "policies": [${policies_arr}]
}
EOF
)

    local existing
    existing=$(api_get "${AUTHZ_BASE}/permission?name=${perm_name}" \
        | jq -r ".[] | select(.name == \"${perm_name}\") | .id // empty")

    if [ -n "$existing" ]; then
        log_info "Permission '${perm_name}' existe, mise a jour..."
        resp=$(api PUT "${AUTHZ_BASE}/permission/resource/${existing}" "$perm_json")
    else
        log_info "Creation permission '${perm_name}'..."
        resp=$(api POST "${AUTHZ_BASE}/permission/resource" "$perm_json")
    fi
    check_http "$resp" "Permission $perm_name" || return 1
    log_success "Permission '${perm_name}'"
}

# Matrice permissions — correspond exactement a docs/GROUPES-ACL.md
# Format: create_permission "nom" "description" "resource" policies...

create_permission "perm-guacamole" \
    "Acces Guacamole (RDP/VNC/SSH)" "guacamole" \
    "policy-example-admin-portail" "policy-example-admin-guacamole" "policy-example-user-guacamole"

create_permission "perm-guac16" \
    "Acces Guacamole 1.6" "guac16" \
    "policy-example-admin-portail" "policy-example-admin-guacamole" "policy-example-user-guacamole"

create_permission "perm-linshare" \
    "Acces LinShare (partage fichiers)" "linshare" \
    "policy-example-admin-portail" "policy-example-admin-linshare" "policy-example-user-linshare"

create_permission "perm-linshareAdmin" \
    "Administration LinShare" "linshareAdmin" \
    "policy-example-admin-portail" "policy-example-admin-linshare"

create_permission "perm-vaultwarden" \
    "Acces Vaultwarden (mots de passe)" "vaultwarden" \
    "policy-example-admin-portail" "policy-example-admin-vaultwarden" "policy-example-user-vaultwarden"

create_permission "perm-grafana" \
    "Acces Grafana (monitoring)" "grafana" \
    "policy-example-admin-portail" "policy-example-admin-grafana" "policy-example-user-grafana"

create_permission "perm-headscaleUI" \
    "Gestion VPN Headscale" "headscaleUI" \
    "policy-example-admin-portail" "policy-example-admin-vpn"

create_permission "perm-syncin" \
    "Acces Sync-in" "syncin" \
    "policy-example-admin-portail" "policy-example-admin-syncin" "policy-example-user-syncin"

create_permission "perm-mss" \
    "Acces MSS (mesures securite)" "mss" \
    "policy-example-admin-portail" "policy-example-admin-mss" "policy-example-user-mss"

create_permission "perm-keycloakAccount" \
    "Acces Mon Compte (tous)" "keycloakAccount" \
    "policy-example-admin-portail" "policy-example-user-portail"

create_permission "perm-keycloakAdmin" \
    "Administration Keycloak" "keycloakAdmin" \
    "policy-example-admin-portail"

# --- Supprimer les anciennes permissions/policies generiques ------------------

log_info "Nettoyage des anciennes permissions/policies..."

# Anciennes permissions (modele 2-policies)
for old_perm in "perm-tous-apps" "perm-admin-apps"; do
    old_id=$(api_get "${AUTHZ_BASE}/permission?name=${old_perm}" \
        | jq -r ".[] | select(.name == \"${old_perm}\") | .id // empty")
    if [ -n "$old_id" ]; then
        resp=$(api DELETE "${AUTHZ_BASE}/permission/resource/${old_id}")
        log_success "Ancienne permission '${old_perm}' supprimee"
    fi
done

# Anciennes policies generiques
for old_pol in "policy-admin" "policy-users"; do
    old_id=$(api_get "${AUTHZ_BASE}/policy?name=${old_pol}" \
        | jq -r ".[] | select(.name == \"${old_pol}\") | .id // empty")
    if [ -n "$old_id" ]; then
        resp=$(api DELETE "${AUTHZ_BASE}/policy/${old_id}")
        log_success "Ancienne policy '${old_pol}' supprimee"
    fi
done

# Default Permission/Policy (crees automatiquement par Keycloak)
DEFAULT_PERM_ID=$(api_get "${AUTHZ_BASE}/permission?name=Default+Permission" \
    | jq -r '.[0].id // empty')
if [ -n "$DEFAULT_PERM_ID" ]; then
    resp=$(api DELETE "${AUTHZ_BASE}/permission/resource/${DEFAULT_PERM_ID}")
    log_success "Default Permission supprimee"
fi

DEFAULT_POL_ID=$(api_get "${AUTHZ_BASE}/policy?name=Default+Policy" \
    | jq -r ".[] | select(.name == \"Default Policy\") | .id // empty")
if [ -n "$DEFAULT_POL_ID" ]; then
    resp=$(api DELETE "${AUTHZ_BASE}/policy/${DEFAULT_POL_ID}")
    log_success "Default Policy supprimee"
fi

# --- Mise a jour du .env du portal ------------------------------------------

if [ -n "$CLIENT_SECRET" ] && [ -f "$PORTAL_ENV" ]; then
    CURRENT_SECRET=$(grep -E '^KC_AUTHZ_CLIENT_SECRET=' "$PORTAL_ENV" | cut -d= -f2)
    if [ "$CURRENT_SECRET" != "$CLIENT_SECRET" ]; then
        log_info "Mise a jour KC_AUTHZ_CLIENT_SECRET dans portal/.env..."
        sed -i "s|^KC_AUTHZ_CLIENT_SECRET=.*|KC_AUTHZ_CLIENT_SECRET=${CLIENT_SECRET}|" "$PORTAL_ENV"
        log_success "Secret mis a jour dans portal/.env"
    fi
fi

# --- Resume ------------------------------------------------------------------

echo ""
echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  Configuration terminee${NC}"
echo -e "${BLUE}========================================${NC}"
echo ""
echo "Client      : $CLIENT_ID"
echo "UUID        : $CLIENT_UUID"
echo "Secret      : $CLIENT_SECRET"
echo ""
echo "Groupes ACL (${#ACL_GROUPS[@]}):"
for grp in "${ACL_GROUPS[@]}"; do
    echo "  - $grp"
done
echo ""
echo "Resources (${#RESOURCES_LIST[@]}):"
for entry in "${RESOURCES_LIST[@]}"; do
    IFS='|' read -r res_name res_display res_uri <<< "$entry"
    echo "  - $res_name ($res_uri)"
done
echo ""
echo "Policies (1 par groupe):"
for grp in "${ACL_GROUPS[@]}"; do
    echo "  - policy-${grp} -> /${grp}"
done
echo ""
echo "Permissions (1 par application):"
echo "  - perm-guacamole      -> example-admin-portail, example-admin-guacamole, example-user-guacamole"
echo "  - perm-guac16         -> example-admin-portail, example-admin-guacamole, example-user-guacamole"
echo "  - perm-linshare       -> example-admin-portail, example-admin-linshare, example-user-linshare"
echo "  - perm-linshareAdmin  -> example-admin-portail, example-admin-linshare"
echo "  - perm-vaultwarden    -> example-admin-portail, example-admin-vaultwarden, example-user-vaultwarden"
echo "  - perm-grafana        -> example-admin-portail, example-admin-grafana, example-user-grafana"
echo "  - perm-headscaleUI    -> example-admin-portail, example-admin-vpn"
echo "  - perm-syncin         -> example-admin-portail, example-admin-syncin, example-user-syncin"
echo "  - perm-mss            -> example-admin-portail, example-admin-mss, example-user-mss"
echo "  - perm-keycloakAccount-> example-admin-portail, example-user-portail"
echo "  - perm-keycloakAdmin  -> example-admin-portail"
echo ""
echo -e "${YELLOW}Actions suivantes :${NC}"
echo "  1. Verifier que les utilisateurs sont dans les bons groupes example-*"
echo "  2. Redemarrer portal-api : docker compose -f portal/compose.yaml restart portal-api"
echo "  3. Tester : curl -s https://portail.${DOMAIN}/api/authz/permissions"
echo ""
