#!/bin/bash
# =============================================================================
# Installation du certificat USERTrust RSA CA dans Guacamole
# =============================================================================
# Ce script installe le certificat CA USERTrust (utilisé par les serveurs RDS)
# dans le système hôte ET dans les conteneurs Docker Guacamole.
#
# Usage:
#   ./install-usertrust-ca.sh
#
# À exécuter sur le serveur hébergeant Guacamole
#
# =============================================================================

set -euo pipefail

# Couleurs pour output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[OK]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

log_info "============================================"
log_info "Installation Certificat USERTrust RSA CA"
log_info "============================================"
echo ""

CURRENT_IP=$(hostname -I | awk '{print $1}')
log_info "Serveur: $(hostname) ($CURRENT_IP)"

# Chercher le certificat dans /data/certs en priorité
if [ -f "/data/certs/usertrust-rsa-ca.crt" ]; then
    log_info "Certificat trouvé dans /data/certs"
    CERT_FILE="/data/certs/usertrust-rsa-ca.crt"
elif [ -f "/data/certs/ca.crt" ]; then
    log_info "Utilisation du CA depuis /data/certs/ca.crt"
    CERT_FILE="/data/certs/ca.crt"
else
    log_info "Création du certificat USERTrust RSA CA..."
    CERT_FILE="/tmp/usertrust-rsa-ca.crt"
    cat > "$CERT_FILE" <<'EOF'
-----BEGIN CERTIFICATE-----
MIIF3jCCA8agAwIBAgIQAf1tMPyjylGoG7xkDjUDLTANBgkqhkiG9w0BAQwFADCB
iDELMAkGA1UEBhMCVVMxEzARBgNVBAgTCk5ldyBKZXJzZXkxFDASBgNVBAcTC0pl
cnNleSBDaXR5MR4wHAYDVQQKExVUaGUgVVNFUlRSVVNUIE5ldHdvcmsxLjAsBgNV
BAMTJVVTRVJUcnVzdCBSU0EgQ2VydGlmaWNhdGlvbiBBdXRob3JpdHkwHhcNMTAw
MjAxMDAwMDAwWhcNMzgwMTE4MjM1OTU5WjCBiDELMAkGA1UEBhMCVVMxEzARBgNV
BAgTCk5ldyBKZXJzZXkxFDASBgNVBAcTC0plcnNleSBDaXR5MR4wHAYDVQQKExVU
aGUgVVNFUlRSVVNUIE5ldHdvcmsxLjAsBgNVBAMTJVVTRVJUcnVzdCBSU0EgQ2Vy
dGlmaWNhdGlvbiBBdXRob3JpdHkwggIiMA0GCSqGSIb3DQEBAQUAA4ICDwAwggIK
AoICAQCAEmUXNg7D2wiz0KxXDXbtzSfTTK1Qg2HiqiBNCS1kCdzOiZ/MPans9s/B
3PHTsdZ7NygRK0faOca8Ohm0X6a9fZ2jY0K2dvKpOyuR+OJv0OwWIJAJPuLodMkY
tJHUYmTbf6MG8YgYapAiPLz+E/CHFHv25B+O1ORRxhFnRghRy4YUVD+8M/5+bJz/
Fp0YvVGONaanZshyZ9shZrHUm3gDwFA66Mzw3LyeTP6vBZY1H1dat//O+T23LLb2
VN3I5xI6Ta5MirdcmrS3ID3KfyI0rn47aGYBROcBTkZTmzNg95S+UzeQc0PzMsNT
79uq/nROacdrjGCT3sTHDN/hMq7MkztReJVni+49Vv4M0GkPGw/zJSZrM233bkf6
c0Plfg6lZrEpfDKEY1WJxA3Bk1QwGROs0303p+tdOmw1XNtB1xLaqUkL39iAigmT
Yo61Zs8liM2EuLE/pDkP2QKe6xJMlXzzawWpXhaDzLhn4ugTncxbgtNMs+1b/97l
c6wjOy0AvzVVdAlJ2ElYGn+SNuZRkg7zJn0cTRe8yexDJtC/QV9AqURE9JnnV4ee
UB9XVKg+/XRjL7FQZQnmWEIuQxpMtPAlR1n6BB6T1CZGSlCBst6+eLf8ZxXhyVeE
Hg9j1uliutZfVS7qXMYoCAQlObgOK6nyTJccBz8NUvXt7y+CDwIDAQABo0IwQDAd
BgNVHQ4EFgQUU3m/WqorSs9UgOHYm8Cd8rIDZsswDgYDVR0PAQH/BAQDAgEGMA8G
A1UdEwEB/wQFMAMBAf8wDQYJKoZIhvcNAQEMBQADggIBAFzUfA3P9wF9QZllDHPF
Up/L+M+ZBn8b2kMVn54CVVeWFPFSPCeHlCjtHzoBN6J2/FNQwISbxmtOuowhT6KO
VWKR82kV2LyI48SqC/3vqOlLVSoGIG1VeCkZ7l8wXEskEVX/JJpuXior7gtNn3/3
ATiUFJVDBwn7YKnuHKsSjKCaXqeYalltiz8I+8jRRa8YFWSQEg9zKC7F4iRO/Fjs
8PRF/iKz6y+O0tlFYQXBl2+odnKPi4w2r78NBc5xjeambx9spnFixdjQg3IM8WcR
iQycE0xyNN+81XHfqnHd4blsjDwSXWXavVcStkNr/+XeTWYRUc+ZruwXtuhxkYze
Sf7dNXGiFSeUHM9h4ya7b6NnJSFd5t0dCy5oGzuCr+yDZ4XUmFF0sbmZgIn/f3gZ
XHlKYC6SQK5MNyosycdiyA5d9zZbyuAlJQG03RoHnHcAP9Dc1ew91Pq7P8yF1m9/
qS3fuQL39ZeatTXaw2ewh0qpKJ4jjv9cJ2vhsE/zB+4ALtRZh8tSQZXq9EfX7mRB
VXyNWQKV3WKdwrnuWih0hKWbt5DHDAff9Yk2dDLWKMGwsAvgnEzDHNb842m1R0aB
L6KCq9NjRHDEjf8tM7qtj3u1cIiuPhnPQCjY/MiQu12ZIvVS5ljFH4gxQ+6IHdfG
jjxDah2nGN59PRbxYvnKkKj9
-----END CERTIFICATE-----
EOF
fi

