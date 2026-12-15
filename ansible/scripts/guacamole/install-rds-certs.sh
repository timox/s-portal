#!/bin/bash
# =============================================================================
# Script d'installation des certificats RDS Gateway dans guacd
# =============================================================================
# Installe les certificats CA extraits par diagnose-rds-certificates.sh
# dans le conteneur guacamole-daemon pour la validation TLS
#
# Usage:
#   ./install-rds-certs.sh /tmp/rds-certs-YYYYMMDD-HHMMSS/
#   ./install-rds-certs.sh               # Cherche le dernier répertoire /tmp/rds-certs-*
#
# =============================================================================

set -euo pipefail

# Couleurs
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info() { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[OK]${NC} $1"; }
log_warning() { echo -e "${YELLOW}[WARNING]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }

# Répertoire destination sur l'hôte (monté dans guacd)
DEST_DIR="/data/guacamole/ca-certs"
GUACD_CONTAINER="guacamole-daemon"

# Trouver le répertoire source
if [ -n "${1:-}" ]; then
    SOURCE_DIR="$1"
else
    # Chercher le dernier répertoire rds-certs
    SOURCE_DIR=$(ls -td /tmp/rds-certs-* 2>/dev/null | head -1)
    if [ -z "$SOURCE_DIR" ]; then
        log_error "Aucun répertoire /tmp/rds-certs-* trouvé"
        log_info "Usage: $0 /chemin/vers/certificats/"
        log_info "Ou lancez d'abord: ./diagnose-rds-certificates.sh <gateway> <port>"
        exit 1
    fi
fi

if [ ! -d "$SOURCE_DIR" ]; then
    log_error "Répertoire non trouvé: $SOURCE_DIR"
    exit 1
fi

echo ""
log_info "=== Installation des certificats RDS Gateway ==="
echo ""
log_info "Source: $SOURCE_DIR"
log_info "Destination: $DEST_DIR"
echo ""

# Créer le répertoire destination
mkdir -p "$DEST_DIR"

# Compter et copier les certificats
cert_count=0
for cert in "$SOURCE_DIR"/*.pem "$SOURCE_DIR"/*.crt 2>/dev/null; do
    [ -f "$cert" ] || continue

    filename=$(basename "$cert")

    # Convertir .pem en .crt (requis par update-ca-certificates)
    if [[ "$filename" == *.pem ]]; then
        new_filename="${filename%.pem}.crt"
    else
        new_filename="$filename"
    fi

    # Préfixer pour éviter conflits
    dest_file="$DEST_DIR/rds-$new_filename"

    cp "$cert" "$dest_file"
    chmod 644 "$dest_file"
    log_success "Copié: $filename -> rds-$new_filename"
    cert_count=$((cert_count + 1))
done

if [ "$cert_count" -eq 0 ]; then
    log_warning "Aucun certificat trouvé dans $SOURCE_DIR"
    log_info "Vérifiez que le répertoire contient des fichiers .pem ou .crt"
    exit 1
fi

echo ""
log_success "$cert_count certificat(s) installé(s) dans $DEST_DIR"
echo ""

# Vérifier si le conteneur existe et tourne
if docker ps --format '{{.Names}}' | grep -q "^${GUACD_CONTAINER}$"; then
    log_info "Redémarrage du conteneur $GUACD_CONTAINER..."
    docker restart "$GUACD_CONTAINER"

    # Attendre que le conteneur soit healthy
    log_info "Attente du démarrage..."
    sleep 5

    if docker ps --format '{{.Names}}' | grep -q "^${GUACD_CONTAINER}$"; then
        log_success "Conteneur $GUACD_CONTAINER redémarré"

        # Vérifier que les certificats sont chargés
        echo ""
        log_info "Vérification des certificats dans le conteneur:"
        docker exec "$GUACD_CONTAINER" ls -la /usr/local/share/ca-certificates/custom/ 2>/dev/null || \
            log_warning "Impossible de lister les certificats dans le conteneur"
    else
        log_error "Le conteneur $GUACD_CONTAINER ne démarre pas correctement"
        log_info "Vérifiez les logs: docker logs $GUACD_CONTAINER"
    fi
else
    log_warning "Conteneur $GUACD_CONTAINER non trouvé ou arrêté"
    log_info "Les certificats seront chargés au prochain démarrage"
    log_info "Commande: docker compose restart guacamole-daemon"
fi

echo ""
log_info "=== Installation terminée ==="
echo ""
log_info "Si vous utilisez ignore-cert: true, vous pouvez le désactiver maintenant"
log_info "et tester la connexion RDS avec validation du certificat."
echo ""
