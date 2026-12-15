#!/bin/bash
# Axe A - Verification d'idempotence du deploiement
# ATTENTION: script destructif (utilise --destroy-all)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROD_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROD_DIR}"

ENV_FILE=".env"
RUNS=3
CONFIRM_DESTROY=false

usage() {
  cat <<USAGE
Usage: $0 --confirm-destroy [--env <fichier.env>] [--runs <nombre>]

Options:
  --confirm-destroy      Obligatoire. Confirme les operations destructives.
  --env <fichier.env>    Fichier d'environnement (defaut: .env)
  --runs <nombre>        Nombre de cycles (defaut: 3)
  --help                 Afficher cette aide
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --confirm-destroy)
      CONFIRM_DESTROY=true
      shift
      ;;
    --env)
      shift
      [[ $# -gt 0 ]] || { echo "ERREUR: --env requiert une valeur"; exit 1; }
      ENV_FILE="$1"
      shift
      ;;
    --runs)
      shift
      [[ $# -gt 0 ]] || { echo "ERREUR: --runs requiert une valeur"; exit 1; }
      RUNS="$1"
      shift
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      echo "ERREUR: option inconnue: $1"
      usage
      exit 1
      ;;
  esac
done

if [ "${CONFIRM_DESTROY}" != "true" ]; then
  echo "ERREUR: ce script est destructif. Utiliser --confirm-destroy."
  exit 1
fi

if ! [[ "${RUNS}" =~ ^[0-9]+$ ]] || [ "${RUNS}" -lt 2 ]; then
  echo "ERREUR: --runs doit etre un entier >= 2"
  exit 1
fi

if [ ! -f "${ENV_FILE}" ]; then
  echo "ERREUR: fichier env introuvable: ${ENV_FILE}"
  exit 1
fi

# Charger l'environnement pour reutiliser DATA_DIR et autres variables utiles
set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

WORK_DIR="$(mktemp -d)"
trap 'rm -rf "${WORK_DIR}"' EXIT

echo "== Axe A / Test idempotence =="
echo "ENV_FILE=${ENV_FILE}"
echo "RUNS=${RUNS}"
echo "WORK_DIR=${WORK_DIR}"

snapshot() {
  local run_id="$1"
  docker ps --format '{{.Names}}' | sort > "${WORK_DIR}/containers-${run_id}.txt"
  if [ -f "${DATA_DIR:-/data}/guacamole/guacamole.properties" ]; then
    sha256sum "${DATA_DIR:-/data}/guacamole/guacamole.properties" > "${WORK_DIR}/guac-props-${run_id}.sha"
  fi
}

for run in $(seq 1 "${RUNS}"); do
  echo ""
  echo "--- Run ${run}/${RUNS} ---"

  ./deploy.sh --destroy-all --yes --env "${ENV_FILE}"
  ./deploy.sh --yes --env "${ENV_FILE}" --strict-post-check

  snapshot "${run}"
done

echo ""
echo "== Verification de stabilite entre runs =="

for run in $(seq 2 "${RUNS}"); do
  diff -u "${WORK_DIR}/containers-1.txt" "${WORK_DIR}/containers-${run}.txt" > "${WORK_DIR}/containers-${run}.diff" || {
    echo "ERREUR: divergence containers entre run 1 et run ${run}"
    cat "${WORK_DIR}/containers-${run}.diff"
    exit 1
  }

  if [ -f "${WORK_DIR}/guac-props-1.sha" ] || [ -f "${WORK_DIR}/guac-props-${run}.sha" ]; then
    if [ ! -f "${WORK_DIR}/guac-props-1.sha" ] || [ ! -f "${WORK_DIR}/guac-props-${run}.sha" ]; then
      echo "ERREUR: snapshot guacamole.properties manquant entre run 1 et run ${run}"
      echo "run1=$( [ -f "${WORK_DIR}/guac-props-1.sha" ] && echo present || echo missing )"
      echo "run${run}=$( [ -f "${WORK_DIR}/guac-props-${run}.sha" ] && echo present || echo missing )"
      exit 1
    fi

    diff -u "${WORK_DIR}/guac-props-1.sha" "${WORK_DIR}/guac-props-${run}.sha" > "${WORK_DIR}/guac-props-${run}.diff" || {
      echo "ERREUR: divergence guacamole.properties entre run 1 et run ${run}"
      cat "${WORK_DIR}/guac-props-${run}.diff"
      exit 1
    }
  fi
done

echo "SUCCESS: ${RUNS} runs coherents (containers + guacamole.properties)."
