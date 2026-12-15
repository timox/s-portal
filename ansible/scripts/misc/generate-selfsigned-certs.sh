#!/bin/bash
# Generation de certificats wildcard autosignes pour environnement local runner
set -euo pipefail

DOMAIN="runner.local"
DATA_DIR="/data"
DAYS="825"

usage() {
  cat <<USAGE
Usage: $0 [--domain <domaine>] [--data-dir </data>] [--days <n>]

Options:
  --domain <domaine>   Domaine principal (defaut: ${DOMAIN})
  --data-dir <path>    Repertoire data (defaut: ${DATA_DIR})
  --days <n>           Duree validite certificat (defaut: ${DAYS})
  --help               Afficher cette aide
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain) DOMAIN="$2"; shift 2 ;;
    --data-dir) DATA_DIR="$2"; shift 2 ;;
    --days) DAYS="$2"; shift 2 ;;
    --help|-h) usage; exit 0 ;;
    *) echo "Option inconnue: $1"; usage; exit 1 ;;
  esac
done

if ! command -v openssl >/dev/null 2>&1; then
  echo "ERREUR: openssl est requis"
  exit 1
fi

CERTS_DIR="${DATA_DIR}/certs"
CRT_FILE="${CERTS_DIR}/wildcard.${DOMAIN}.crt"
KEY_FILE="${CERTS_DIR}/wildcard.${DOMAIN}.key"
CA_BUNDLE_FILE="${CERTS_DIR}/ca-bundle.crt"

sudo mkdir -p "${CERTS_DIR}"

TMP_CONF="$(mktemp)"
trap 'rm -f "${TMP_CONF}"' EXIT

cat > "${TMP_CONF}" <<EOF_CONF
[req]
default_bits = 4096
prompt = no
default_md = sha256
x509_extensions = v3_req
distinguished_name = dn

[dn]
C = FR
ST = Local
L = Local
O = Pomeguac Runner
OU = Lab
CN = *.${DOMAIN}

[v3_req]
subjectAltName = @alt_names
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth

[alt_names]
DNS.1 = ${DOMAIN}
DNS.2 = *.${DOMAIN}
EOF_CONF

echo "Generation certificat autosigne pour ${DOMAIN}..."
sudo openssl req -x509 -nodes -days "${DAYS}" -newkey rsa:4096 \
  -keyout "${KEY_FILE}" \
  -out "${CRT_FILE}" \
  -config "${TMP_CONF}"

sudo chmod 600 "${KEY_FILE}"
sudo chmod 644 "${CRT_FILE}"

# CA bundle local pour services qui attendent un bundle explicite
if [ -f /etc/ssl/certs/ca-certificates.crt ]; then
  sudo cp /etc/ssl/certs/ca-certificates.crt "${CA_BUNDLE_FILE}"
  echo | sudo tee -a "${CA_BUNDLE_FILE}" >/dev/null
  sudo cat "${CRT_FILE}" | sudo tee -a "${CA_BUNDLE_FILE}" >/dev/null
else
  sudo cp "${CRT_FILE}" "${CA_BUNDLE_FILE}"
fi
sudo chmod 644 "${CA_BUNDLE_FILE}"

echo ""
echo "Fichiers generes:"
echo "  - ${CRT_FILE}"
echo "  - ${KEY_FILE}"
echo "  - ${CA_BUNDLE_FILE}"
echo ""
echo "Ajoutez dans /etc/hosts (machine host + VM runner si besoin):"
echo "  127.0.0.1 portail.${DOMAIN} guacamole.${DOMAIN} keycloak.${DOMAIN}"
