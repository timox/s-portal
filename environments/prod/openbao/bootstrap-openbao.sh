#!/usr/bin/env bash
# =============================================================================
# bootstrap-openbao.sh — initialisation one-shot d'OpenBao (essai)
# =============================================================================
# Opération INTERACTIVE à lancer UNE FOIS, après le 1er `deploy-openbao.yml`,
# directement sur la VM satellite dédiée portal-sat0.example.lan (10.0.1.84). Pas un rôle
# Ansible (cf. feedback_ansible_no_oneshot : one-shot interactif = shell).
#
# Pré-requis :
#   - container `openbao` up (deploy-openbao.yml lancé) et AUTO-UNSEAL actif
#     (seal "static" via OPENBAO_UNSEAL_KEY dans le .env) -> OpenBao démarre
#     descelé mais NON initialisé.
#
# Ce script (idempotent) :
#   1. initialise OpenBao (génère recovery keys + root token) si besoin
#   2. active les moteurs KV v2 + Transit (+ clé credentials-api)
#   3. active l'auth AppRole + crée un rôle "ansible" (role_id/secret_id)
#   4. pose des policies au moindre privilège
#   5. crée l'AppRole "letsencrypt" (écriture seule sur secret/certs/wildcard),
#      consommée par scripts/renew-letsencrypt.sh
#   5bis. crée l'AppRole "letsencrypt-subdomains" (écriture seule sur
#      secret/certs/subdomains/*), consommée par la capability `acme` de
#      l'agent unifié (issue-letsencrypt-subdomain.sh, DNS-01 par sous-domaine)
#   6. active le moteur PKI interne (CA racine, rôle "internal" restreint à
#      allowed_domains) + AppRole "pki-issuer" (emission seule) — self-service
#      certs internes, cf. GESTION-CERTIFICATS.md
#
# Les secrets générés (recovery keys, root token, role_id/secret_id) sont écrits
# dans un fichier root-only et AFFICHÉS une fois : à recopier HORS de la VM
# (cred AWX / coffre hors-bande) puis à supprimer. Cf doc §9/§10.
#
# Usage :
#   ssh root@10.0.1.84
#   /data/pomeguac/environments/prod/openbao/bootstrap-openbao.sh
# =============================================================================
set -euo pipefail

CONTAINER="${OPENBAO_CONTAINER:-openbao}"
INIT_OUT="/root/openbao-bootstrap-init.json"   # root-only, HORS du volume raft, à effacer après copie
TRANSIT_KEY="${OPENBAO_TRANSIT_KEY:-credentials-api}"

# `bao` dans le container ; TLS localhost = cert wildcard (CN != 127.0.0.1) donc
# skip-verify pour l'accès loopback interne uniquement.
bao() { docker exec -e BAO_ADDR="https://127.0.0.1:8200" -e BAO_SKIP_VERIFY=true "$CONTAINER" bao "$@"; }
bao_in() { docker exec -i -e BAO_ADDR="https://127.0.0.1:8200" -e BAO_SKIP_VERIFY=true "$CONTAINER" bao "$@"; }

echo "==> Container : $CONTAINER"
if ! docker inspect "$CONTAINER" >/dev/null 2>&1; then
  echo "ERREUR : container '$CONTAINER' introuvable. Lance d'abord deploy-openbao.yml." >&2
  exit 1
fi

# --- 1. Initialisation (idempotent) -----------------------------------------
INITIALIZED=$(bao status -format=json 2>/dev/null | tr -d ' ' | grep -o '"initialized":[a-z]*' | cut -d: -f2 || echo "false")
if [ "$INITIALIZED" = "true" ]; then
  echo "==> OpenBao déjà initialisé — étape init sautée."
  echo "    (Fournis BAO_TOKEN=root token existant via l'env si besoin des étapes suivantes.)"
else
  echo "==> Initialisation (auto-unseal static -> recovery keys)…"
  # Auto-unseal => init génère des RECOVERY keys (pas des unseal keys Shamir).
  bao operator init -recovery-shares=5 -recovery-threshold=3 -format=json > "$INIT_OUT"
  chmod 600 "$INIT_OUT"
  echo "    Sortie init écrite dans $INIT_OUT (mode 600, sur la VM)."
fi

