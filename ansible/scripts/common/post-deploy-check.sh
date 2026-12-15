#!/bin/bash
# Verification rapide post-deploiement (core + modules optionnels actifs)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROD_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROD_DIR}"

ENV_FILE=".env"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env)
      shift
      if [[ $# -eq 0 ]]; then
        echo "ERREUR: --env requiert un chemin de fichier"
        exit 1
      fi
      ENV_FILE="$1"
      shift
      ;;
    --help|-h)
      echo "Usage: $0 [--env <fichier.env>]"
      exit 0
      ;;
    *)
      echo "ERREUR: option inconnue: $1"
      echo "Usage: $0 [--env <fichier.env>]"
      exit 1
      ;;
  esac
done

if [ ! -f "${ENV_FILE}" ]; then
  echo "ERREUR: fichier env introuvable: ${ENV_FILE}"
  exit 1
fi

# Charger variables .env
set -a
# shellcheck disable=SC1091
source "${ENV_FILE}"
set +a

ok=0
ko=0

check_container() {
  local name="$1"
  if docker ps --format '{{.Names}}' | grep -Fxq "$name"; then
    echo "[OK] container: $name"
    ok=$((ok + 1))
  else
    echo "[KO] container absent: $name"
    ko=$((ko + 1))
  fi
}

check_http() {
  local label="$1"
  local url="$2"
  local code
  code="$(curl -k -s -o /dev/null -w '%{http_code}' "$url" || true)"
  if [ "$code" = "200" ] || [ "$code" = "302" ] || [ "$code" = "401" ]; then
    echo "[OK] endpoint: $label ($url) -> HTTP $code"
    ok=$((ok + 1))
  else
    echo "[KO] endpoint: $label ($url) -> HTTP $code"
    ko=$((ko + 1))
  fi
}

echo "== Verification containers core =="
for c in haproxy oauth2-proxy oauth2-redis portal-api credentials-api; do
  check_container "$c"
done

if [ "${DEPLOY_GUACAMOLE:-false}" = "true" ]; then
  echo "== Verification Guacamole =="
  for c in guacamole-web guacamole-daemon guacamole-postgres; do
    check_container "$c"
  done
fi

if [ "${DEPLOY_LINSHARE:-false}" = "true" ]; then
  echo "== Verification LinShare =="
  for c in linshare-backend linshare-postgres; do
    check_container "$c"
  done
fi

echo "== Verification endpoints =="
if [ -n "${PORTAL_HOSTNAME:-}" ]; then
  check_http "portail" "https://${PORTAL_HOSTNAME}/"
fi
if [ "${DEPLOY_GUACAMOLE:-false}" = "true" ] && [ -n "${GUACAMOLE_HOSTNAME:-}" ]; then
  check_http "guacamole" "https://${GUACAMOLE_HOSTNAME}/guacamole/"
fi
if [ "${DEPLOY_LINSHARE:-false}" = "true" ] && [ -n "${LINSHARE_HOSTNAME:-}" ]; then
  check_http "linshare" "https://${LINSHARE_HOSTNAME}/"
fi

echo ""
echo "Resume: OK=${ok} / KO=${ko}"

if [ "$ko" -gt 0 ]; then
  exit 1
fi
