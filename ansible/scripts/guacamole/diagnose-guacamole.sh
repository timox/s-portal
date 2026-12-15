#!/bin/bash
# =============================================================================
# DIAGNOSTIC GUACAMOLE - Architecture OIDC (Keycloak)
# =============================================================================
# Verifie la configuration Guacamole avec authentification OIDC native
# Containers: guacamole-web, guacamole-daemon, guacamole-postgres
# Extensions: guacamole-auth-sso-openid, guacamole-auth-jdbc-postgresql
#
# Usage:
#   ./scripts/diagnose-guacamole.sh
# =============================================================================

set -e

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROD_DIR="$(dirname "$SCRIPT_DIR")"
ENV_FILE="${PROD_DIR}/.env"

if [ -f "$ENV_FILE" ]; then
    set -a
    source "$ENV_FILE"
    set +a
fi

DATA_DIR="${DATA_DIR:-/data}"
GUAC_VERSION="${GUACAMOLE_VERSION:-1.6.0}"
ISSUES=0

echo "=== DIAGNOSTIC GUACAMOLE OIDC ==="
echo ""

# 1. Configuration guacamole.properties
echo "1. VERIFICATION GUACAMOLE.PROPERTIES"
echo "====================================="

PROPS_FILE="${DATA_DIR}/guacamole/guacamole.properties"
if [ -f "$PROPS_FILE" ]; then
    echo -e "${GREEN}ok${NC} guacamole.properties existe"

    # Verifier config OIDC
    if grep -q "openid-issuer" "$PROPS_FILE" 2>/dev/null; then
        echo -e "${GREEN}ok${NC} Configuration OIDC presente"
        grep -E "^openid-(issuer|client-id|redirect-uri)" "$PROPS_FILE" 2>/dev/null | sed 's/^/   /'
    else
        echo -e "${RED}ERREUR${NC} Configuration OIDC absente dans guacamole.properties"
        ISSUES=$((ISSUES + 1))
    fi

    # Verifier extension-priority
    if grep -q "extension-priority" "$PROPS_FILE" 2>/dev/null; then
        PRIORITY=$(grep "extension-priority" "$PROPS_FILE")
        echo -e "${GREEN}ok${NC} $PRIORITY"
    else
        echo -e "${YELLOW}AVERTISSEMENT${NC} extension-priority non defini (ordre par defaut)"
    fi
    echo ""
else
    echo -e "${RED}ERREUR${NC} guacamole.properties MANQUANT"
    echo "   Fichier attendu : $PROPS_FILE"
    echo "   Regenerez avec : ansible-playbook ansible/deploy.yml --tags guacamole"
    ISSUES=$((ISSUES + 1))
    echo ""
fi

# 2. Extensions
echo "2. VERIFICATION DES EXTENSIONS"
echo "==============================="

