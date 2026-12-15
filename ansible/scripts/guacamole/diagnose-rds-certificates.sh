#!/bin/bash
# =============================================================================
# Script de Diagnostic des Certificats RDS
# =============================================================================
# Analyse complète de la chaîne de certificats présentée par le Gateway RDS
# pour identifier les CA racines, intermédiaires, et détecter les doublons
#
# Usage:
#   ./diagnose-rds-certificates.sh [GATEWAY_HOST] [PORT]
#
# Exemples:
#   ./diagnose-rds-certificates.sh 10.0.0.10 443
#   ./diagnose-rds-certificates.sh 10.0.0.11 3389
#
# =============================================================================

set -euo pipefail

# Couleurs
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
MAGENTA='\033[0;35m'
NC='\033[0m' # No Color

log_info() { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[OK]${NC} $1"; }
log_warning() { echo -e "${YELLOW}[WARNING]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }
log_header() { echo -e "${MAGENTA}$1${NC}"; }
log_detail() { echo -e "${CYAN}  $1${NC}"; }

# Paramètres
GATEWAY_HOST="${1:-}"
if [ -z "$GATEWAY_HOST" ]; then
    echo "Usage: $0 <gateway-host> [port]" >&2
    echo "  Ex : $0 10.0.0.10 443" >&2
    exit 1
fi
GATEWAY_PORT="${2:-443}"

log_header "============================================"
log_header "  DIAGNOSTIC CERTIFICATS RDS"
log_header "============================================"
echo ""

log_info "Cible: $GATEWAY_HOST:$GATEWAY_PORT"
echo ""

# Vérifier connectivité
log_info "Test de connectivité..."
if ! timeout 5 bash -c "echo > /dev/tcp/$GATEWAY_HOST/$GATEWAY_PORT" 2>/dev/null; then
    log_error "Impossible de joindre $GATEWAY_HOST:$GATEWAY_PORT"
    log_error "Vérifiez le réseau et le firewall"
    exit 1
fi
log_success "Connectivité OK"
echo ""

# Créer répertoire temporaire
WORK_DIR=$(mktemp -d)
trap "rm -rf $WORK_DIR" EXIT

cd "$WORK_DIR"

# Extraire la chaîne complète
log_info "Extraction de la chaîne de certificats..."

if [ "$GATEWAY_PORT" = "443" ]; then
    # Gateway RDS (HTTPS)
    timeout 10 openssl s_client -connect "$GATEWAY_HOST:$GATEWAY_PORT" \
        -showcerts -servername "$GATEWAY_HOST" </dev/null 2>/dev/null | \
        awk '/BEGIN CERTIFICATE/,/END CERTIFICATE/ {print}' > chain.pem
else
    # Serveur RDS direct (RDP)
    timeout 10 openssl s_client -connect "$GATEWAY_HOST:$GATEWAY_PORT" \
        -showcerts </dev/null 2>/dev/null | \
        awk '/BEGIN CERTIFICATE/,/END CERTIFICATE/ {print}' > chain.pem
fi

if [ ! -s chain.pem ]; then
    log_error "Impossible d'extraire les certificats"
    exit 1
fi

log_success "Certificats extraits"
echo ""

# Séparer les certificats individuels
log_info "Séparation des certificats..."
csplit -s -f cert- -z chain.pem '/-----BEGIN CERTIFICATE-----/' '{*}' 2>/dev/null

CERT_COUNT=$(ls cert-* 2>/dev/null | wc -l)
log_success "Trouvé $CERT_COUNT certificat(s)"
echo ""

# Analyser chaque certificat
log_header "============================================"
log_header "  ANALYSE DÉTAILLÉE DES CERTIFICATS"
log_header "============================================"
echo ""

cert_index=1
declare -A ca_types
declare -A ca_providers
declare -a ca_serials

for cert in cert-*; do
    echo ""
    log_header "═══ CERTIFICAT #$cert_index ═══"
    echo ""

    # Informations de base
    SUBJECT=$(openssl x509 -in "$cert" -noout -subject 2>/dev/null | sed 's/subject=//')
    ISSUER=$(openssl x509 -in "$cert" -noout -issuer 2>/dev/null | sed 's/issuer=//')
    SERIAL=$(openssl x509 -in "$cert" -noout -serial 2>/dev/null | sed 's/serial=//')

    log_detail "Subject: $SUBJECT"
    log_detail "Issuer:  $ISSUER"
    log_detail "Serial:  $SERIAL"

    # Dates de validité
    NOT_BEFORE=$(openssl x509 -in "$cert" -noout -startdate 2>/dev/null | sed 's/notBefore=//')
    NOT_AFTER=$(openssl x509 -in "$cert" -noout -enddate 2>/dev/null | sed 's/notAfter=//')
    log_detail "Valide du: $NOT_BEFORE"
    log_detail "Au:        $NOT_AFTER"

    # Algorithme de signature
    SIG_ALG=$(openssl x509 -in "$cert" -noout -text 2>/dev/null | grep "Signature Algorithm" | head -1 | awk '{print $3}')
    log_detail "Algorithme: $SIG_ALG"

    # Longueur de clé
    KEY_SIZE=$(openssl x509 -in "$cert" -noout -text 2>/dev/null | grep "Public-Key:" | sed 's/.*(\(.*\) bit).*/\1/')
    log_detail "Taille clé: $KEY_SIZE bits"

    echo ""

    # Identifier le type de certificat
    if [ "$SUBJECT" = "$ISSUER" ]; then
        # CA Racine (auto-signé)
        log_success "Type: ✓ CA RACINE (auto-signé)"
        ca_types[$cert_index]="ROOT_CA"

        # Identifier le provider
        if echo "$SUBJECT" | grep -qi "USERTrust\|AddTrust"; then
            log_info "Provider: SECTIGO (USERTrust)"
            ca_providers[$cert_index]="SECTIGO_ROOT"
        elif echo "$SUBJECT" | grep -qi "ISRG\|Let's Encrypt"; then
            log_info "Provider: LET'S ENCRYPT (ISRG)"
            ca_providers[$cert_index]="LETSENCRYPT_ROOT"
        elif echo "$SUBJECT" | grep -qi "DigiCert"; then
            log_info "Provider: DIGICERT"
            ca_providers[$cert_index]="DIGICERT_ROOT"
        else
            log_warning "Provider: INCONNU"
            ca_providers[$cert_index]="UNKNOWN_ROOT"
        fi

    elif echo "$SUBJECT" | grep -qiE "Sectigo|Comodo|USERTrust"; then
        # CA Intermédiaire Sectigo
        log_success "Type: ✓ CA INTERMÉDIAIRE"
        ca_types[$cert_index]="INTERMEDIATE_CA"

        # Identifier le type Sectigo
        if echo "$SUBJECT" | grep -qi "Domain Validation"; then
            log_info "Provider: SECTIGO DV (Domain Validation)"
            ca_providers[$cert_index]="SECTIGO_DV"
        elif echo "$SUBJECT" | grep -qi "Organization Validation"; then
            log_info "Provider: SECTIGO OV (Organization Validation)"
            ca_providers[$cert_index]="SECTIGO_OV"
        elif echo "$SUBJECT" | grep -qi "Extended Validation"; then
            log_info "Provider: SECTIGO EV (Extended Validation)"
            ca_providers[$cert_index]="SECTIGO_EV"
        else
            log_info "Provider: SECTIGO (type indéterminé)"
            ca_providers[$cert_index]="SECTIGO_INTERMEDIATE"
        fi

    elif echo "$SUBJECT" | grep -qiE "R[0-9]+|E[0-9]+|Let's Encrypt"; then
        # CA Intermédiaire Let's Encrypt
        log_success "Type: ✓ CA INTERMÉDIAIRE"
        ca_types[$cert_index]="INTERMEDIATE_CA"

        # Extraire le nom du CA (R3, R4, R10, R46, E5, etc.)
        LE_CA_NAME=$(echo "$SUBJECT" | grep -oE "R[0-9]+|E[0-9]+|R3|R4" | head -1)
        if [ -n "$LE_CA_NAME" ]; then
            log_info "Provider: LET'S ENCRYPT ($LE_CA_NAME)"
            ca_providers[$cert_index]="LETSENCRYPT_$LE_CA_NAME"
        else
            log_info "Provider: LET'S ENCRYPT"
            ca_providers[$cert_index]="LETSENCRYPT_INTERMEDIATE"
        fi

    else
        # Certificat serveur
        log_success "Type: ✓ CERTIFICAT SERVEUR"
        ca_types[$cert_index]="SERVER_CERT"
        ca_providers[$cert_index]="SERVER"

        # Extraire les SANs (Subject Alternative Names)
        SANS=$(openssl x509 -in "$cert" -noout -text 2>/dev/null | \
            grep -A1 "Subject Alternative Name" | tail -1 | \
            sed 's/DNS://g' | sed 's/,/\n/g' | sed 's/^[[:space:]]*//' | grep -v "^$")

        if [ -n "$SANS" ]; then
            log_detail "SANs:"
            echo "$SANS" | while read san; do
                log_detail "  - $san"
            done
        fi
    fi

    # Stockage du serial pour détection doublons
    ca_serials+=("$SERIAL")

    # Sauvegarder certificat avec nom descriptif
    cp "$cert" "cert-${cert_index}-${ca_types[$cert_index]}.pem"

    cert_index=$((cert_index + 1))
done

echo ""
log_header "============================================"
log_header "  RÉSUMÉ DE LA CHAÎNE"
log_header "============================================"
echo ""

# Compter les types
root_count=0
intermediate_count=0
server_count=0

for type in "${ca_types[@]}"; do
    case "$type" in
        ROOT_CA) root_count=$((root_count + 1)) ;;
        INTERMEDIATE_CA) intermediate_count=$((intermediate_count + 1)) ;;
        SERVER_CERT) server_count=$((server_count + 1)) ;;
    esac
