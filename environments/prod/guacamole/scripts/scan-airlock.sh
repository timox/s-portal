#!/usr/bin/env bash
# =============================================================================
# scan-airlock.sh — sas antivirus du drive Guacamole
# =============================================================================
# Balaye périodiquement (POLL_INTERVAL) :
#   /staging  (INGRESS : déposé par l'extension filetransfer, PC -> session)
#   /drive    (EGRESS  : écrit par Windows via SMB, session -> PC)
#
# Choix balayage périodique (et non inotify) : les dossiers /<user> du drive
# sont créés dynamiquement à la connexion ; inotify -r ne surveille pas les
# sous-dossiers créés après son démarrage -> on raterait des fichiers. Un
# balayage court (10s) + contrôle de stabilité est robuste et simple.
#
# Pour chaque fichier (modifié depuis le dernier passage, stable >= SETTLE s) :
#   scan_file() -> CLEAN | INFECTED | ERROR  (backend enfichable, cf SCAN_BACKEND)
#   INGRESS+CLEAN    : déplacé /staging/<user>/<rel> -> /drive/<user>/<rel>
#   EGRESS +CLEAN    : laissé en place (téléchargeable via l'extension)
#   *      +INFECTED : déplacé en /quarantine/<user>/, jamais livré
#   *      +ERROR    : laissé en place (fail-safe : pas de livraison)
#
# Audit : une ligne par fichier sur stdout -> log-driver Docker -> rsyslog central.
#
# Backend (SCAN_BACKEND) : clamd (défaut, clamdscan --stream vers guacamole-clamav)
#                          icap (RÉSERVÉ ESET ESSL / c-icap — non implémenté)
# =============================================================================
set -u

STAGING="${STAGING_DIR:-/staging}"
DRIVE="${DRIVE_DIR:-/drive}"
QUAR="${QUARANTINE_DIR:-/quarantine}"

# UID/GID dedie de guacd (lecteur du drive RDP) : les fichiers livres doivent lui
# appartenir, sinon guacd (non-root) ne les voit pas dans la session. Defaut 64200
# (hors comptes de login de l'hote ; NE PAS utiliser 1000 = compte 'example').
DRIVE_UID="${DRIVE_UID:-64200}"
DRIVE_GID="${DRIVE_GID:-64200}"

SCAN_BACKEND="${SCAN_BACKEND:-clamd}"
CLAMAV_HOST="${CLAMAV_HOST:-guacamole-clamav}"
CLAMAV_PORT="${CLAMAV_PORT:-3310}"

# EGRESS_ENABLED=false : ne scanne que l'ingress. Pour un sas dont la zone livree ($DRIVE) n'est
# qu'un relais consomme aussitot (Filestash) : sans cela, chaque fichier propre serait scanne
# et journalise une seconde fois en egress.
EGRESS_ENABLED="${EGRESS_ENABLED:-true}"

POLL_INTERVAL="${POLL_INTERVAL:-10}"   # secondes entre deux passages
SETTLE="${SETTLE_SECONDS:-3}"          # âge min (s) avant de scanner (anti écriture en cours)
CLAMD_CONF="/tmp/clamd-client.conf"

# Journalisation DB : 1 ligne par evenement dans la table filetransfer_scan_log
# de la base Guacamole locale, EN PLUS du log stdout (rsyslog). Le portail
# (credentials-api) lit cette table en multi-source -> rapport admin centralise,
# extensible a plusieurs Guacamole. Le scanner et guacamole-db sont deja sur le
# meme reseau pomeguac-net (aucun reseau Docker ajoute).
SCAN_DB_LOG_ENABLED="${SCAN_DB_LOG_ENABLED:-true}"
DB_HOST="${GUACAMOLE_DB_HOST:-guacamole-db}"
DB_PORT="${GUACAMOLE_DB_PORT:-5432}"
DB_NAME="${GUACAMOLE_DB_NAME:-guacamole_db}"
DB_USER="${GUACAMOLE_DB_USER:-guacamole_user}"
DB_PASSWORD="${GUACAMOLE_DB_PASSWORD:-}"

_THREAT=""   # nom de signature renseigne par scan_file() sur INFECTED

log() { echo "$(date -u '+%Y-%m-%dT%H:%M:%SZ') drive-airlock $*"; }

