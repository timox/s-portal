#!/bin/bash
# Script pour insérer les help pages après un déploiement.
# À exécuter sur la VM portal-core.example.lan après deploy-core.yml

set -e

PORTAL_API_URL="${PORTAL_API_URL:-http://localhost:5000}"
ADMIN_USER="${ADMIN_USER:-admin@example.com}"
SEED_FILE="$(dirname "$0")/../api-preparation/help-pages-seed.json"

echo "🌱 Inserting help pages from $SEED_FILE"
echo "   API URL: $PORTAL_API_URL"
echo "   Admin user: $ADMIN_USER"
echo ""

# Vérifier que le fichier seed existe
if [ ! -f "$SEED_FILE" ]; then
    echo "❌ Seed file not found: $SEED_FILE"
    exit 1
fi

# Utiliser curl pour insérer chaque help page
python3 << 'PYTHON_SCRIPT'
import json
import subprocess
import sys
from pathlib import Path

API_URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5000"
ADMIN_USER = sys.argv[2] if len(sys.argv) > 2 else "admin@example.com"
SEED_FILE = sys.argv[3] if len(sys.argv) > 3 else "/data/sportal/environments/prod/portal/api-preparation/help-pages-seed.json"

with open(SEED_FILE, 'r') as f:
    seed_data = json.load(f)

total = 0
success = 0

for view_id, pages in seed_data.items():
    print(f"📋 View: {view_id}")

    for page in pages:
        title = page.get("title", "")
        slug = page.get("slug", "")
        content = page.get("content", "")

        total += 1

        # Préparer le payload
        payload = {
            "title": title,
            "slug": slug,
            "content": content
        }

        # Insérer via curl
        url = f"{API_URL}/api/applications/portail/content/{view_id}/help-pages"

        print(f"  📝 [{view_id}:{slug}] {title[:50]}...", end=" ", flush=True)

        try:
            result = subprocess.run([
                "curl", "-s", "-X", "POST",
                "-H", "Content-Type: application/json",
                "-H", f"X-Forwarded-User: {ADMIN_USER}",
                "-H", "X-Forwarded-Groups: example-admin-portail",
                "-d", json.dumps(payload),
                url
            ], capture_output=True, text=True, timeout=5)

            if result.returncode == 0:
                response = json.loads(result.stdout) if result.stdout else {}
                if response.get("slug") or "id" in response:
                    print("✓")
                    success += 1
                else:
                    print(f"✗ ({response})")
            else:
                print(f"✗ (curl error: {result.stderr[:80]})")
        except Exception as e:
            print(f"✗ (Error: {str(e)[:50]})")

    print()

print(f"✅ Summary: {success}/{total} help pages created")

if success < total:
    print(f"⚠️  {total - success} failures")
    sys.exit(1)
PYTHON_SCRIPT
