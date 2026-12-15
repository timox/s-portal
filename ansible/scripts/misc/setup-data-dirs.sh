#!/bin/bash
# Script de configuration des répertoires de données
# Supporte exécution en root ou avec sudo

set -e

# Vérifier si on a les privilèges nécessaires
if [ "$EUID" -ne 0 ]; then
    if command -v sudo &> /dev/null; then
        echo "Ce script nécessite des privilèges root. Relance avec sudo..."
        exec sudo "$0" "$@"
    else
        echo "ERREUR: Ce script nécessite des privilèges root"
        exit 1
    fi
fi

echo "═══════════════════════════════════════════════════════════"
echo "  Configuration des répertoires de données - Portail Sécurisé"
echo "═══════════════════════════════════════════════════════════"
echo ""

# Fonction pour créer un répertoire avec les bonnes permissions
create_dir() {
    local dir=$1
    local perm=${2:-755}
    local owner=${3:-root:root}

    if [ ! -d "$dir" ]; then
        echo "  Création: $dir (permissions: $perm, owner: $owner)"
        mkdir -p "$dir"
    else
        echo "  Existe déjà: $dir"
    fi

    chmod "$perm" "$dir"
    chown "$owner" "$dir"
}

# Créer le répertoire racine /data
echo "1. Création du répertoire racine /data"
create_dir "/data" 755 root:root
echo ""

# Répertoires pour les certificats SSL
echo "2. Configuration des certificats SSL"
create_dir "/data/certs" 755 root:root
echo ""

# Répertoires pour Pomerium
echo "3. Configuration Pomerium"
create_dir "/data/pomerium" 755 root:root
echo ""

# Répertoires pour les logs
echo "4. Configuration des logs"
create_dir "/data/logs" 755 root:root
create_dir "/data/logs/nginx" 755 root:root
create_dir "/data/logs/guacamole" 755 root:root
echo ""

# Répertoire pour le portal-api (le plus important pour notre fix)
echo "5. Configuration Portal API"
create_dir "/data/portal" 777 root:root
echo "  ⚠️  Permissions 777 appliquées pour compatibilité container"
echo ""

# Répertoires pour Guacamole
echo "6. Configuration Guacamole"
create_dir "/data/guacamole" 755 root:root
create_dir "/data/guacamole/postgres" 755 999:999  # UID postgres dans container
create_dir "/data/guacamole/init" 755 root:root
create_dir "/data/guacamole/drive" 755 root:root
create_dir "/data/guacamole/record" 755 root:root
create_dir "/data/guacamole/extensions" 755 root:root
create_dir "/data/guacamole/lib" 755 root:root
echo ""

echo "═══════════════════════════════════════════════════════════"
echo "  Configuration terminée avec succès!"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "Structure créée:"
tree -L 3 /data 2>/dev/null || find /data -type d -maxdepth 3 -exec echo "  {}" \;
echo ""
echo "Prochaines étapes:"
echo "  1. Vérifier que les certificats SSL sont présents dans /data/certs/"
echo "  2. Démarrer les services: docker compose up -d"
echo "  3. Vérifier les logs: docker compose logs -f portal-api"
echo ""