# Cree la table de journal de scan si absente (idempotent). Le scanner en est
# l'ecrivain ; credentials-api la lit en tolerant son absence.
ensure_scan_table() {
  [ "$SCAN_DB_LOG_ENABLED" = "true" ] || return 0
  if [ -z "$DB_PASSWORD" ]; then
    log "WARN db-log: GUACAMOLE_DB_PASSWORD vide -> journalisation DB desactivee"
    SCAN_DB_LOG_ENABLED=false; return 0
  fi
  if PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" \
       -d "$DB_NAME" -qtAX -v ON_ERROR_STOP=1 >/dev/null 2>&1 <<'SQL'
CREATE TABLE IF NOT EXISTS filetransfer_scan_log (
    id          BIGSERIAL    PRIMARY KEY,
    scanned_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    zone        VARCHAR(16)  NOT NULL,
    username    VARCHAR(128) NOT NULL,
    file_name   TEXT         NOT NULL,
    size_bytes  BIGINT       NOT NULL DEFAULT 0,
    verdict     VARCHAR(16)  NOT NULL,
    action      VARCHAR(32)  NOT NULL,
    threat      TEXT
);
CREATE INDEX IF NOT EXISTS idx_ftscan_at      ON filetransfer_scan_log (scanned_at DESC);
CREATE INDEX IF NOT EXISTS idx_ftscan_verdict ON filetransfer_scan_log (verdict);
SQL
  then
    log "db-log: table filetransfer_scan_log prete ($DB_HOST/$DB_NAME)"
  else
    log "WARN db-log: init table impossible -> continue sans DB"
    SCAN_DB_LOG_ENABLED=false
  fi
}

# Insere une ligne d'audit en DB. Valeurs quotees par psql (:'var') -> pas
# d'injection possible depuis un nom de fichier ou d'utilisateur.
# NB : psql interpole :'var' depuis stdin/-f mais PAS depuis -c -> on passe le
# SQL par stdin (heredoc quote, donc le shell n'y touche pas non plus).
db_log() {  # zone user file size verdict action threat
  [ "$SCAN_DB_LOG_ENABLED" = "true" ] || return 0
  if ! PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" \
      -d "$DB_NAME" -qtAX -v ON_ERROR_STOP=1 \
      -v zone="$1" -v uname="$2" -v fname="$3" -v sz="${4:-0}" \
      -v vd="$5" -v act="$6" -v thr="${7:-}" >/dev/null 2>&1 <<'SQL'
INSERT INTO filetransfer_scan_log (zone, username, file_name, size_bytes, verdict, action, threat)
VALUES (:'zone', :'uname', :'fname', NULLIF(:'sz','')::bigint, :'vd', :'act', NULLIF(:'thr',''));
SQL
  then
    log "WARN db-log: insert echoue (zone=$1 user=$2 file=$3)"
  fi
}

# Audit unifie : 1 ligne stdout (rsyslog) + 1 ligne DB (rapport admin portail).
audit() {  # zone user file size verdict action [threat]
  local threat="${7:-}"
  log "zone=$1 user=$2 file=$3 size=$4 verdict=$5 action=$6${threat:+ threat=$threat}"
  db_log "$1" "$2" "$3" "$4" "$5" "$6" "$threat"
}

# -----------------------------------------------------------------------------
# Backend de scan — 0 = CLEAN, 1 = INFECTED, 2 = ERROR
# -----------------------------------------------------------------------------
scan_file() {
  local f="$1" out rc
  _THREAT=""
  case "$SCAN_BACKEND" in
    clamd)
      out=$(clamdscan --config-file="$CLAMD_CONF" --stream --no-summary "$f" 2>/dev/null)
      rc=$?
      if [ "$rc" -eq 1 ]; then
        # ligne type "stream: Eicar-Test-Signature FOUND" -> on extrait la signature
        _THREAT=$(printf '%s\n' "$out" | sed -n 's/.*: \(.*\) FOUND$/\1/p' | head -1)
      fi
      return "$rc"
      ;;
    icap)
      # FUTUR (ESET ESSL / c-icap) : c-icap-client -i "$ICAP_HOST" -p "${ICAP_PORT:-1344}"
      #   -s "${ICAP_SERVICE:-av_scan}" -req "$f" -d 0 ...  puis parser la réponse.
      log "ERROR backend icap non implémenté"; return 2
      ;;
    *) log "ERROR backend inconnu SCAN_BACKEND=$SCAN_BACKEND"; return 2 ;;
  esac
}