done

log_info "Nombre total de certificats: $CERT_COUNT"
log_detail "CA Racines:        $root_count"
log_detail "CA Intermédiaires: $intermediate_count"
log_detail "Certificats serveur: $server_count"
echo ""

# Détecter les doublons par serial
log_info "Détection de doublons..."
duplicates_found=0

for i in "${!ca_serials[@]}"; do
    serial="${ca_serials[$i]}"
    count=$(printf '%s\n' "${ca_serials[@]}" | grep -c "^$serial$")

    if [ "$count" -gt 1 ]; then
        if [ "$duplicates_found" -eq 0 ]; then
            log_warning "⚠️  DOUBLONS DÉTECTÉS !"
            duplicates_found=1
        fi
        log_detail "Certificat #$((i+1)) (Serial: $serial) apparaît $count fois"
    fi
done

if [ "$duplicates_found" -eq 0 ]; then
    log_success "Aucun doublon détecté"
fi
echo ""

# Résumé par provider
log_info "Répartition par fournisseur CA:"
sectigo_count=$(printf '%s\n' "${ca_providers[@]}" | grep -c "SECTIGO" || true)
letsencrypt_count=$(printf '%s\n' "${ca_providers[@]}" | grep -c "LETSENCRYPT" || true)

if [ "$sectigo_count" -gt 0 ]; then
    log_detail "Sectigo: $sectigo_count certificat(s)"
