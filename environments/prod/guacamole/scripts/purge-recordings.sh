#!/bin/bash
# =============================================================================
# PURGE DES ENREGISTREMENTS DE SESSION GUACAMOLE
# =============================================================================
# Supprime les enregistrements (graphiques .guac et typescript) plus vieux que
# RETENTION_DAYS dans /data/guacamole/record, puis elague les dossiers vides
# (dossiers ${HISTORY_UUID} graphiques, dossiers ${GUAC_USERNAME} typescript).
#
# Contrairement a purge-drive.sh (qui vide tout chaque nuit), on purge ici par
# AGE : un enregistrement reste consultable RETENTION_DAYS jours.
#
# Usage:
#   ./purge-recordings.sh            - Purge avec confirmation
#   ./purge-recordings.sh --yes      - Sans confirmation (cron)
#   ./purge-recordings.sh --dry-run  - Simulation
#
# Variables d'environnement:
#   RECORD_PATH      (defaut /data/guacamole/record)
#   RETENTION_DAYS   (defaut 10)
#
# Installation cron (geree par Ansible — pomeguac_guacamole).
# =============================================================================

set -e

RECORD_PATH="${RECORD_PATH:-/data/guacamole/record}"
RETENTION_DAYS="${RETENTION_DAYS:-10}"
LOG_FILE="/var/log/guacamole-purge-recordings.log"
DRY_RUN=false
AUTO_YES=false

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1"
}

for arg in "$@"; do
    case $arg in
        --dry-run) DRY_RUN=true ;;
        --yes|-y)  AUTO_YES=true ;;
        --help|-h)
            echo "Usage: $0 [--yes] [--dry-run]   (RETENTION_DAYS=$RETENTION_DAYS)"
            exit 0
            ;;
    esac
done

if [ ! -d "$RECORD_PATH" ]; then
    log "ERREUR: $RECORD_PATH n'existe pas"
    exit 1
fi

# Fichiers candidats (plus vieux que RETENTION_DAYS)
OLD_FILES=$(find "$RECORD_PATH" -mindepth 1 -type f -mtime +"$RETENTION_DAYS" 2>/dev/null | wc -l)
TOTAL_SIZE=$(du -sh "$RECORD_PATH" 2>/dev/null | cut -f1)

log "=== PURGE ENREGISTREMENTS GUACAMOLE ==="
log "Chemin: $RECORD_PATH"
log "Retention: $RETENTION_DAYS jours"
log "Taille totale actuelle: $TOTAL_SIZE"
log "Fichiers > $RETENTION_DAYS j a supprimer: $OLD_FILES"

if [ "$OLD_FILES" -eq 0 ]; then
    log "Rien a purger."
    exit 0
fi

if [ "$DRY_RUN" = true ]; then
    log "MODE DRY-RUN — liste des fichiers concernes :"
    find "$RECORD_PATH" -mindepth 1 -type f -mtime +"$RETENTION_DAYS" -printf '  %TY-%Tm-%Td  %p\n' 2>/dev/null | head -100
    log "MODE DRY-RUN: aucune suppression effectuee"
    exit 0
fi

if [ "$AUTO_YES" != true ]; then
    echo ""
    read -p "Confirmer la suppression de $OLD_FILES enregistrement(s) > $RETENTION_DAYS j ? [y/N] " confirm
    if [ "$confirm" != "y" ] && [ "$confirm" != "Y" ]; then
        log "Purge annulee"
        exit 0
    fi
fi

log "Purge en cours..."
# 1) Supprimer les fichiers trop vieux
find "$RECORD_PATH" -mindepth 1 -type f -mtime +"$RETENTION_DAYS" -delete 2>/dev/null || true
# 2) Elaguer les dossiers devenus vides (jamais la racine $RECORD_PATH)
find "$RECORD_PATH" -mindepth 1 -type d -empty -delete 2>/dev/null || true

NEW_SIZE=$(du -sh "$RECORD_PATH" 2>/dev/null | cut -f1)
log "=== PURGE TERMINEE ==="
log "Taille: $TOTAL_SIZE -> $NEW_SIZE"
exit 0
