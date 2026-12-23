#!/bin/bash
# =============================================================================
# Test de securite externe — a lancer depuis un poste HORS du reseau interne
# Usage: ./test-external.sh portail.example.com
# =============================================================================

DOMAIN="${1:?Usage: $0 <domaine> (ex: portail.example.com)}"
PASS=0
FAIL=0
WARN=0

# Couleurs
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

check() {
    local desc="$1"
    local expected="$2"
    local actual="$3"

    if [ "$actual" = "$expected" ]; then
        echo -e "  ${GREEN}OK${NC}  $desc (HTTP $actual)"
        ((PASS++))
    else
        echo -e "  ${RED}FAIL${NC} $desc (attendu $expected, recu $actual)"
        ((FAIL++))
    fi
}

warn() {
    local desc="$1"
    local detail="$2"
    echo -e "  ${YELLOW}WARN${NC} $desc — $detail"
    ((WARN++))
}

echo "============================================="
echo " Tests securite externe: $DOMAIN"
echo " Date: $(date)"
echo "============================================="
echo ""

# --- 1. Acces de base ---
echo "[1] Acces de base"
code=$(curl -sk -o /dev/null -w "%{http_code}" "https://$DOMAIN/")
check "HTTPS racine → redirect login" "302" "$code"

code=$(curl -s -o /dev/null -w "%{http_code}" "http://$DOMAIN/" 2>/dev/null)
if [ "$code" = "000" ]; then
    warn "HTTP → HTTPS redirect" "port 80 non joignable (Kemp ne forward peut-etre pas le HTTP)"
else
    check "HTTP → HTTPS redirect" "301" "$code"
fi

code=$(curl -sk -o /dev/null -w "%{http_code}" "https://$DOMAIN/healthz")
check "Health check public" "200" "$code"
echo ""

# --- 2. Blocage methodes dangereuses ---
echo "[2] Methodes HTTP dangereuses"
code=$(curl -sk -o /dev/null -w "%{http_code}" -X TRACE "https://$DOMAIN/")
check "TRACE bloque" "405" "$code"

code=$(curl -sk -o /dev/null -w "%{http_code}" -X CONNECT "https://$DOMAIN/" 2>/dev/null)
if [ "$code" = "000" ]; then
    warn "CONNECT bloque" "pas de reponse (normal, CONNECT est special)"
else
    check "CONNECT bloque" "405" "$code"
fi
echo ""

# --- 3. Blocage user-agents scanners ---
echo "[3] User-agents scanners"
for ua in "sqlmap/1.0" "Nikto/2.1.6" "Nmap Scripting Engine" "masscan/1.0" "nuclei/2.0"; do
    code=$(curl -sk -o /dev/null -w "%{http_code}" -A "$ua" "https://$DOMAIN/")
    check "UA '$ua'" "403" "$code"
done
echo ""

# --- 4. Chemins d'attaque ---
echo "[4] Chemins d'attaque"
for path in "/wp-admin/" "/.env" "/.git/config" "/phpmyadmin/" "/actuator/health" "/vendor/autoload.php" "/cgi-bin/test" "/solr/admin"; do
    code=$(curl -sk -o /dev/null -w "%{http_code}" "https://$DOMAIN$path")
    check "Path $path" "403" "$code"
done

# Extensions dangereuses
for path in "/dump.sql" "/backup.bak" "/config.php~"; do
    code=$(curl -sk -o /dev/null -w "%{http_code}" "https://$DOMAIN$path")
    check "Extension $path" "403" "$code"
done
echo ""

# --- 5. Injection headers ---
echo "[5] Injection headers (forge X-Forwarded-User)"
code=$(curl -sk -o /dev/null -w "%{http_code}" -H "X-Forwarded-User: admin-infra" "https://$DOMAIN/api/connections")
check "Header forge ignore (doit redirect)" "302" "$code"

code=$(curl -sk -o /dev/null -w "%{http_code}" -H "X-Forwarded-Groups: example-admin-portail" "https://$DOMAIN/api/docker/containers")
check "Groupe forge ignore (doit redirect)" "302" "$code"
echo ""

# --- 6. API sans authentification ---
echo "[6] API sans authentification"
for path in "/api/connections" "/api/credentials" "/api/applications" "/api/docker/containers" "/api/keycloak/clients"; do
    code=$(curl -sk -o /dev/null -w "%{http_code}" "https://$DOMAIN$path")
    if [ "$path" = "/api/keycloak/clients" ]; then
        check "API $path (reponse statique)" "200" "$code"
    else
        check "API $path sans auth" "302" "$code"
    fi
done
echo ""

# --- 7. Sous-domaines (si resolus) ---
echo "[7] Sous-domaines"
base=$(echo "$DOMAIN" | sed 's/^portail\.//')
for sub in "guacamole" "vault" "linshare" "kc" "sync"; do
    host="${sub}.${base}"
    code=$(curl -sk -o /dev/null -w "%{http_code}" -H "Host: $host" "https://$DOMAIN/" 2>/dev/null)
    if [ "$code" = "000" ]; then
        warn "$host" "non joignable"
    elif [ "$code" = "302" ] || [ "$code" = "200" ]; then
        echo -e "  ${GREEN}OK${NC}  $host repond (HTTP $code)"
        ((PASS++))
    else
        echo -e "  ${YELLOW}INFO${NC} $host retourne $code"
    fi
done
echo ""

# --- Resume ---
echo "============================================="
echo -e " Resultats: ${GREEN}$PASS OK${NC} / ${RED}$FAIL FAIL${NC} / ${YELLOW}$WARN WARN${NC}"
echo "============================================="

if [ "$FAIL" -gt 0 ]; then
    exit 1
fi
