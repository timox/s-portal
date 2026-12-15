#!/bin/bash
# Script de purge totale Docker
# ⚠️  ATTENTION: Supprime TOUT - conteneurs, images, volumes, réseaux

set -e

echo "🚨 PURGE TOTALE DOCKER - DERNIÈRE CHANCE D'ANNULER"
echo "Ce script va supprimer :"
echo "- 🔴 TOUS les conteneurs"
echo "- 🔴 TOUTES les images"  
echo "- 🔴 TOUS les volumes"
echo "- 🔴 TOUS les réseaux custom"
echo "- 🔴 TOUT le cache build"
echo ""
read -p "Êtes-vous SÛR ? Tapez 'PURGE' pour confirmer: " confirm

if [ "$confirm" != "PURGE" ]; then
    echo "❌ Annulé"
    exit 1
fi

echo "💥 DÉBUT PURGE TOTALE..."

# 1. Arrêter tous les conteneurs
echo "⏹️  Arrêt de tous les conteneurs..."
docker stop $(docker ps -aq) 2>/dev/null || echo "Aucun conteneur en cours"

# 2. Supprimer tous les conteneurs
echo "🗑️  Suppression de tous les conteneurs..."
docker rm $(docker ps -aq) 2>/dev/null || echo "Aucun conteneur à supprimer"

# 3. Supprimer toutes les images
echo "📦 Suppression de toutes les images..."
docker rmi $(docker images -aq) -f 2>/dev/null || echo "Aucune image à supprimer"

# 4. Supprimer tous les volumes
echo "💾 Suppression de tous les volumes..."
docker volume rm $(docker volume ls -q) 2>/dev/null || echo "Aucun volume à supprimer"

# 5. Supprimer tous les réseaux (sauf les défauts)
echo "🌐 Suppression des réseaux custom..."
docker network rm $(docker network ls -q) 2>/dev/null || echo "Aucun réseau custom à supprimer"

# 6. Nettoyage système complet
echo "🧹 Nettoyage système complet..."
docker system prune -af --volumes

# 7. Nettoyage cache builder
echo "🏗️  Nettoyage cache builder..."
docker builder prune -af

# 8. Vérification état final
echo ""
echo "📊 État final Docker:"
echo "Conteneurs: $(docker ps -aq | wc -l)"
echo "Images: $(docker images -aq | wc -l)"
echo "Volumes: $(docker volume ls -q | wc -l)"
echo "Réseaux: $(docker network ls --format='{{.Name}}' | grep -v -E '^(bridge|host|none)$' | wc -l)"

# 9. Espace disque récupéré
echo ""
echo "💽 Espace disque Docker:"
docker system df

echo ""
echo "✅ PURGE TOTALE TERMINÉE"
echo "🔄 Redémarrage service Docker recommandé:"
echo "   sudo systemctl restart docker"