# base + fullpath -> _USER (1er segment) et _REL (chemin sous /<user>)
split_path() {
  local base="$1" full="$2" tail
  tail="${full#"$base"/}"
  _USER="${tail%%/*}"
  if [ "$_USER" = "$tail" ]; then _REL="$tail"; else _REL="${tail#"$_USER"/}"; fi
}

handle_ingress() {
  local f="$1"; [ -f "$f" ] || return
  split_path "$STAGING" "$f"
  local user="$_USER" rel="$_REL" size; size=$(stat -c%s "$f" 2>/dev/null || echo 0)
  scan_file "$f"; local rc=$?
  if [ "$rc" -eq 0 ]; then
    mkdir -p "$DRIVE/$user/$(dirname "$rel")"
    # Dossier user du drive : appartenir a guacd (cree par le scanner=root si
    # l'upload precede la 1ere connexion RDP).
    chown "$DRIVE_UID:$DRIVE_GID" "$DRIVE/$user" 2>/dev/null || true
    if mv -f "$f" "$DRIVE/$user/$rel" 2>/dev/null; then
      # Le fichier livre doit etre lisible par guacd (uid dedie) : sinon livre
      # mais invisible/inouvrable dans la session RDP.
      chown "$DRIVE_UID:$DRIVE_GID" "$DRIVE/$user/$rel" 2>/dev/null || true
      chmod 660 "$DRIVE/$user/$rel" 2>/dev/null || true
      audit ingress "$user" "$rel" "$size" CLEAN delivered
    else
      audit ingress "$user" "$rel" "$size" CLEAN deliver_failed
    fi
  elif [ "$rc" -eq 1 ]; then
    mkdir -p "$QUAR/$user"
    mv -f "$f" "$QUAR/$user/$(basename "$rel").$(date -u +%Y%m%dT%H%M%SZ)" 2>/dev/null
    audit ingress "$user" "$rel" "$size" INFECTED quarantined "$_THREAT"
  else
    audit ingress "$user" "$rel" "$size" ERROR held
  fi
}

handle_egress() {
  local f="$1"; [ -f "$f" ] || return
  split_path "$DRIVE" "$f"
  local user="$_USER" rel="$_REL" size; size=$(stat -c%s "$f" 2>/dev/null || echo 0)
  scan_file "$f"; local rc=$?
  if [ "$rc" -eq 0 ]; then
    audit egress "$user" "$rel" "$size" CLEAN available
  elif [ "$rc" -eq 1 ]; then
    mkdir -p "$QUAR/$user"
    mv -f "$f" "$QUAR/$user/$(basename "$rel").$(date -u +%Y%m%dT%H%M%SZ)" 2>/dev/null
    audit egress "$user" "$rel" "$size" INFECTED quarantined "$_THREAT"
  else
    audit egress "$user" "$rel" "$size" ERROR held
  fi
}

# Balaye une zone : fichiers modifiés depuis $1, stables (âge >= SETTLE)
sweep() {  # $1=since_epoch $2=base $3=handler
  local since="$1" base="$2" handler="$3" f age now
  [ -d "$base" ] || return
  find "$base" -type f -newermt "@$since" 2>/dev/null | while IFS= read -r f; do
    now=$(date +%s)
    age=$(( now - $(stat -c %Y "$f" 2>/dev/null || echo "$now") ))
    [ "$age" -lt "$SETTLE" ] && continue        # encore en cours d'écriture -> prochain passage
    "$handler" "$f"
  done
}

# -----------------------------------------------------------------------------
mkdir -p "$STAGING" "$DRIVE" "$QUAR"
if [ "$SCAN_BACKEND" = "clamd" ]; then
  printf 'TCPAddr %s\nTCPSocket %s\n' "$CLAMAV_HOST" "$CLAMAV_PORT" > "$CLAMD_CONF"
fi
ensure_scan_table
log "start backend=$SCAN_BACKEND clamd=$CLAMAV_HOST:$CLAMAV_PORT egress=$EGRESS_ENABLED poll=${POLL_INTERVAL}s settle=${SETTLE}s staging=$STAGING drive=$DRIVE quarantine=$QUAR db_log=$SCAN_DB_LOG_ENABLED"

last_since=0   # 1er passage : tout l'existant
while true; do
  start=$(date +%s)
  sweep "$last_since" "$STAGING" handle_ingress
  [ "$EGRESS_ENABLED" = "true" ] && sweep "$last_since" "$DRIVE" handle_egress
  # léger recouvrement : reprendre avant ce passage pour ne rien manquer
  last_since=$(( start - SETTLE - 1 ))
  sleep "$POLL_INTERVAL"
done