# Récupère le root token : depuis l'env BAO_TOKEN, sinon depuis le fichier init.
ROOT_TOKEN="${BAO_TOKEN:-}"
if [ -z "$ROOT_TOKEN" ] && [ -f "$INIT_OUT" ]; then
  ROOT_TOKEN=$(tr -d ' ' < "$INIT_OUT" | grep -o '"root_token":"[^"]*"' | cut -d'"' -f4 || true)
fi
if [ -z "$ROOT_TOKEN" ]; then
  echo "ERREUR : root token introuvable (ni BAO_TOKEN, ni $INIT_OUT). Abandon." >&2
  exit 1
fi
export ROOT_TOKEN
bao() { docker exec -e BAO_ADDR="https://127.0.0.1:8200" -e BAO_SKIP_VERIFY=true -e BAO_TOKEN="$ROOT_TOKEN" "$CONTAINER" bao "$@"; }
bao_in() { docker exec -i -e BAO_ADDR="https://127.0.0.1:8200" -e BAO_SKIP_VERIFY=true -e BAO_TOKEN="$ROOT_TOKEN" "$CONTAINER" bao "$@"; }

echo "==> Statut :" && bao status -format=json | grep -E '"(initialized|sealed)"' || true

# --- 2. Moteurs de secrets (idempotent) -------------------------------------
secrets_enabled() { bao secrets list -format=json 2>/dev/null | grep "\"$1/\"" >/dev/null; }

if secrets_enabled "secret"; then echo "==> KV v2 'secret/' déjà actif."
else echo "==> Activation KV v2 sur 'secret/'…"; bao secrets enable -path=secret -version=2 kv; fi

if secrets_enabled "transit"; then echo "==> Transit déjà actif."
else echo "==> Activation Transit…"; bao secrets enable transit; fi

echo "==> Clé Transit '$TRANSIT_KEY' (chiffrement credentials-api)…"
bao write -f "transit/keys/$TRANSIT_KEY" >/dev/null && echo "    OK (idempotent)."

# --- 3. Policies (moindre privilège) ----------------------------------------
echo "==> Policy 'credentials-api' (encrypt/decrypt sur la clé transit)…"
bao_in policy write credentials-api - <<EOF
path "transit/encrypt/$TRANSIT_KEY" { capabilities = ["update"] }
path "transit/decrypt/$TRANSIT_KEY" { capabilities = ["update"] }
EOF

echo "==> Policy 'ansible-read' (lecture des secrets KV)…"
bao_in policy write ansible-read - <<EOF
path "secret/data/*"     { capabilities = ["read", "list"] }
path "secret/metadata/*" { capabilities = ["read", "list"] }
EOF

# --- 4. Auth AppRole + rôle ansible -----------------------------------------
auth_enabled() { bao auth list -format=json 2>/dev/null | grep "\"$1/\"" >/dev/null; }
if auth_enabled "approle"; then echo "==> AppRole déjà actif."
else echo "==> Activation AppRole…"; bao auth enable approle; fi

echo "==> Rôle AppRole 'ansible'…"
bao write auth/approle/role/ansible \
  token_policies="ansible-read" \
  token_ttl=30m token_max_ttl=2h secret_id_ttl=0 >/dev/null
ANSIBLE_ROLE_ID=$(bao read -field=role_id auth/approle/role/ansible/role-id)
ANSIBLE_SECRET_ID=$(bao write -f -field=secret_id auth/approle/role/ansible/secret-id)

# --- 5. Policy + AppRole 'letsencrypt' (écriture cert wildcard) -------------
# Consommé par environments/prod/openbao/scripts/renew-letsencrypt.sh — écrit
# secret/certs/wildcard (champs cert/key) après émission/renouvellement lego.
# Least-privilege : create/update sur ce SEUL chemin, aucun read (le script
# n'a pas besoin de relire ce qu'il vient d'écrire). Lu ensuite côté Ansible
# par l'AppRole 'ansible' existant (ansible-read couvre déjà secret/data/*).
echo "==> Policy 'letsencrypt-writer' (écriture cert/certs/wildcard)…"
bao_in policy write letsencrypt-writer - <<EOF
path "secret/data/certs/wildcard" {
  capabilities = ["create", "update"]
}
path "secret/metadata/certs/wildcard" {
  capabilities = ["read"]
}
EOF

echo "==> Rôle AppRole 'letsencrypt'…"
bao write auth/approle/role/letsencrypt \
  token_policies="letsencrypt-writer" \
  token_ttl=15m token_max_ttl=1h secret_id_ttl=0 >/dev/null
