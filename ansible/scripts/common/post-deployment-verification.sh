#!/bin/bash
# Script de vérification post-déploiement oauth2-proxy (environnement de test)
# Tests complets après déploiement

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "${SCRIPT_DIR}")"
FAILED_TESTS=0

# Fonctions utilitaires
log_success() { echo " $1"; }
log_warning() { echo "️  $1"; }
log_error() { echo " $1"; FAILED_TESTS=$((FAILED_TESTS + 1)); }
log_info() { echo "ℹ  $1"; }
log_test() { echo "🧪 $1"; }

normalize_keycloak_variables() {
    if [ -z "${KEYCLOAK_ISSUER:-}" ]; then
        if [ -n "${KEYCLOAK_URL:-}" ] && [ -n "${KEYCLOAK_REALM:-}" ]; then
            local base_url="${KEYCLOAK_URL%/}"
            KEYCLOAK_ISSUER="${base_url}/realms/${KEYCLOAK_REALM}"
        fi
    fi

    if [ -n "${KEYCLOAK_ISSUER:-}" ] && [ -z "${KEYCLOAK_URL:-}" ]; then
        local issuer_trimmed="${KEYCLOAK_ISSUER%/}"
        if [[ "$issuer_trimmed" == *"/realms/"* ]]; then
            KEYCLOAK_URL="${issuer_trimmed%%/realms/*}"
        else
            KEYCLOAK_URL="$issuer_trimmed"
        fi
    fi
}

check_keycloak_discovery() {
    if [ -z "${KEYCLOAK_ISSUER:-}" ]; then
        return
    fi

    local issuer_trimmed="${KEYCLOAK_ISSUER%/}"
    local discovery_url="${issuer_trimmed}/.well-known/openid-configuration"

    if command -v curl >/dev/null 2>&1; then
        if curl -fsS --connect-timeout 10 "$discovery_url" >/dev/null; then
            log_success "Découverte OIDC accessible (${discovery_url})"
        else
            log_error "Découverte OIDC injoignable (${discovery_url})"
        fi
    elif command -v wget >/dev/null 2>&1; then
        if wget -q --spider --timeout=10 "$discovery_url"; then
            log_success "Découverte OIDC accessible (${discovery_url})"
        else
            log_error "Découverte OIDC injoignable (${discovery_url})"
        fi
    else
        log_warning "curl/wget non disponibles pour tester ${discovery_url}"
    fi
}

# Chargement variables environnement
if [ -f "${PROJECT_DIR}/.env" ]; then
    export $(grep -v '^#' "${PROJECT_DIR}/.env" | xargs)
fi

DOMAIN="${DOMAIN:-example.com}"
normalize_keycloak_variables

echo "=== VERIFICATION POST-DEPLOIEMENT OAUTH2-PROXY ==="
echo "Configuration:"
echo "   Domaine: ${DOMAIN}"
if [ -n "${KEYCLOAK_ISSUER:-}" ]; then
    echo "   Keycloak issuer: ${KEYCLOAK_ISSUER}"
elif [ -n "${KEYCLOAK_URL:-}" ]; then
    echo "   Keycloak: ${KEYCLOAK_URL}"
else
    echo "   Keycloak: (non défini)"
fi
echo ""

check_keycloak_discovery

# Test avec timeout
test_http() {
    local url="$1"
    local expected_code="$2"
    local timeout="${3:-10}"
    
    local response_code=$(timeout $timeout curl -s -k -o /dev/null -w "%{http_code}" "$url" 2>/dev/null || echo "000")
    
    if [ "$response_code" = "$expected_code" ]; then
        return 0
    else
        return 1
    fi
}

echo "=== 1. VERIFICATION CONTENEURS ==="

# Vérification tous les conteneurs requis
REQUIRED_CONTAINERS=("oauth2-proxy" "nginx-apps" "portal-nginx" "guacamole-postgres" "guacamole-daemon" "guacamole-web")

