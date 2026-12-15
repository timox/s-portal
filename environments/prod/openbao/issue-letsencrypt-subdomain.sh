#!/usr/bin/env bash
# =============================================================================
# issue-letsencrypt-subdomain.sh — émission/renouvellement d'un certificat
# Let's Encrypt PAR SOUS-DOMAINE (DNS-01 par l'API PowerDNS du fournisseur,
# non-interactif), écriture dans OpenBao KV (secret/certs/subdomains/<fqdn>).
# =============================================================================
# Contrairement à renew-letsencrypt.sh (wildcard, DNS-01 manuel), ce script est
# 100% automatisé : `lego` écrit lui-même le TXT _acme-challenge par l'API
# PowerDNS du fournisseur (provider `pdns`) puis le retire. Aucun port entrant,
# aucun enregistrement A requis sur le nom. La clé d'API est lue dans OpenBao
# (secret/apps/altinea-dns) par l'AppRole `dns-reader`, jamais écrite sur disque
# ni passée en argument.
#
# PIÈGE : le firewall détourne le DNS UDP/TCP 53 vers l'extérieur. Un contrôle
# de propagation fait depuis ce réseau ne voit jamais le TXT et fait échouer
# lego. On le désactive (--dns.propagation.wait) : la validation est faite par
# Let's Encrypt, depuis Internet. Vérifier un résultat = DNS sur HTTPS, jamais
# dig/nslookup (cf. dns_check.py).
#
# Appelé par la capability `acme` de l'agent unifié
# (environments/prod/agent/agent.py, ACME_SCRIPT) depuis la page admin
# Certificats — jamais lancé à la main en usage normal, mais reste exécutable
# directement pour debug :
#   ssh root@10.0.1.84
#   EMAIL=admin@example.com /data/pomeguac/environments/prod/openbao/issue-letsencrypt-subdomain.sh <fqdn>
#
# Pré-requis :
#   - Docker (déjà présent). lego tourne en conteneur éphémère `goacme/lego`,
#     jamais un service persistant.
#   - AppRole 'letsencrypt-subdomains' créée par bootstrap-openbao.sh
#     (section 5bis), ses role_id/secret_id collés dans
#     /data/openbao/.approle-letsencrypt-subdomains (0600). PAS /root : ce
#     script tourne DANS le conteneur agent (capability acme), qui ne monte
#     que /data (cf. pomeguac_agent/templates/docker-compose.yml.j2).
#   - AppRole 'dns-reader' (fichier DNS_APPROLE_FILE, posé par Ansible :
#     deploy-openbao.yml --tags openbao_dns), lecture seule de la clé d'API DNS.
#
# Garde-fous avant tout appel réseau à Let's Encrypt :
#   - fqdn doit être un sous-domaine STRICT de ACME_ALLOWED_DOMAINS (défaut :
#     example.com — cf.
#     pomeguac_acme_allowed_domains dans l'inventaire).
# =============================================================================
set -euo pipefail

FQDN="${1:?usage: $0 <fqdn>}"

: "${EMAIL:?definir EMAIL (compte ACME LetsEncrypt, ex: EMAIL=admin@example.com)}"
: "${LEGO_PATH:=/data/openbao/lego-subdomains}"
: "${LEGO_IMAGE:=goacme/lego:v5.4.1}"
: "${DNS_APPROLE_FILE:?DNS_APPROLE_FILE manquant (AppRole dns-reader)}"
: "${DNS_SECRET_PATH:=secret/apps/altinea-dns}"
: "${ACME_PROPAGATION_WAIT:=60s}"
: "${ACME_SERVER:=}"   # URL du répertoire ACME ; vide = Let's Encrypt production
: "${OPENBAO_CONTAINER:=openbao}"
: "${OPENBAO_ADDR:=https://127.0.0.1:8200}"
: "${APPROLE_FILE:=/data/openbao/.approle-letsencrypt-subdomains}"
: "${ACME_ALLOWED_DOMAINS:=example.com}"

