#!/usr/bin/env bash
# =============================================================================
# renew-letsencrypt.sh — émission/renouvellement du cert wildcard via lego,
# écriture dans OpenBao KV (secret/certs/wildcard).
# =============================================================================
# Opération INTERACTIVE, à lancer À LA MAIN sur portal-sat0.example.lan (10.0.1.84) par
# un opérateur, JAMAIS en cron : le défi DNS-01 est manuel (pas d'accès API
# côté PowerDNS confirmé) — lego affiche la TXT record à poser, attend une
# confirmation clavier. Pas un rôle Ansible (cf. feedback_ansible_no_oneshot).
#
# OpenBao lui-même n'est PAS client ACME (son moteur PKI ne fait QUE serveur
# ACME) : c'est `lego` qui parle à Let's Encrypt. Ce script ne fait que
# déposer le résultat dans le coffre — la distribution vers les hôtes se fait
# ensuite par pomeguac_certs (Ansible), pas par ce script.
#
# Pré-requis :
#   - Docker (déjà présent — principe provision.yml = OS + Docker uniquement,
#     aucun binaire tiers installé sur l'hôte). lego tourne en conteneur
#     éphémère `goacme/lego` (image officielle go-acme, ENTRYPOINT lego),
#     jamais un service persistant.
#   - AppRole 'letsencrypt' créée par bootstrap-openbao.sh (section 5), ses
#     role_id/secret_id collés dans /root/.openbao-letsencrypt-approle (0600) :
#       LE_ROLE_ID=...
#       LE_SECRET_ID=...
#
# Usage :
#   ssh root@10.0.1.84
#   EMAIL=admin@example.com /data/pomeguac/environments/prod/openbao/renew-letsencrypt.sh
#
# Après succès : redéployer pomeguac_certs (tag `certs`) sur chaque hôte en
# pomeguac_tls_cert_source: openbao pour qu'il relise le KV — écrire dans
# OpenBao ne pousse rien automatiquement (modèle pull, comme dot_env.j2).
# =============================================================================
set -euo pipefail

: "${DOMAIN:=example.com}"
: "${EMAIL:?definir EMAIL (compte ACME Lets Encrypt, ex: EMAIL=admin@example.com ./renew-letsencrypt.sh)}"
: "${LEGO_PATH:=/data/openbao/lego}"
: "${LEGO_IMAGE:=goacme/lego:v5.4.1}"
: "${OPENBAO_CONTAINER:=openbao}"
: "${OPENBAO_ADDR:=https://127.0.0.1:8200}"
: "${APPROLE_FILE:=/root/.openbao-letsencrypt-approle}"

KV_PATH="secret/data/certs/wildcard"

[ -f "$APPROLE_FILE" ] || {
  echo "ERREUR : $APPROLE_FILE introuvable — voir bootstrap-openbao.sh section 5." >&2
  exit 1
}
# shellcheck source=/dev/null
. "$APPROLE_FILE"
: "${LE_ROLE_ID:?LE_ROLE_ID manquant dans $APPROLE_FILE}"
: "${LE_SECRET_ID:?LE_SECRET_ID manquant dans $APPROLE_FILE}"

dexec() { docker exec -e BAO_ADDR="$OPENBAO_ADDR" -e BAO_SKIP_VERIFY=true "$@"; }

# lego en conteneur éphémère (pas de binaire installé sur l'hôte) — bind-mount
# 1:1 pour que $LEGO_PATH désigne le même chemin dedans et dehors. -it requis :
# le défi DNS-01 manuel attend une confirmation clavier de l'opérateur.
lego_run() {
  docker run --rm -it \
    -v "$LEGO_PATH:$LEGO_PATH" \
    "$LEGO_IMAGE" \
    run \
    --accept-tos --email "$EMAIL" --path "$LEGO_PATH" \
    --dns manual \
    -d "$DOMAIN" -d "*.$DOMAIN" \
    "$@"
}

mkdir -p "$LEGO_PATH"

# 1. lego — émission ou renouvellement, DNS-01 manuel (wildcard + apex dans la
#    même commande). L'opérateur pose la TXT record `_acme-challenge.<domaine>`
#    indiquée à l'écran dans PowerDNS, puis confirme.
# v5.4.1 : plus de sous-commande "renew" distincte, "run" emission ET
# renouvellement. --renew-force pour agir meme si lego jugerait le
# renouvellement pas encore du.
if [ -f "$LEGO_PATH/certificates/$DOMAIN.crt" ]; then
  echo "==> Cert existant sous $LEGO_PATH — renouvellement…"
  lego_run --renew-force
else
  echo "==> Aucun cert sous $LEGO_PATH — première émission…"
  lego_run
fi

CERT_FILE="$LEGO_PATH/certificates/$DOMAIN.crt"   # fullchain (leaf + intermédiaire)
KEY_FILE="$LEGO_PATH/certificates/$DOMAIN.key"
[ -s "$CERT_FILE" ] && [ -s "$KEY_FILE" ] || {
  echo "ERREUR : lego n'a pas produit $CERT_FILE / $KEY_FILE — abandon avant écriture OpenBao." >&2
  exit 1
}

# 2. Login AppRole (moindre privilège : create/update sur ce seul chemin)
token=$(dexec "$OPENBAO_CONTAINER" bao write -field=token auth/approle/login \
          role_id="$LE_ROLE_ID" secret_id="$LE_SECRET_ID")

# 3. Écriture KV — bao kv put lit le contenu des fichiers via @chemin
docker cp "$CERT_FILE" "$OPENBAO_CONTAINER:/tmp/wildcard.crt"
docker cp "$KEY_FILE" "$OPENBAO_CONTAINER:/tmp/wildcard.key"
dexec -e BAO_TOKEN="$token" "$OPENBAO_CONTAINER" \
  bao kv put "$KV_PATH" cert=@/tmp/wildcard.crt key=@/tmp/wildcard.key
dexec "$OPENBAO_CONTAINER" rm -f /tmp/wildcard.crt /tmp/wildcard.key

echo "$(date -Is) cert wildcard $DOMAIN écrit dans $KV_PATH."
echo "  -> redéployer pomeguac_certs (tag certs) sur les hôtes en pomeguac_tls_cert_source: openbao."