for container in "${REQUIRED_CONTAINERS[@]}"; do
    log_test "Conteneur $container"
    
    if docker ps --filter "name=${container}" --filter "status=running" | grep -q "${container}"; then
        # Vérifier santé conteneur
        local health_status=$(docker inspect "${container}" --format='{{.State.Health.Status}}' 2>/dev/null || echo "none")
        local status=$(docker inspect "${container}" --format='{{.State.Status}}' 2>/dev/null)
        
        if [ "$status" = "running" ]; then
            if [ "$health_status" = "healthy" ] || [ "$health_status" = "none" ]; then
                log_success "${container}: Running (santé: ${health_status})"
            else
                log_warning "${container}: Running mais santé: ${health_status}"
            fi
        else
            log_error "${container}: Statut ${status}"
        fi
        
        # Vérifier logs pour erreurs récentes
        if docker logs "${container}" --tail 20 2>&1 | grep -i "error\|fail\|fatal" | grep -v "INFO\|DEBUG" > /dev/null; then
            log_warning "${container}: Erreurs détectées dans les logs"
        fi
    else
        log_error "${container}: Conteneur non trouvé ou arrêté"
    fi
done

echo ""
echo "=== 2. VERIFICATION PORTS ET SERVICES ==="

# Test ports locaux
PORTS_TESTS=(
    "443:nginx Apps HTTPS"
    "44180:oauth2-proxy HTTPS"
    "8080:Portal Web"
    "8081:Guacamole Web"
    "9090:oauth2-proxy Metrics"
)

for port_test in "${PORTS_TESTS[@]}"; do
    port=$(echo "$port_test" | cut -d: -f1)
    service=$(echo "$port_test" | cut -d: -f2)
    
    log_test "Port $port ($service)"
    
    if ss -tlnp | grep -q ":${port} "; then
        log_success "Port ${port} en écoute"
        
        # Test connectivité HTTP/HTTPS
        if [ "$port" = "443" ]; then
            if test_http "https://localhost" "200" 5; then
                log_success "HTTPS localhost répond"
            else
                log_warning "HTTPS localhost ne répond pas (possiblement normal - certificat)"
            fi
        elif [ "$port" = "8080" ]; then
            if test_http "http://localhost:8080" "200" 5; then
                log_success "Portal web accessible"
            else
                log_error "Portal web inaccessible"
            fi
        elif [ "$port" = "8081" ]; then
            if test_http "http://localhost:8081/guacamole/" "200" 5; then
                log_success "Guacamole web accessible"
            else
                log_error "Guacamole web inaccessible"
            fi
        elif [ "$port" = "9090" ]; then
            if test_http "http://localhost:9090/metrics" "200" 5; then
                log_success "Métriques oauth2-proxy accessibles"
            else
                log_warning "Métriques oauth2-proxy inaccessibles"
            fi
        fi
    else
        log_error "Port ${port} non ouvert"
    fi
done

echo ""
echo "=== 3. VERIFICATION BASE DE DONNEES ==="

log_test "PostgreSQL Guacamole"

if docker exec guacamole-postgres pg_isready -U guacamole_user 2>/dev/null; then
    log_success "PostgreSQL opérationnel"
    
    # Test connexion à la base
    table_count=$(docker exec guacamole-postgres psql -U guacamole_user -d guacamole_db -t -c "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public';" 2>/dev/null | tr -d ' ')
    
    if [ "$table_count" -gt 0 ]; then
        log_success "Base Guacamole initialisée (${table_count} tables)"
    else
        log_error "Base Guacamole vide ou non initialisée"
    fi
else
    log_error "PostgreSQL inaccessible"
fi

echo ""
echo "=== 4. VERIFICATION CERTIFICATS ==="

log_test "Certificats SSL"