LETSENCRYPT_ROLE_ID=$(bao read -field=role_id auth/approle/role/letsencrypt/role-id)
LETSENCRYPT_SECRET_ID=$(bao write -f -field=secret_id auth/approle/role/letsencrypt/secret-id)

# --- 5bis. Policy + AppRole 'letsencrypt-subdomains' (certs par sous-domaine) -
# Consommé par la capability `acme` de l'agent unifié
# (issue-letsencrypt-subdomain.sh) — émission DNS-01 automatisée par l'API du fournisseur (pas de TXT
# manuelle, contrairement au wildcard). Least-privilege : create/update sur
# secret/data/certs/subdomains/*, pas de read. Lu ensuite côté credentials-api
# par une AppRole de lecture dédiée (pas 'ansible' — hors Ansible).
echo "==> Policy 'letsencrypt-subdomains-writer' (écriture cert/certs/subdomains/*)…"
bao_in policy write letsencrypt-subdomains-writer - <<EOF
path "secret/data/certs/subdomains/*" {
  capabilities = ["create", "update"]
}
path "secret/metadata/certs/subdomains/*" {
  capabilities = ["read", "list"]
}
EOF

echo "==> Rôle AppRole 'letsencrypt-subdomains'…"
bao write auth/approle/role/letsencrypt-subdomains \
  token_policies="letsencrypt-subdomains-writer" \
  token_ttl=15m token_max_ttl=1h secret_id_ttl=0 >/dev/null
LE_SUBDOMAINS_ROLE_ID=$(bao read -field=role_id auth/approle/role/letsencrypt-subdomains/role-id)
LE_SUBDOMAINS_SECRET_ID=$(bao write -f -field=secret_id auth/approle/role/letsencrypt-subdomains/secret-id)

echo "==> Policy 'certs-subdomains-reader' (lecture + suppression du suivi, et wildcard envoyé depuis le portail, pour credentials-api)…"
# certs/wildcard-upload : wildcard envoyé par un admin (écriture + lecture + suppression).
# Chemin distinct de certs/wildcard, que lit Ansible : aucun accès à celui-là.
bao_in policy write certs-subdomains-reader - <<EOF
path "secret/data/certs/subdomains/*"     { capabilities = ["read", "list"] }
path "secret/metadata/certs/subdomains/*" { capabilities = ["read", "list", "delete"] }
path "secret/data/certs/wildcard-upload"     { capabilities = ["create", "read", "update"] }
path "secret/metadata/certs/wildcard-upload" { capabilities = ["read", "delete"] }
EOF
echo "==> Rôle AppRole 'certs-subdomains-reader'…"
bao write auth/approle/role/certs-subdomains-reader \
  token_policies="certs-subdomains-reader" \
  token_ttl=15m token_max_ttl=1h secret_id_ttl=0 >/dev/null
CERTS_READER_ROLE_ID=$(bao read -field=role_id auth/approle/role/certs-subdomains-reader/role-id)
CERTS_READER_SECRET_ID=$(bao write -f -field=secret_id auth/approle/role/certs-subdomains-reader/secret-id)

