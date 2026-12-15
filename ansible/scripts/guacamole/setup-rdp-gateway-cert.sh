#!/bin/bash
# =============================================================================
# Script d'extraction et installation du certificat CA depuis Gateway RDS
# =============================================================================
# Ce script automatise l'extraction du certificat CA racine depuis une Gateway
# RDS et l'installe dans le système pour permettre à Guacamole de valider les
# connexions RDP sans utiliser ignore-cert=true.
#
# Usage:
#   ./setup-rdp-gateway-cert.sh <hostname> [port]
#
# Exemples:
#   ./setup-rdp-gateway-cert.sh gwrds.example.com          # Gateway RDS (HTTPS:443)
#   ./setup-rdp-gateway-cert.sh gwrds.example.com 443      # Gateway RDS explicite
#   ./setup-rdp-gateway-cert.sh srv-rds.example.com 3389   # Serveur RDS direct
#
# Prérequis:
#   - openssl
#   - sudo (si non root)
#
# =============================================================================

set -euo pipefail

# Couleurs pour output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Fonctions utilitaires
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[OK]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Vérifier les prérequis
check_prerequisites() {
    log_info "Vérification des prérequis..."

    if ! command -v openssl &> /dev/null; then
        log_error "openssl n'est pas installé"
        exit 1
    fi

    if [ "$EUID" -ne 0 ] && ! command -v sudo &> /dev/null; then
        log_error "Ce script nécessite sudo ou root pour installer les certificats"
        exit 1
    fi

    log_success "Prérequis vérifiés"
}

# Afficher l'usage
usage() {
    echo "Usage: $0 <hostname> [port]"
    echo ""
    echo "Arguments:"
    echo "  hostname    Nom d'hôte ou IP de la Gateway RDS (ou serveur RDS)"
    echo "  port        Port (défaut: 443 pour Gateway RDS, ou 3389 pour RDS direct)"
    echo ""
    echo "Exemples:"
    echo "  $0 gwrds.example.com              # Gateway RDS (HTTPS:443)"
    echo "  $0 gwrds.example.com 443          # Gateway RDS explicite"
    echo "  $0 srv-rds.example.com 3389       # Serveur RDS direct"
    exit 1
}