CERT_FILE="/data/certs/wildcard.${DOMAIN}.crt"
if [ -f "$CERT_FILE" ]; then
    # Test validité certificat
    if openssl x509 -in "$CERT_FILE" -text -noout > /dev/null 2>&1; then
        log_success "Certificat SSL valide"
        
        # Vérification expiration
        expiry_date=$(openssl x509 -in "$CERT_FILE" -noout -dates | grep "notAfter" | cut -d= -f2)
        days_left=$(( ($(date -d "$expiry_date" +%s) - $(date +%s)) / 86400 ))
        
        if [ "$days_left" -gt 30 ]; then
            log_success "Certificat valide ${days_left} jours"
        elif [ "$days_left" -gt 7 ]; then
            log_warning "Certificat expire dans ${days_left} jours"
        else
            log_error "Certificat expire dans ${days_left} jours"
        fi
    else
        log_error "Certificat SSL invalide"
    fi
else
    log_error "Certificat SSL manquant"
fi

echo ""
echo "=== 5. VERIFICATION OAUTH2-PROXY ==="

log_test "Configuration oauth2-proxy"

# Test endpoint de santé oauth2-proxy
if curl -s -k "https://localhost:44180/ping" 2>/dev/null | grep -q "OK\|pong"; then
    log_success "oauth2-proxy ping OK"
else
    log_warning "oauth2-proxy ping échoué"
fi

# Test métriques Prometheus
if curl -s "http://localhost:9090/metrics" | grep -q "oauth2_proxy_"; then
    log_success "Métriques oauth2-proxy disponibles"
else
    log_warning "Métriques oauth2-proxy indisponibles"
fi

# Vérifier variables d'environnement
if docker exec oauth2-proxy printenv | grep -q "OAUTH2_PROXY_CLIENT_SECRET"; then
    log_success "Variables d'environnement chargées"
else
    log_warning "Variables d'environnement manquantes"
fi

echo ""
echo "=== 6. VERIFICATION GUACAMOLE ==="

log_test "Interface Guacamole"

# Test page de connexion Guacamole
if curl -s "http://localhost:8081/guacamole/" | grep -q "guacamole"; then
    log_success "Interface Guacamole accessible"
else
    log_error "Interface Guacamole inaccessible"
fi

# Test API Guacamole
api_response=$(curl -s "http://localhost:8081/guacamole/api/languages" 2>/dev/null || echo "error")
if echo "$api_response" | grep -q "en"; then
    log_success "API Guacamole fonctionnelle"
else
    log_warning "API Guacamole possiblement inaccessible"
fi

echo ""
echo "=== 7. VERIFICATION RESEAU ==="

# Test résolution DNS interne
log_test "Résolution DNS interne"

if docker exec oauth2-proxy nslookup portal-nginx 2>/dev/null | grep -q "Name:"; then
    log_success "Résolution DNS conteneur OK"
else
    log_warning "Résolution DNS conteneur échouée"
fi

# Test connectivité entre conteneurs
log_test "Connectivité inter-conteneurs"

if docker exec oauth2-proxy wget -q --spider http://nginx-apps:80 2>/dev/null; then
    log_success "oauth2-proxy → nginx-apps OK"
else
    log_error "oauth2-proxy → nginx-apps échoué"
fi

if docker exec guacamole-web nc -z guacamole-daemon 4822 2>/dev/null; then
    log_success "Guacamole Web → Daemon OK"
else
    log_error "Guacamole Web → Daemon échoué"
fi

echo ""
echo "=== 8. VERIFICATION LOGS ==="

log_test "Analyse des logs"

# Vérifier erreurs dans les logs
error_count=0
for container in "${REQUIRED_CONTAINERS[@]}"; do
    if docker ps --filter "name=${container}" --filter "status=running" | grep -q "${container}"; then
        recent_errors=$(docker logs "${container}" --since 10m 2>&1 | grep -i "error\|fail\|fatal" | grep -v "INFO\|DEBUG" | wc -l)
        if [ "$recent_errors" -gt 0 ]; then
            log_warning "${container}: ${recent_errors} erreur(s) récente(s)"
            error_count=$((error_count + recent_errors))
        fi
    fi
done

if [ "$error_count" -eq 0 ]; then
    log_success "Aucune erreur récente dans les logs"