# --- 6. Moteur PKI interne (intermédiaire signé par une racine HORS LIGNE) --
# La racine n'est jamais dans OpenBao (cérémonie manuelle : GESTION-CERTIFICATS.md
# §2bis A à E). Ce script active le montage et écrit la CSR de l'intermédiaire ;
# sans intermédiaire signé importé (`pki/intermediate/set-signed`), il s'arrête :
# aucune CA de repli n'est générée. Une fois l'intermédiaire importé, rejouer le
# script pose URLs, rôle et ACME. Rôle 'internal' restreint à des domaines
# explicites (pas allow_any_name), ajustables par les variables ci-dessous.
# DN de l'intermédiaire : C=FR, O=Example Org, CN=Example Org Intermediate CA.
PKI_INT_CN="${PKI_INT_CN:-Example Org Intermediate CA}"
PKI_INT_O="${PKI_INT_O:-Example Org}"
PKI_INT_C="${PKI_INT_C:-FR}"
PKI_INT_KEY_NAME="${PKI_INT_KEY_NAME:-example-int}"
PKI_INT_TTL="${PKI_INT_TTL:-43800h}"     # 5 ans, durée de l'intermédiaire (cf. §2bis)
PKI_ROLE="${PKI_ROLE:-internal}"
PKI_ROLE_TTL="${PKI_ROLE_TTL:-2160h}"    # 90 jours, proposition — ajustable
PKI_ALLOWED_DOMAINS="${PKI_ALLOWED_DOMAINS:-example.com,example.lan}"
# Rôle 'infra' : équipements d'infrastructure (hyperviseurs, iDRAC, baies), qui se
# renouvellent à la main. Domaine interne seul, 2 ans, hors ACME. Plafonné par la durée
# de l'intermédiaire : un certificat ne dure jamais plus que l'autorité qui le signe.
PKI_INFRA_ROLE="infra"
PKI_INFRA_TTL="${PKI_INFRA_TTL:-17520h}"  # 2 ans
PKI_INFRA_ALLOWED_DOMAINS="${PKI_INFRA_ALLOWED_DOMAINS:-example.lan}"
PKI_CA_OUT="/data/openbao/pki/ca-chain.crt"        # hors du volume raft, export pratique
PKI_CSR_OUT="/data/openbao/pki/intermediate.csr"   # à signer avec la racine hors ligne
# Mêmes adresses que le cluster ACME : joignables DIRECTEMENT par les clients qui
# valident la chaîne (pas openbao.<domaine>, derrière oauth2-proxy).
PKI_CLUSTER_PATH="${PKI_CLUSTER_PATH:-https://pki.example.com:8200/v1/pki}"

if secrets_enabled "pki"; then
  echo "==> PKI 'pki/' déjà actif."
else
  echo "==> Activation moteur PKI…"
  bao secrets enable pki
fi
# À chaque passage, pas seulement à l'activation : sans ce plafond, le montage borne
# les émissions à la durée système (32 jours), quel que soit le max_ttl du rôle.
bao secrets tune -max-lease-ttl="$PKI_INT_TTL" pki >/dev/null

if ! bao read -field=certificate pki/cert/ca >/dev/null 2>&1; then
  # Une CSR déjà écrite n'est pas régénérée : chaque génération crée une nouvelle clé, et
  # l'ancienne CSR, signée entre-temps, ne s'importerait plus. Montage recréé : supprimer le fichier.
  if [ ! -s "$PKI_CSR_OUT" ]; then
    echo "==> Pas d'intermédiaire signé : CSR '$PKI_INT_CN' (clé EC P-384, elle reste dans OpenBao)…"
    mkdir -p "$(dirname "$PKI_CSR_OUT")"
    bao write -field=csr pki/intermediate/generate/internal \
      common_name="$PKI_INT_CN" organization="$PKI_INT_O" country="$PKI_INT_C" \
      key_name="$PKI_INT_KEY_NAME" key_type=ec key_bits=384 ttl="$PKI_INT_TTL" > "$PKI_CSR_OUT"
  fi
  echo "ERREUR : intermédiaire absent. CSR écrite dans $PKI_CSR_OUT." >&2
  echo "  1. La signer avec la racine hors ligne (GESTION-CERTIFICATS.md §2bis C)." >&2
  echo "  2. docker exec -i -e BAO_ADDR=https://127.0.0.1:8200 -e BAO_SKIP_VERIFY=true -e BAO_TOKEN $CONTAINER \\" >&2
  echo "       bao write pki/intermediate/set-signed certificate=- < intermediate-bundle.pem" >&2
  echo "  3. Rejouer ce script." >&2
  exit 1
fi

rm -f "$PKI_CSR_OUT"
# Adresses propres à chaque autorité ({{issuer_id}}) : un certificat pointe vers la CRL
# de l'intermédiaire qui l'a signé, même quand plusieurs intermédiaires coexistent dans
# le montage. {{cluster_path}} = pki/config/cluster, écrit avant.
echo "==> URLs AIA et CRL par autorité ($PKI_CLUSTER_PATH/issuer/<id>)…"
bao write pki/config/cluster path="$PKI_CLUSTER_PATH" >/dev/null
bao write pki/config/urls enable_templating=true \
  issuing_certificates="{{cluster_path}}/issuer/{{issuer_id}}/der" \
  crl_distribution_points="{{cluster_path}}/issuer/{{issuer_id}}/crl/der" >/dev/null

