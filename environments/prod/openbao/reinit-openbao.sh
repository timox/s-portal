#!/usr/bin/env bash
# =============================================================================
# reinit-openbao.sh — REMISE À ZÉRO d'OpenBao + ménage + re-bootstrap (one-shot)
# =============================================================================
# ⚠ DESTRUCTIF : efface TOUTES les données du coffre (raft). À n'utiliser que
# sur un coffre VIDE / en phase d'essai. Sur la VM portal-sat0.example.lan (10.0.1.84),
# en root. Pas un rôle Ansible (cf. feedback_ansible_no_oneshot).
#
# Enchaîne :
#   0. ménage : efface (shred) les fichiers d'init résiduels (host + volume)
#   1. stop container -> wipe raft (/data/openbao/{raft,vault.db}) -> start
#   2. attend l'API -> lance bootstrap-openbao.sh (init + KV/Transit/policies/AppRole)
#
# Le wipe INVALIDE tout credential précédent (root token, recovery keys, AppRole
# role_id/secret_id) : c'est la façon propre de repartir si des creds ont fuité.
#
# Les NOUVEAUX secrets s'affichent à la FIN, DANS CE TERMINAL : capture-les ici,
# stocke-les hors-bande (coffre perso / cred AWX), NE LES COLLE nulle part,
# puis efface le fichier d'init indiqué (`shred -u`).
#
# Usage :
#   ssh root@10.0.1.84
#   /data/pomeguac/environments/prod/openbao/reinit-openbao.sh
# =============================================================================
set -euo pipefail

CONTAINER="${OPENBAO_CONTAINER:-openbao}"
DATA_DIR="${OPENBAO_DATA_DIR:-/data/openbao}"
HERE="$(cd "$(dirname "$0")" && pwd)"

echo "================================================================"
echo " ⚠  REINIT OpenBao — efface TOUT le coffre + invalide les creds"
echo "      container : $CONTAINER"
echo "      données   : $DATA_DIR/{raft,vault.db}"
echo "================================================================"
read -rp " Pour confirmer, tape exactement  REINIT  : " CONFIRM
[ "$CONFIRM" = "REINIT" ] || { echo "Annulé."; exit 1; }

# --- 0. Ménage : fichiers d'init résiduels (secrets) ------------------------
echo "==> Ménage des fichiers d'init résiduels…"
for f in /root/openbao-bootstrap-init.json "$DATA_DIR/.bootstrap-init.json"; do
  if [ -e "$f" ]; then
    shred -u "$f" 2>/dev/null || rm -f "$f"
    echo "    effacé : $f"
  fi
done

# --- 1. Wipe raft (reset complet) -------------------------------------------
echo "==> Arrêt du container…"
docker stop "$CONTAINER" >/dev/null
echo "==> Effacement des données raft…"
rm -rf "$DATA_DIR/raft" "$DATA_DIR/vault.db"
echo "==> Redémarrage (coffre vierge, non initialisé)…"
docker start "$CONTAINER" >/dev/null

# --- 2. Attente API puis bootstrap ------------------------------------------
echo "==> Attente de l'API OpenBao…"
for _ in $(seq 1 30); do
  out=$(docker exec -e BAO_ADDR=https://127.0.0.1:8200 -e BAO_SKIP_VERIFY=true \
        "$CONTAINER" bao status 2>&1 || true)
  if echo "$out" | grep -q 'Initialized'; then echo "    API up."; break; fi
  sleep 1
done

echo "==> Lancement du bootstrap…"
echo
exec "$HERE/bootstrap-openbao.sh"