# fqdn simple, pas de wildcard/espaces/shell-injection via le nom de domaine
[[ "$FQDN" =~ ^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(\.[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$ ]] || {
  echo "ERREUR : fqdn invalide: $FQDN" >&2
  exit 1
}

# Domaine de base autorise : sous-domaine STRICT (un label au moins avant le
# domaine de base), jamais le domaine de base lui-meme — l'emission par
# sous-domaine n'est pas faite pour ca (wildcard = renew-letsencrypt.sh).
IFS=',' read -ra _allowed <<< "$ACME_ALLOWED_DOMAINS"
_domain_ok=0
for _base in "${_allowed[@]}"; do
  case "$FQDN" in
    *".$_base") _domain_ok=1; break ;;
  esac
done
[ "$_domain_ok" = 1 ] || {
  echo "ERREUR : domaine de base non autorise pour $FQDN (autorises : $ACME_ALLOWED_DOMAINS)." >&2
  exit 1
}

KV_PATH="secret/data/certs/subdomains/$FQDN"

[ -f "$APPROLE_FILE" ] || {
  echo "ERREUR : $APPROLE_FILE introuvable — voir bootstrap-openbao.sh section 5bis." >&2
  exit 1
}
# shellcheck source=/dev/null
. "$APPROLE_FILE"
: "${LE_ROLE_ID:?LE_ROLE_ID manquant dans $APPROLE_FILE}"
: "${LE_SECRET_ID:?LE_SECRET_ID manquant dans $APPROLE_FILE}"

dexec() { docker exec -e BAO_ADDR="$OPENBAO_ADDR" -e BAO_SKIP_VERIFY=true "$@"; }

dns_login() {
  # secret_id par l'entrée standard : absent des arguments visibles par ps.
  # shellcheck source=/dev/null
  ( . "$DNS_APPROLE_FILE"
    : "${DNS_ROLE_ID:?DNS_ROLE_ID manquant dans $DNS_APPROLE_FILE}"
    : "${DNS_SECRET_ID:?DNS_SECRET_ID manquant dans $DNS_APPROLE_FILE}"
    printf %s "$DNS_SECRET_ID" | docker exec -i -e BAO_ADDR="$OPENBAO_ADDR" -e BAO_SKIP_VERIFY=true "$OPENBAO_CONTAINER" \
      bao write -field=token auth/approle/login role_id="$DNS_ROLE_ID" secret_id=- )
}

dns_field() { # $1 = champ du secret ; le jeton passe par l'environnement
  docker exec -e BAO_ADDR="$OPENBAO_ADDR" -e BAO_SKIP_VERIFY=true -e BAO_TOKEN "$OPENBAO_CONTAINER" \
    bao kv get -field="$1" "$DNS_SECRET_PATH"
}

BAO_TOKEN="$(dns_login)"; export BAO_TOKEN
PDNS_API_URL="$(dns_field api_url)"
PDNS_API_KEY="$(dns_field api_key)"
PDNS_SERVER_NAME="$(dns_field server_name)"
unset BAO_TOKEN
export PDNS_API_URL PDNS_API_KEY PDNS_SERVER_NAME

# lego en conteneur éphémère, DNS-01 par l'API PowerDNS : pas de -it, aucune
# confirmation clavier. Les trois PDNS_* passent par l'environnement (-e sans
# valeur), jamais en argument.
lego_run() {
  docker run --rm \
    -e PDNS_API_URL -e PDNS_API_KEY -e PDNS_SERVER_NAME \
    -v "$LEGO_PATH:$LEGO_PATH" \
    "$LEGO_IMAGE" \
    run \
    --accept-tos --email "$EMAIL" --path "$LEGO_PATH" \
    ${ACME_SERVER:+--server "$ACME_SERVER"} \
    --dns pdns --dns.propagation.wait "$ACME_PROPAGATION_WAIT" \
    -d "$FQDN" \
    "$@"
}

mkdir -p "$LEGO_PATH"

# v5.4.1 : plus de sous-commande "renew" distincte, "run" emission ET
# renouvellement (cf. lego run --help : "Get or renew a certificate").
# --renew-force pour garantir une action sur demande explicite de l'admin,
# meme si lego jugerait le renouvellement pas encore du.
if [ -f "$LEGO_PATH/certificates/$FQDN.crt" ]; then
  echo "==> Cert existant pour $FQDN sous $LEGO_PATH — renouvellement…"
  lego_run --renew-force
else
  echo "==> Aucun cert pour $FQDN sous $LEGO_PATH — première émission…"
  lego_run
fi

CERT_FILE="$LEGO_PATH/certificates/$FQDN.crt"
KEY_FILE="$LEGO_PATH/certificates/$FQDN.key"
[ -s "$CERT_FILE" ] && [ -s "$KEY_FILE" ] || {
  echo "ERREUR : lego n'a pas produit $CERT_FILE / $KEY_FILE — abandon avant écriture OpenBao." >&2
  exit 1
}

ISSUED_AT="$(date -Is)"
EXPIRES_AT="$(openssl x509 -enddate -noout -in "$CERT_FILE" | cut -d= -f2)"

token=$(dexec "$OPENBAO_CONTAINER" bao write -field=token auth/approle/login \
          role_id="$LE_ROLE_ID" secret_id="$LE_SECRET_ID")

docker cp "$CERT_FILE" "$OPENBAO_CONTAINER:/tmp/subdomain.crt"
docker cp "$KEY_FILE" "$OPENBAO_CONTAINER:/tmp/subdomain.key"
dexec -e BAO_TOKEN="$token" "$OPENBAO_CONTAINER" \
  bao kv put "$KV_PATH" cert=@/tmp/subdomain.crt key=@/tmp/subdomain.key \
    fqdn="$FQDN" issued_at="$ISSUED_AT" expires_at="$EXPIRES_AT"
dexec "$OPENBAO_CONTAINER" rm -f /tmp/subdomain.crt /tmp/subdomain.key

echo "$ISSUED_AT cert $FQDN écrit dans $KV_PATH (expire $EXPIRES_AT)."