# Sans auto_rebuild, la CRL n'est régénérée qu'à une révocation : publiée le 29/10/2026,
# elle a expiré 72 h plus tard (01/11) et les clients qui la vérifient refusent la chaîne.
# OpenBao la reconstruit avant échéance (marge auto_rebuild_grace_period, 12 h par défaut).
echo "==> CRL reconstruite automatiquement (validité 72h)…"
bao write pki/config/crl expiry=72h auto_rebuild=true >/dev/null
bao read pki/crl/rotate >/dev/null

echo "==> Rôle '$PKI_ROLE' (allowed_domains=$PKI_ALLOWED_DOMAINS, TTL $PKI_ROLE_TTL)…"
bao write "pki/roles/$PKI_ROLE" \
  allowed_domains="$PKI_ALLOWED_DOMAINS" \
  allow_subdomains=true \
  allow_ip_sans=true \
  key_type=any \
  ttl="$PKI_ROLE_TTL" \
  max_ttl="$PKI_ROLE_TTL" >/dev/null
# ttl : durée par défaut d'une demande sans durée (le portail n'en envoie pas). Sans
# lui, OpenBao applique celle du montage (768h, 32 jours), pas les 90 jours annoncés.

echo "==> Rôle '$PKI_INFRA_ROLE' (allowed_domains=$PKI_INFRA_ALLOWED_DOMAINS, TTL $PKI_INFRA_TTL)…"
bao write "pki/roles/$PKI_INFRA_ROLE" \
  allowed_domains="$PKI_INFRA_ALLOWED_DOMAINS" \
  allow_subdomains=true \
  allow_ip_sans=true \
  key_type=rsa \
  ttl="$PKI_INFRA_TTL" \
  max_ttl="$PKI_INFRA_TTL" >/dev/null

# ACME : le rôle doit accepter les clés EC (key_type=any), sinon lego échoue avec `badCSR`.
# `bao write` sur un rôle existant remplace tous ses champs : un rejeu sans key_type
# défairait l'activation.
echo "==> ACME du montage pki ($PKI_CLUSTER_PATH/acme/directory, liaison de compte exigée)…"
bao secrets tune -allowed-response-headers=Link -allowed-response-headers=Location \
  -allowed-response-headers=Replay-Nonce pki >/dev/null
# pki/config/acme (activation, EAB obligatoire, dns_resolver du défi DNS-01) n'est plus
# écrit ici : seul écrivain, l'inventaire, par
#   BAO_TOKEN=<jeton admin> ansible-playbook deploy-openbao.yml --tags openbao_acme
# Un rejeu de ce script ne défait donc plus ce réglage.
echo "    pki/config/acme : à écrire par deploy-openbao.yml --tags openbao_acme"

echo "==> Policy 'pki-issuer' (émission + suivi self-service, jamais la CA racine)…"
bao_in policy write pki-issuer - <<EOF
path "pki/issue/$PKI_ROLE" {
  capabilities = ["create", "update"]
}
path "pki/issue/$PKI_INFRA_ROLE" {
  capabilities = ["create", "update"]
}
path "pki/revoke" {
  capabilities = ["create", "update"]
}
# auto_rebuild=true : une révocation ne reconstruit plus la CRL ; le portail la
# reconstruit juste après chaque révocation.
path "pki/crl/rotate" {
  capabilities = ["read"]
}
path "pki/roles/$PKI_ROLE" {
  capabilities = ["read"]
}
path "pki/roles/$PKI_INFRA_ROLE" {
  capabilities = ["read"]
}
path "pki/cert/ca" {
  capabilities = ["read"]
}
path "pki/cert/*" {
  capabilities = ["read"]
}
path "pki/certs" {
  capabilities = ["list"]
}
path "secret/data/pki-meta/*" {
  capabilities = ["create", "update", "read"]
}
path "secret/metadata/pki-meta/*" {
  capabilities = ["read", "list", "delete"]
}
EOF
echo "==> Rôle AppRole 'pki-issuer'…"
bao write auth/approle/role/pki-issuer \
  token_policies="pki-issuer" \
  token_ttl=15m token_max_ttl=1h secret_id_ttl=0 >/dev/null
PKI_ISSUER_ROLE_ID=$(bao read -field=role_id auth/approle/role/pki-issuer/role-id)
PKI_ISSUER_SECRET_ID=$(bao write -f -field=secret_id auth/approle/role/pki-issuer/secret-id)