EXT_DIR="${DATA_DIR}/guacamole/extensions"
if [ -d "$EXT_DIR" ]; then
    echo -e "${GREEN}ok${NC} Dossier extensions existe"

    # Verifier extension OIDC SSO
    if ls "$EXT_DIR"/guacamole-auth-sso-openid-*.jar >/dev/null 2>&1; then
        echo -e "${GREEN}ok${NC} Extension SSO OpenID presente: $(ls -1 "$EXT_DIR"/guacamole-auth-sso-openid-*.jar | xargs -I{} basename {})"
    else
        echo -e "${YELLOW}AVERTISSEMENT${NC} Extension SSO OpenID non trouvee dans $EXT_DIR"
        echo "   (peut etre incluse dans l'image Docker)"
    fi

    # Verifier extension JDBC
    if ls "$EXT_DIR"/guacamole-auth-jdbc-postgresql-*.jar >/dev/null 2>&1; then
        echo -e "${GREEN}ok${NC} Extension JDBC PostgreSQL presente"
    else
        echo -e "${YELLOW}AVERTISSEMENT${NC} Extension JDBC PostgreSQL non trouvee dans $EXT_DIR"
        echo "   (peut etre incluse dans l'image Docker)"
    fi

    # Verifier absence d'extension obsolete (http-header)
    if ls "$EXT_DIR"/guacamole-auth-header-*.jar >/dev/null 2>&1; then
        echo -e "${RED}ERREUR${NC} Extension HTTP Header OBSOLETE trouvee"
        echo "   Supprimez: rm $EXT_DIR/guacamole-auth-header-*.jar"
        echo "   L'authentification utilise maintenant OIDC natif"
        ISSUES=$((ISSUES + 1))
    fi

    echo ""
    echo "Extensions presentes:"
    ls -1h "$EXT_DIR"/*.jar 2>/dev/null | sed 's/^/   /' || echo "   (aucune extension extra)"
    echo ""
else
    echo -e "${YELLOW}AVERTISSEMENT${NC} Dossier extensions-extra n'existe pas ($EXT_DIR)"
    echo "   Les extensions de base sont dans l'image Docker"
    echo ""
fi

# 3. Containers
echo "3. ETAT DES CONTAINERS"
echo "======================="

if ! command -v docker &>/dev/null; then
    echo -e "${YELLOW}AVERTISSEMENT${NC} Docker non disponible"
    echo ""
else
    for container in guacamole-web guacamole-daemon guacamole-postgres; do
        STATUS=$(docker inspect -f '{{.State.Status}}' "$container" 2>/dev/null || echo "absent")
        if [ "$STATUS" = "running" ]; then
            HEALTH=$(docker inspect -f '{{.State.Health.Status}}' "$container" 2>/dev/null || echo "no healthcheck")
            echo -e "${GREEN}ok${NC} $container: running ($HEALTH)"
        else
            echo -e "${RED}ERREUR${NC} $container: $STATUS"
            ISSUES=$((ISSUES + 1))
        fi
    done
    echo ""

    # 4. Logs recents
    echo "4. LOGS RECENTS GUACAMOLE-WEB"
    echo "=============================="

    if docker ps -q -f name=guacamole-web &>/dev/null; then
        echo "Erreurs et authentification:"
        docker logs guacamole-web --tail 50 2>&1 | grep -iE "ERROR|openid|OIDC|extension|Authentication" | tail -10 || echo "   Aucune erreur recente"
        echo ""
    else
        echo -e "${RED}ERREUR${NC} Container guacamole-web non trouve"
        echo ""
    fi

    # 5. Volumes montes
    echo "5. VOLUMES MONTES"
    echo "=================="

    if docker inspect guacamole-web >/dev/null 2>&1; then
        docker inspect guacamole-web --format '{{range .Mounts}}{{.Source}} -> {{.Destination}} ({{.Mode}}){{"\n"}}{{end}}' 2>/dev/null | grep -v '^$' | sed 's/^/   /'
        echo ""
    fi

    # 6. Base de donnees
    echo "6. BASE DE DONNEES POSTGRESQL"
    echo "=============================="

    if docker ps -q -f name=guacamole-postgres &>/dev/null; then
        TABLE_COUNT=$(docker exec -e PGPASSWORD="${GUACAMOLE_DB_PASSWORD}" guacamole-postgres \
            psql -U guacamole_user -d guacamole_db -t -c \
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_name LIKE 'guacamole_%';" \
            2>/dev/null | xargs || echo "erreur")
        echo "   Tables Guacamole: $TABLE_COUNT"

        USER_COUNT=$(docker exec -e PGPASSWORD="${GUACAMOLE_DB_PASSWORD}" guacamole-postgres \
            psql -U guacamole_user -d guacamole_db -t -c \
            "SELECT COUNT(*) FROM guacamole_entity WHERE type = 'USER';" \
            2>/dev/null | xargs || echo "erreur")
        echo "   Utilisateurs: $USER_COUNT"

        CONN_COUNT=$(docker exec -e PGPASSWORD="${GUACAMOLE_DB_PASSWORD}" guacamole-postgres \
            psql -U guacamole_user -d guacamole_db -t -c \
            "SELECT COUNT(*) FROM guacamole_connection;" \
            2>/dev/null | xargs || echo "erreur")
        echo "   Connexions: $CONN_COUNT"
        echo ""
    else
        echo -e "${RED}ERREUR${NC} Container PostgreSQL non trouve"
        ISSUES=$((ISSUES + 1))
        echo ""
    fi

    # 7. Connectivite OIDC
    echo "7. CONNECTIVITE OIDC"
    echo "====================="

    if [ -n "${KEYCLOAK_ISSUER}" ]; then
        echo "   Issuer: ${KEYCLOAK_ISSUER}"
        if docker exec guacamole-web curl -sf "${KEYCLOAK_ISSUER}/.well-known/openid-configuration" >/dev/null 2>&1; then
            echo -e "${GREEN}ok${NC} Keycloak OIDC discovery accessible depuis guacamole-web"
        else
            echo -e "${RED}ERREUR${NC} Keycloak OIDC discovery inaccessible depuis guacamole-web"
            echo "   Verifiez: reseau Docker, certificats CA, variable KEYCLOAK_ISSUER"
            ISSUES=$((ISSUES + 1))
        fi
    else
        echo -e "${YELLOW}AVERTISSEMENT${NC} KEYCLOAK_ISSUER non defini dans .env"
    fi
    echo ""
fi

# Resume
echo "=== RESUME ==="
echo ""

if [ $ISSUES -eq 0 ]; then
    echo -e "${GREEN}Configuration semble correcte${NC}"
    echo ""
    echo "Si le SSO ne fonctionne pas:"
    echo "   1. Verifier les logs: docker logs guacamole-web --tail 100"
    echo "   2. Verifier le client Keycloak (redirect URIs, mappers)"
    echo "   3. Tester: https://guacamole.${DOMAIN:-example.com}/guacamole/"
else
    echo -e "${RED}$ISSUES probleme(s) detecte(s)${NC}"
    echo ""
    echo "Action recommandee:"
    echo "   cd $PROD_DIR"
    echo "   ansible-playbook ansible/deploy.yml --tags guacamole"
fi

echo ""
echo "==================================="