fi

if [ "$letsencrypt_count" -gt 0 ]; then
    log_detail "Let's Encrypt: $letsencrypt_count certificat(s)"
fi

echo ""

# Recommandations d'installation
log_header "============================================"
log_header "  RECOMMANDATIONS D'INSTALLATION"
log_header "============================================"
echo ""

log_info "Certificats à installer dans Guacamole:"
echo ""

cert_index=1
for cert in cert-*-*.pem; do
    if [ -f "$cert" ]; then
        cert_type="${ca_types[$cert_index]}"
        cert_provider="${ca_providers[$cert_index]}"

        case "$cert_type" in
            ROOT_CA)
                log_success "✓ INSTALLER: $cert"
                log_detail "  → CA Racine ($cert_provider)"
                log_detail "  → Commande: sudo cp $cert /usr/local/share/ca-certificates/"
                ;;
            INTERMEDIATE_CA)
                log_success "✓ INSTALLER: $cert"
                log_detail "  → CA Intermédiaire ($cert_provider)"
                log_detail "  → Commande: sudo cp $cert /usr/local/share/ca-certificates/"
                ;;
            SERVER_CERT)
                log_warning "✗ NE PAS INSTALLER: $cert"
                log_detail "  → Certificat serveur (déjà sur le serveur RDS)"
                ;;
        esac
        echo ""
        cert_index=$((cert_index + 1))
    fi
done

# Commandes d'installation complètes
log_header "============================================"
log_header "  COMMANDES D'INSTALLATION COMPLÈTE"
log_header "============================================"
echo ""

