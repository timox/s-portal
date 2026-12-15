#!/bin/bash
# Script de préparation système pour Portail Sécurisé
# À exécuter sur une VM Debian/Ubuntu fraîche

set -e

echo "=== PRÉPARATION SYSTÈME PORTAIL SÉCURISÉ ==="
echo ""

# Vérifier si on est root
if [ "$EUID" -ne 0 ]; then 
    echo "ERREUR: Ce script doit être exécuté en tant que root"
    echo "Utilisez: sudo $0"
    exit 1
fi

# Variables
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CURRENT_USER="${SUDO_USER:-$USER}"

echo "Configuration système pour le portail sécurisé..."
echo "Répertoire courant: $SCRIPT_DIR"
echo "Utilisateur cible: $CURRENT_USER"
echo ""

echo "1. Mise à jour système..."
apt-get update
apt-get upgrade -y

echo "2. Installation paquets essentiels..."
apt-get install -y \
    curl \
    wget \
    git \
    vim \
    htop \
    net-tools \
    ca-certificates \
    gnupg \
    lsb-release \
    openssl

echo "3. Installation Docker..."
if ! command -v docker &> /dev/null; then
    curl -fsSL https://get.docker.com | sh
    systemctl enable docker
    systemctl start docker
    echo "   Docker installé"
else
    echo "   Docker déjà présent"
fi

echo "4. Installation Docker Compose..."
if ! command -v docker-compose &> /dev/null; then
    # Version récente de Docker Compose
    DOCKER_COMPOSE_VERSION="v2.24.1"
    curl -L "https://github.com/docker/compose/releases/download/${DOCKER_COMPOSE_VERSION}/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
    chmod +x /usr/local/bin/docker-compose
    echo "   Docker Compose installé"
else
    echo "   Docker Compose déjà présent"
fi

echo "5. Configuration utilisateur Docker..."
if [ -n "$CURRENT_USER" ] && [ "$CURRENT_USER" != "root" ]; then
    usermod -aG docker "$CURRENT_USER"
    echo "   Utilisateur $CURRENT_USER ajouté au groupe docker"
fi

echo "6. Sécurité réseau..."
echo "   Configuration firewall déléguée au niveau infrastructure"
echo "   Ports Docker : 443 (seul port exposé publiquement)"

echo "7. Création structure /data..."
mkdir -p /data/{certs,logs,backups}
if [ -n "$CURRENT_USER" ] && [ "$CURRENT_USER" != "root" ]; then
    chown -R "$CURRENT_USER:$CURRENT_USER" /data
fi
echo "   Structure /data créée"

echo "8. Configuration des limites système..."
cat > /etc/security/limits.d/99-portal.conf << 'EOF'
# Limites pour portail sécurisé
* soft nofile 65536
* hard nofile 65536
* soft nproc 32768  
* hard nproc 32768
EOF

echo "9. Optimisations système..."
cat > /etc/sysctl.d/99-portal.conf << 'EOF'
# Optimisations portail
vm.swappiness = 10
vm.dirty_ratio = 20
vm.dirty_background_ratio = 5
net.core.rmem_max = 16777216
net.core.wmem_max = 16777216
EOF
sysctl -p /etc/sysctl.d/99-portal.conf

echo ""
echo "==============================================="
echo "PRÉPARATION SYSTÈME TERMINÉE"
echo "==============================================="
echo ""
echo "Prochaines étapes :"
echo ""
echo "1. REDÉMARRER LA SESSION pour appliquer les groupes :"
echo "   logout + login ou su - $CURRENT_USER"
echo ""
echo "2. Configurer l'environnement de test :"
echo "   cd $(pwd)/environments/test"
echo "   cp .env.example .env"
echo "   vim .env  # Adapter selon votre environnement"
echo ""
echo "3. Démarrer l'environnement de test :"
echo "   cd $(pwd)/environments/test"
echo "   ./deploy-test.sh"
echo ""
echo "IMPORTANT :"
echo "- Configurer DNS : portail.votre-domaine.com -> $(hostname -I | awk '{print $1}')"
echo "- Placer certificats SSL dans /data/certs/"
echo "- Configurer client Keycloak selon documentation"
echo ""