log_success "Certificat utilisé: $CERT_FILE"

# Vérifier le certificat
log_info "Vérification du certificat..."
openssl x509 -in "$CERT_FILE" -text -noout | grep -A2 "Subject:"
echo ""

# 1. Installer dans le système hôte
log_info "Installation dans le système hôte..."
sudo cp "$CERT_FILE" /usr/local/share/ca-certificates/usertrust-rsa-ca.crt
sudo chmod 644 /usr/local/share/ca-certificates/usertrust-rsa-ca.crt
sudo update-ca-certificates
log_success "Installé dans le système hôte"

GUACD_CONTAINER="guacamole-daemon"
GUAC_WEB_CONTAINER="guacamole-web"

# 2. Installer dans le conteneur guacd
log_info ""
log_info "Installation dans le conteneur ${GUACD_CONTAINER}..."
docker cp "$CERT_FILE" "${GUACD_CONTAINER}:/usr/local/share/ca-certificates/usertrust-rsa-ca.crt"
docker exec "$GUACD_CONTAINER" update-ca-certificates
log_success "Installé dans ${GUACD_CONTAINER}"

# 3. Installer dans le conteneur guacamole-app
log_info ""
log_info "Installation dans le conteneur ${GUAC_WEB_CONTAINER}..."
docker cp "$CERT_FILE" "${GUAC_WEB_CONTAINER}:/usr/local/share/ca-certificates/usertrust-rsa-ca.crt"
docker exec "$GUAC_WEB_CONTAINER" update-ca-certificates
log_success "Installé dans ${GUAC_WEB_CONTAINER}"

# 4. Redémarrer les conteneurs
log_info ""
log_info "Redémarrage des conteneurs Guacamole..."
docker restart "$GUACD_CONTAINER" "$GUAC_WEB_CONTAINER"
log_success "Conteneurs redémarrés"

# Vérification
log_info ""
log_info "Vérification de l'installation..."

# Vérifier dans guacd
if docker exec "$GUACD_CONTAINER" ls /usr/local/share/ca-certificates/usertrust-rsa-ca.crt >/dev/null 2>&1; then
    log_success "Certificat présent dans ${GUACD_CONTAINER}"
else
    log_error "Certificat manquant dans ${GUACD_CONTAINER}"
fi

# Vérifier dans guacamole-app
if docker exec "$GUAC_WEB_CONTAINER" ls /usr/local/share/ca-certificates/usertrust-rsa-ca.crt >/dev/null 2>&1; then
    log_success "Certificat présent dans ${GUAC_WEB_CONTAINER}"
else
    log_error "Certificat manquant dans ${GUAC_WEB_CONTAINER}"
fi

# Nettoyage (seulement si fichier temporaire)
if [[ "$CERT_FILE" == "/tmp/"* ]]; then
    rm -f "$CERT_FILE"
    log_info "Fichier temporaire nettoyé"
fi

echo ""
log_info "============================================"
log_success "Installation Terminée avec Succès"
log_info "============================================"
echo ""
echo "Le certificat USERTrust RSA CA est maintenant installé:"
echo "  - Système hôte: /usr/local/share/ca-certificates/"
echo "  - Conteneur ${GUACD_CONTAINER}: /usr/local/share/ca-certificates/"
echo "  - Conteneur ${GUAC_WEB_CONTAINER}: /usr/local/share/ca-certificates/"
echo ""
echo "Prochaines étapes:"
echo "  1. Tester les connexions RDP dans Guacamole"
echo "  2. Vérifier qu'aucune erreur de certificat n'apparaît"
echo "  3. Consulter les logs si problème: docker logs guacd"
echo ""
log_success "Script terminé!"