cat > install-extracted-certs.sh << 'INSTALL_SCRIPT'
#!/bin/bash
# Script d'installation des certificats extraits

set -e

echo "[INFO] Installation des certificats CA..."

# Copier sur l'hôte
for cert in cert-*-ROOT_CA.pem cert-*-INTERMEDIATE_CA.pem; do
    if [ -f "$cert" ]; then
        echo "[INFO] Installation: $cert"
        cp "$cert" /usr/local/share/ca-certificates/
    fi
done

# Mise à jour système
update-ca-certificates

# Installation dans Docker
if command -v docker &> /dev/null; then
    echo "[INFO] Installation dans les conteneurs Docker..."

    for cert in cert-*-ROOT_CA.pem cert-*-INTERMEDIATE_CA.pem; do
        if [ -f "$cert" ]; then
            docker cp "$cert" guacd:/usr/local/share/ca-certificates/ 2>/dev/null || true
            docker cp "$cert" guacamole-app:/usr/local/share/ca-certificates/ 2>/dev/null || true
        fi
    done

    docker exec guacd update-ca-certificates 2>/dev/null || true
    docker exec guacamole-app update-ca-certificates 2>/dev/null || true
    docker restart guacd guacamole-app 2>/dev/null || true

    echo "[OK] Certificats installés dans Docker"
else
    echo "[WARNING] Docker non disponible, installation hôte uniquement"
fi

echo "[OK] Installation terminée"
INSTALL_SCRIPT

chmod +x install-extracted-certs.sh

log_success "Script d'installation créé: $WORK_DIR/install-extracted-certs.sh"
echo ""

log_info "Pour installer les certificats extraits:"
log_detail "cd $WORK_DIR"
log_detail "./install-extracted-certs.sh"
echo ""

# Vérification de la chaîne de confiance
log_header "============================================"
log_header "  VÉRIFICATION CHAÎNE DE CONFIANCE"
log_header "============================================"
echo ""

log_info "Test de validation SSL/TLS..."
VERIFY_OUTPUT=$(timeout 10 openssl s_client -connect "$GATEWAY_HOST:$GATEWAY_PORT" \
    -CApath /etc/ssl/certs -servername "$GATEWAY_HOST" </dev/null 2>&1 | \
    grep "Verify return code" || echo "Vérification impossible")

echo "$VERIFY_OUTPUT"

if echo "$VERIFY_OUTPUT" | grep -q "Verify return code: 0 (ok)"; then
    log_success "✓ Validation SSL/TLS réussie - Chaîne de confiance complète"
elif echo "$VERIFY_OUTPUT" | grep -q "unable to get local issuer certificate"; then
    log_warning "⚠️  CA racine ou intermédiaire manquant"
    log_info "→ Installez les certificats extraits ci-dessus"
elif echo "$VERIFY_OUTPUT" | grep -q "certificate verify failed"; then
    log_error "✗ Validation échouée - Problème de certificat"
else
    log_warning "État de validation inconnu"
fi

echo ""
log_header "============================================"
log_header "  SAUVEGARDE DES CERTIFICATS"
log_header "============================================"
echo ""

# Créer répertoire de sortie permanent
OUTPUT_DIR="/tmp/rds-certs-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUTPUT_DIR"

# Copier les certificats CA (pas le serveur)
cert_copied=0
for cert in cert-*-ROOT_CA.pem cert-*-INTERMEDIATE_CA.pem; do
    if [ -f "$cert" ]; then
        cp "$cert" "$OUTPUT_DIR/"
        cert_copied=$((cert_copied + 1))
    fi
done

if [ "$cert_copied" -gt 0 ]; then
    log_success "$cert_copied certificat(s) CA copiés dans: $OUTPUT_DIR"
    echo ""
    log_info "Pour installer dans Guacamole (guacd):"
    echo ""
    echo "  # Copier les certificats"
    echo "  docker cp $OUTPUT_DIR/. guacamole-daemon:/usr/local/share/ca-certificates/"
    echo ""
    echo "  # Mettre à jour le trust store"
    echo "  docker exec guacamole-daemon update-ca-certificates"
    echo ""
    echo "  # Redémarrer guacd"
    echo "  docker restart guacamole-daemon"
    echo ""
else
    log_warning "Aucun certificat CA à installer"
fi

echo ""
log_header "============================================"
log_header "  FIN DU DIAGNOSTIC"
log_header "============================================"
echo ""
