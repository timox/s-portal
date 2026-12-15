#!/bin/bash
# Script de production pour insérer les help pages après déploiement.
# À exécuter depuis le contrôleur Ansible ou directement sur portal-core.example.lan.

set -e

PORTAL_HOST="${PORTAL_HOST:-10.0.1.85}"
PORTAL_API_URL="${PORTAL_API_URL:-http://localhost:5000}"
ADMIN_USER="${ADMIN_USER:-admin@example.com}"
REPO_DIR="${REPO_DIR:-/data/pomeguac}"

echo "🌱 Seeding help pages on $PORTAL_HOST"
echo "   API URL: $PORTAL_API_URL"
echo "   Admin user: $ADMIN_USER"
echo ""

# Si on est en local sur la VM, utiliser directement le script Python
if [ "$(hostname -I | grep -q 10.0.1.85 && echo true || echo false)" = "true" ]; then
    echo "📍 Running on portal-core.example.lan, using local API..."

    # Vérifier que le repo est dispo
    if [ ! -d "$REPO_DIR" ]; then
        echo "❌ Repository not found: $REPO_DIR"
        exit 1
    fi

    cd "$REPO_DIR"
    python3 environments/prod/portal/scripts/seed-help-pages.py \
        --api-url "$PORTAL_API_URL" \
        --user "$ADMIN_USER"
else
    echo "📍 Running from controleur, executing remote on $PORTAL_HOST..."

    # SSH vers la VM et exécuter le script
    ssh -o StrictHostKeyChecking=no root@"$PORTAL_HOST" bash << 'REMOTE_SCRIPT'
cd /data/pomeguac
python3 environments/prod/portal/scripts/seed-help-pages.py \
    --api-url http://localhost:5000 \
    --user admin@example.com
REMOTE_SCRIPT
fi

echo ""
echo "✅ Help pages seeded successfully"