mkdir -p "$(dirname "$PKI_CA_OUT")"
bao read -field=certificate pki/cert/ca_chain > "$PKI_CA_OUT"
chmod 644 "$PKI_CA_OUT"

cat <<EOF

--------------------------------------------------------------------------------
 PKI INTERNE ACTIVE (pki/, rôle '$PKI_ROLE').
--------------------------------------------------------------------------------
  - Chaîne exportée : $PKI_CA_OUT (intermédiaire + racine). Ce qui se distribue
    aux hôtes (pomeguac_custom_ca_certs, Kemp, NAS) est root.crt, produit par la
    cérémonie hors ligne : jamais l'intermédiaire seul.
  - Émission depuis la page admin Certificats (credentials-api, AppRole
    'pki-issuer' ci-dessous) ou à la main :
        bao write pki/issue/$PKI_ROLE common_name=test.exemple ip_sans=127.0.0.1 key_type=rsa key_bits=2048
--------------------------------------------------------------------------------
EOF

# --- Récap secrets à exfiltrer hors-bande -----------------------------------
cat <<EOF

================================================================================
 BOOTSTRAP OK. À RECOPIER HORS DE LA VM (cred AWX / coffre), PUIS EFFACER :
================================================================================
  - Recovery keys + root token : $INIT_OUT  (rm -f après copie)
  - AppRole 'ansible' :
        role_id   = $ANSIBLE_ROLE_ID
        secret_id = $ANSIBLE_SECRET_ID
    -> pomeguac_openbao_approle_role_id / _secret_id (secrets.yml, hors git)
  - AppRole 'letsencrypt' (écriture cert/certs/wildcard uniquement) :
        role_id   = $LETSENCRYPT_ROLE_ID
        secret_id = $LETSENCRYPT_SECRET_ID
    -> à coller dans /root/.openbao-letsencrypt-approle (mode 600, SUR CETTE
       VM UNIQUEMENT — jamais dans secrets.yml, ce credential ne sert qu'au
       script local renew-letsencrypt.sh) sous la forme :
        LE_ROLE_ID=$LETSENCRYPT_ROLE_ID
        LE_SECRET_ID=$LETSENCRYPT_SECRET_ID
  - AppRole 'letsencrypt-subdomains' (écriture cert/certs/subdomains/* uniquement) :
        role_id   = $LE_SUBDOMAINS_ROLE_ID
        secret_id = $LE_SUBDOMAINS_SECRET_ID
    -> à coller dans /data/openbao/.approle-letsencrypt-subdomains (mode 600,
       PAS /root : le script tourne dans le conteneur agent (capability acme),
       qui ne monte que /data) — consommé par issue-letsencrypt-subdomain.sh :
        LE_ROLE_ID=$LE_SUBDOMAINS_ROLE_ID
        LE_SECRET_ID=$LE_SUBDOMAINS_SECRET_ID
  - AppRole 'certs-subdomains-reader' (lecture cert/certs/subdomains/*) :
        role_id   = $CERTS_READER_ROLE_ID
        secret_id = $CERTS_READER_SECRET_ID
    -> pomeguac_certs_subdomains_reader_role_id / _secret_id (secrets.yml,
       hors git — lu par credentials-api pour la page admin Certificats)
  - AppRole 'dns-reader' : créé par Ansible (deploy-openbao.yml --tags openbao_dns).
  - AppRole 'pki-issuer' (émission seule sur pki/issue/$PKI_ROLE) :
        role_id   = $PKI_ISSUER_ROLE_ID
        secret_id = $PKI_ISSUER_SECRET_ID
    -> pomeguac_pki_issuer_role_id / _secret_id (secrets.yml, hors git — lu
       par credentials-api pour l'émission self-service)

 RAPPEL : la clé Static d'unseal (pomeguac_openbao_unseal_key) fait partie du
 plan de restauration — sans elle, un snapshot raft est inexploitable.

 À FAIRE ENSUITE (hors essai) :
  - Auth OIDC Keycloak (UI humaine) :   bao auth enable oidc + config (client KC)
  - Creds DB dynamiques :               bao secrets enable database + roles
  - Valider community.hashi_vault contre cet OpenBao (lookup AppRole)
  - Révoquer le root token une fois l'AppRole/OIDC en place :
        bao token revoke <root_token>
================================================================================
EOF
