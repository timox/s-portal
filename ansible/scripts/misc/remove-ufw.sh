#!/bin/bash
# Script pour supprimer complètement UFW et ses règles

echo "=== SUPPRESSION COMPLETE UFW ==="

# 1. Désactiver UFW
echo "Désactivation UFW..."
sudo ufw disable

# 2. Réinitialiser toutes les règles
echo "Suppression de toutes les règles..."
sudo ufw --force reset

# 3. Supprimer le package UFW
echo "Désinstallation UFW..."
sudo apt-get remove --purge -y ufw

# 4. Nettoyer les fichiers de configuration résiduels
echo "Nettoyage fichiers configuration..."
sudo rm -rf /etc/ufw
sudo rm -rf /etc/default/ufw
sudo rm -rf /lib/ufw
sudo rm -rf /var/lib/ufw

# 5. Retirer les modules kernel si chargés
echo "Nettoyage modules iptables UFW..."
sudo modprobe -r ufw_ipt_REJECT 2>/dev/null || true
sudo modprobe -r ufw_ipt_MASQUERADE 2>/dev/null || true

# 6. Vérifier iptables (optionnel)
echo ""
echo "État iptables après suppression UFW :"
sudo iptables -L -n | head -20

echo ""
echo "UFW complètement supprimé !"
echo ""
echo "Note: Les règles iptables de base restent actives."
echo "Docker gère ses propres règles iptables."