# Parser les arguments
if [ $# -lt 1 ]; then
    usage
fi

GATEWAY_HOST="$1"
GATEWAY_PORT="${2:-443}"

# Répertoires
TEMP_DIR=$(mktemp -d)
CERT_DIR="/usr/local/share/ca-certificates"

trap "rm -rf $TEMP_DIR" EXIT

log_info "======================================"
log_info "Configuration Gateway RDS"
log_info "======================================"
log_info "Hôte: $GATEWAY_HOST"
log_info "Port: $GATEWAY_PORT"
log_info ""

# Vérifier prérequis
check_prerequisites

# Étape 1 : Tester la connectivité
log_info "Test de connectivité vers $GATEWAY_HOST:$GATEWAY_PORT..."

if ! timeout 5 bash -c "cat < /dev/null > /dev/tcp/$GATEWAY_HOST/$GATEWAY_PORT" 2>/dev/null; then
    log_error "Impossible de se connecter à $GATEWAY_HOST:$GATEWAY_PORT"
    log_error "Vérifiez:"
    log_error "  - Le hostname/IP est correct"
    log_error "  - Le port est accessible (firewall?)"
    log_error "  - Le serveur RDS est démarré"
    exit 1
fi

log_success "Connectivité OK"

# Étape 2 : Extraire la chaîne de certificats
log_info "Extraction de la chaîne de certificats depuis $GATEWAY_HOST..."

CERT_CHAIN="$TEMP_DIR/cert-chain.pem"

# Gateway RDS utilise HTTPS (port 443), pas RDP direct
# Serveurs RDS directs utilisent le port 3389
if [ "$GATEWAY_PORT" = "443" ]; then
    # Gateway RDS (HTTPS)
    log_info "Connexion HTTPS vers Gateway RDS..."
    timeout 10 openssl s_client -connect "$GATEWAY_HOST:$GATEWAY_PORT" -showcerts -servername "$GATEWAY_HOST" 2>/dev/null | \
        awk '/BEGIN CERTIFICATE/,/END CERTIFICATE/ {print}' > "$CERT_CHAIN" || {
        log_error "Impossible d'extraire les certificats via HTTPS"
        log_error "Vérifiez que $GATEWAY_HOST:$GATEWAY_PORT est une Gateway RDS accessible"
        exit 1
    }
else
    # Serveur RDS direct (port 3389)
    log_info "Connexion RDP vers serveur RDS..."
    if timeout 10 openssl s_client -connect "$GATEWAY_HOST:$GATEWAY_PORT" -starttls rdp -showcerts 2>/dev/null | \
        awk '/BEGIN CERTIFICATE/,/END CERTIFICATE/ {print}' > "$CERT_CHAIN"; then
        :
    else
        log_warning "Handshake STARTTLS RDP échoué, tentative TLS directe..."
        if ! timeout 10 openssl s_client -connect "$GATEWAY_HOST:$GATEWAY_PORT" -showcerts 2>/dev/null | \
            awk '/BEGIN CERTIFICATE/,/END CERTIFICATE/ {print}' > "$CERT_CHAIN"; then
            log_error "Impossible d'extraire les certificats via RDP"
            log_error "Le serveur RDS n'utilise peut-être pas SSL/TLS sur ce port"
            exit 1
        fi
    fi
fi

if [ ! -s "$CERT_CHAIN" ]; then
    log_error "Aucun certificat extrait. La Gateway RDS utilise-t-elle SSL/TLS?"
    exit 1
fi

log_success "Certificats extraits"

# Étape 3 : Séparer les certificats individuels
log_info "Séparation des certificats de la chaîne..."

cd "$TEMP_DIR"
csplit -f cert- -z "$CERT_CHAIN" '/-----BEGIN CERTIFICATE-----/' '{*}' >/dev/null 2>&1

CERT_FILES=(cert-*)
CERT_COUNT=${#CERT_FILES[@]}

log_success "Trouvé $CERT_COUNT certificat(s)"

# Étape 4 : Identifier chaque certificat
log_info ""
log_info "Analyse de la chaîne de certificats:"
log_info "======================================"

declare -a CERT_INFO
ROOT_CA_FILE=""

for i in "${!CERT_FILES[@]}"; do
    cert_file="${CERT_FILES[$i]}"

    subject=$(openssl x509 -in "$cert_file" -noout -subject 2>/dev/null | sed 's/subject=//')
    issuer=$(openssl x509 -in "$cert_file" -noout -issuer 2>/dev/null | sed 's/issuer=//')

    echo ""
    log_info "Certificat #$((i+1)): $cert_file"
    echo "  Subject: $subject"
    echo "  Issuer:  $issuer"

    # Déterminer le type de certificat
    if [ "$subject" = "$issuer" ]; then
        cert_type="CA RACINE (auto-signé)"
        ROOT_CA_FILE="$cert_file"
        log_success "  Type: $cert_type ← CELUI À INSTALLER"
    elif echo "$subject" | grep -qiE "CN=.*\.[a-z]{2,}"; then
        # Certificat avec FQDN (toute extension: .fr, .lan, .com, etc.)
        cert_type="Certificat serveur (feuille)"
        log_info "  Type: $cert_type"
    else
        cert_type="CA intermédiaire"
        log_warning "  Type: $cert_type"
    fi

    CERT_INFO[$i]="$cert_type"
done

echo ""

# Vérifier qu'on a trouvé le CA racine
if [ -z "$ROOT_CA_FILE" ]; then
    log_error "Aucun certificat CA racine trouvé dans la chaîne"
    log_error ""
    log_error "Causes possibles:"
    log_error "  - Le serveur RDS n'envoie pas la chaîne complète"
    log_error "  - Le certificat est signé par une CA externe (Let's Encrypt, DigiCert, etc.)"
    log_error ""
    log_warning "Solutions:"
    log_warning "  1. Si CA externe reconnue: Rien à faire, déjà dans le système"
    log_warning "  2. Si CA interne: Récupérer manuellement le certificat CA racine depuis:"
    log_warning "     - Active Directory (Autorité de certification)"
    log_warning "     - Serveur Windows: certmgr.msc → Autorités racines → Exporter"
    log_warning "     - Admin réseau"
    exit 1
fi

# Étape 5 : Extraire les informations du CA racine
log_info "======================================"
log_info "Certificat CA Racine identifié"
log_info "======================================"

CA_SUBJECT=$(openssl x509 -in "$ROOT_CA_FILE" -noout -subject | sed 's/subject=//')
CA_FINGERPRINT=$(openssl x509 -in "$ROOT_CA_FILE" -noout -fingerprint -sha256 | sed 's/SHA256 Fingerprint=//')

echo "Subject: $CA_SUBJECT"
echo "Empreinte SHA256: $CA_FINGERPRINT"
echo ""

# Extraire le CN pour générer un nom de fichier propre
CA_CN=$(echo "$CA_SUBJECT" | grep -oP 'CN\s*=\s*\K[^,]+' | head -1 | tr ' ' '_' | tr '[:upper:]' '[:lower:]')

if [ -z "$CA_CN" ]; then
    CA_CN="rdp-gateway-ca"
fi

CA_DEST_FILE="$CERT_DIR/${CA_CN}.crt"

# Étape 6 : Vérifier si le certificat est déjà installé
if [ -f "$CA_DEST_FILE" ]; then
    log_warning "Le certificat CA existe déjà: $CA_DEST_FILE"

    EXISTING_FINGERPRINT=$(openssl x509 -in "$CA_DEST_FILE" -noout -fingerprint -sha256 2>/dev/null | sed 's/SHA256 Fingerprint=//')

    if [ "$EXISTING_FINGERPRINT" = "$CA_FINGERPRINT" ]; then
        log_success "Le certificat installé est identique (même empreinte)"
        log_info "Aucune action nécessaire"

        read -p "Voulez-vous forcer la réinstallation? (y/N): " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            log_info "Annulé par l'utilisateur"
            exit 0
        fi
    else
        log_warning "Le certificat installé a une empreinte différente!"
        log_warning "Installé: $EXISTING_FINGERPRINT"
        log_warning "Nouveau:  $CA_FINGERPRINT"

        read -p "Voulez-vous remplacer l'ancien certificat? (y/N): " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            log_info "Annulé par l'utilisateur"
            exit 0
        fi
    fi
fi

# Étape 7 : Installer le certificat CA racine
log_info "Installation du certificat CA dans le système..."

# Utiliser sudo si non root
if [ "$EUID" -ne 0 ]; then
    SUDO="sudo"
else
    SUDO=""
fi

$SUDO cp "$ROOT_CA_FILE" "$CA_DEST_FILE"
$SUDO chmod 644 "$CA_DEST_FILE"

log_success "Certificat copié vers: $CA_DEST_FILE"

# Étape 8 : Mettre à jour le magasin de certificats système
log_info "Mise à jour du magasin de certificats système..."

$SUDO update-ca-certificates --fresh >/dev/null 2>&1

log_success "Magasin de certificats mis à jour"

# Étape 9 : Vérifier l'installation
log_info "Vérification de l'installation..."

if openssl verify -CAfile /etc/ssl/certs/ca-certificates.crt "$TEMP_DIR/cert-00" >/dev/null 2>&1; then
    log_success "Validation du certificat serveur: OK"
else
    log_warning "La validation complète nécessite peut-être les certificats intermédiaires"
fi

# Étape 10 : Tester avec openssl
log_info "Test de connexion SSL/TLS..."

if echo | timeout 5 openssl s_client -connect "$GATEWAY_HOST:$GATEWAY_PORT" -CAfile /etc/ssl/certs/ca-certificates.crt 2>&1 | grep -q "Verify return code: 0"; then
    log_success "Connexion SSL/TLS validée avec succès!"
else
    log_warning "La connexion fonctionne mais la validation complète peut nécessiter les CA intermédiaires"
fi

# Étape 11 : Redémarrer les services Guacamole
log_info ""
log_info "======================================"
log_info "Services à redémarrer"
log_info "======================================"

echo ""
log_warning "Pour appliquer les changements, redémarrez les services Guacamole:"
echo ""
echo "  cd /home/user/pomeguac/environments/prod"
echo "  docker compose restart guacamole-app guacd"
echo ""

read -p "Voulez-vous redémarrer les services maintenant? (y/N): " -n 1 -r
echo

if [[ $REPLY =~ ^[Yy]$ ]]; then
    COMPOSE_DIR="/home/user/pomeguac/environments/prod"

    if [ -f "$COMPOSE_DIR/docker-compose.yml" ]; then
        log_info "Redémarrage de guacamole-app et guacd..."

        cd "$COMPOSE_DIR"
        docker compose restart guacamole-app guacd

        log_success "Services redémarrés"
    else
        log_error "Fichier docker-compose.yml introuvable dans $COMPOSE_DIR"
        log_warning "Redémarrez manuellement les services"
    fi
fi

# Étape 12 : Récapitulatif et prochaines étapes
log_info ""
log_info "======================================"
log_info "Installation terminée avec succès!"
log_info "======================================"
echo ""
echo "Certificat CA installé:"
echo "  Fichier: $CA_DEST_FILE"
echo "  Subject: $CA_SUBJECT"
echo "  Empreinte: $CA_FINGERPRINT"
echo ""
log_info "Prochaines étapes:"
echo ""
echo "1. Configuration Guacamole (connexion RDP):"
echo "   - Hostname: $GATEWAY_HOST"
echo "   - Port: $GATEWAY_PORT"
echo "   - Security: nla"
echo "   - Ignore cert: false (ou laisser vide)"
echo ""
echo "2. Alternative - Utiliser l'empreinte du certificat:"
echo "   - cert-fingerprints: $CA_FINGERPRINT"
echo ""
echo "3. Tester la connexion RDP via Guacamole"
echo ""
echo "4. Si problème, vérifier les logs:"
echo "   docker logs guacd"
echo ""
log_success "Script terminé!"