else
    log_warning "Total: ${error_count} erreur(s) récente(s) détectée(s)"
fi

echo ""
echo "=== 9. VERIFICATION RESSOURCES ==="

log_test "Utilisation ressources"

# Utilisation CPU/RAM des conteneurs
total_cpu=0
total_memory=0

for container in "${REQUIRED_CONTAINERS[@]}"; do
    if docker ps --filter "name=${container}" --filter "status=running" | grep -q "${container}"; then
        stats=$(docker stats "${container}" --no-stream --format "{{.CPUPerc}} {{.MemUsage}}" | head -1)
        cpu_percent=$(echo "$stats" | awk '{print $1}' | sed 's/%//')
        memory_usage=$(echo "$stats" | awk '{print $2}' | cut -d'/' -f1)
        
        # Convertir mémoire en MB si nécessaire
        if echo "$memory_usage" | grep -q "GiB"; then
            memory_mb=$(echo "$memory_usage" | sed 's/GiB//' | awk '{print int($1 * 1024)}')
        else
            memory_mb=$(echo "$memory_usage" | sed 's/MiB//')
        fi
        
        log_info "${container}: ${cpu_percent}% CPU, ${memory_usage} RAM"
        
        total_cpu=$(echo "$total_cpu + $cpu_percent" | bc -l 2>/dev/null || echo "$total_cpu")
        total_memory=$((total_memory + memory_mb))
    fi
done

log_info "Total estimé: ${total_cpu}% CPU, ${total_memory}MB RAM"

echo ""
echo "=== 10. TESTS FONCTIONNELS ==="

log_test "Tests de bout en bout"

# Test redirection oauth2-proxy
if curl -s -k -I "https://localhost:443" 2>/dev/null | grep -q "Location.*oauth2"; then
    log_success "Redirection authentification détectée"
else
    log_warning "Redirection authentification non détectée"
fi

# Test présence du portail sans authentification
portal_response=$(curl -s "http://localhost:8080" | head -c 100)
if echo "$portal_response" | grep -q -i "portail\|portal\|html"; then
    log_success "Page portail accessible directement"
else
    log_warning "Page portail inaccessible ou incorrecte"
fi

echo ""
echo "=== RESUME VERIFICATION ==="

if [ "$FAILED_TESTS" -eq 0 ]; then
    log_success "Tous les tests sont passés - DEPLOIEMENT REUSSI"
    echo ""
    echo " Le déploiement oauth2-proxy est opérationnel !"
    echo ""
    echo "Points d'accès:"
    echo "   • Portail principal: https://portail.${DOMAIN}"
    echo "   • Guacamole direct: http://localhost:8081/guacamole/"
    echo "   • Métriques: http://localhost:9090/metrics"
    echo ""
    echo "Prochaines étapes:"
    echo "   1. Configurer DNS: portail.${DOMAIN} → $(hostname -I | awk '{print $1}')"
    echo "   2. Finaliser configuration Keycloak"
    echo "   3. Tester authentification complète"
    echo "   4. Configurer connexions Guacamole"
    echo ""
    exit 0
elif [ "$FAILED_TESTS" -le 3 ]; then
    log_warning "${FAILED_TESTS} problème(s) détecté(s) - DEPLOIEMENT PARTIEL"
    echo ""
    echo "️  Le déploiement présente quelques problèmes mineurs."
    echo "   Vérifiez les points marqués en orange ci-dessus."
    echo ""
    exit 1
else
    log_error "${FAILED_TESTS} problèmes critiques détectés - DEPLOIEMENT ECHEC"
    echo ""
    echo "💥 Le déploiement a échoué ou présente des problèmes majeurs."
    echo ""
    echo "Actions recommandées:"
    echo "   1. Vérifier les logs: docker-compose logs"
    echo "   2. Redémarrer les services: docker-compose restart"
    echo "   3. Si nécessaire, restaurer sauvegarde: ./scripts/backup-restore.sh restore <timestamp>"
    echo ""
    exit 2
fi