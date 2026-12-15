#!/bin/sh
set -e

# --- URL kiosk ---
echo "${KIOSK_URL:-http://intranet.example.lan/}" > /etc/kiosk-url

# --- Sandbox Chrome ---
# L'env conteneur ne se propage pas dans la session xrdp : on le materialise en
# fichier, lu par launch-browser.sh. 1 -> --no-sandbox ; defaut 0 -> sandbox ACTIF.
echo "${KIOSK_NO_SANDBOX:-0}" > /etc/kiosk-no-sandbox

# --- Managed policies Chromium (générées au runtime depuis env vars) ---
# KIOSK_HOMEPAGE     : URL de la page d'accueil (défaut = KIOSK_URL)
# KIOSK_ALLOWED_DOMAINS : JSON array de filtres Chromium (URLAllowlist).
#   Format CHROMIUM (≠ Firefox WebsiteFilter) : domaines nus, sous-domaines +
#   chemins inclus automatiquement. Ex: '["example.lan","intranet.example.com"]'.
#   vide / [] / ""  -> AUCUN filtre (le kiosque navigue librement).
#   sinon -> URLBlocklist:["*"] + URLAllowlist:<liste>.
#   Modifiable via l'env du broker, SANS rebuild d'image.
HOMEPAGE="${KIOSK_HOMEPAGE:-${KIOSK_URL:-http://intranet.example.lan/}}"

ALLOWED="${KIOSK_ALLOWED_DOMAINS:-[]}"
FILTER=""
if [ -n "$ALLOWED" ] && [ "$ALLOWED" != "[]" ] && [ "$ALLOWED" != '""' ]; then
  # Avec URLBlocklist ["*"], le lecteur PDF interne (extension) et les schemas
  # d'affichage/telechargement sont bloques -> un PDF piege l'utilisateur. On les
  # garde TOUJOURS dans l'allowlist, en plus des domaines demandes.
  BUILTIN='"chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai/*","blob:*","data:*","chrome://print/*","chrome-untrusted://print/*"'
  INNER=$(printf '%s' "$ALLOWED" | sed 's/^\[//; s/\]$//')
  if [ -n "$INNER" ]; then MERGED="[$BUILTIN,$INNER]"; else MERGED="[$BUILTIN]"; fi
  FILTER=$(printf ',\n  "URLBlocklist": ["*"],\n  "URLAllowlist": %s' "$MERGED")
fi

# Policy plate (schéma Chromium, pas d'enveloppe "policies"). Homepage verrouillée,
# restauration sur la homepage, télémétrie/sync/incognito/devtools coupés, proxy direct.
cat > /etc/opt/chrome/policies/managed/policies.json <<POLEOF
{
  "HomepageLocation": "${HOMEPAGE}",
  "HomepageIsNewTabPage": false,
  "ShowHomeButton": true,
  "RestoreOnStartup": 4,
  "RestoreOnStartupURLs": ["${HOMEPAGE}"],
  "BookmarkBarEnabled": true,
  "DownloadDirectory": "/home/kiosk/Drive",
  "DefaultBrowserSettingEnabled": false,
  "MetricsReportingEnabled": false,
  "IncognitoModeAvailability": 1,
  "DeveloperToolsAvailability": 2,
  "PasswordManagerEnabled": false,
  "PromotionalTabsEnabled": false,
  "BrowserSignin": 0,
  "SyncDisabled": true,
  "CommandLineFlagSecurityWarningsEnabled": false,
  "ProxyMode": "direct"${FILTER}
}
POLEOF

mkdir -p "/home/kiosk/.config/google-chrome/Default"

# Langue FRANCAISE forcee dans le PROFIL. --lang=fr regle l'UI, mais l'Accept-Language
# envoye aux sites (donc la langue des pages : intranet, webfor…) vient des
# preferences intl. Profil neuf a chaque session -> on le seede ici. Le premier
# demarrage, Chrome complete ce Preferences ; on ne pose que les cles de langue.
cat > "/home/kiosk/.config/google-chrome/Default/Preferences" <<'PREFEOF'
{ "intl": { "accept_languages": "fr-FR,fr", "app_locale": "fr", "selected_languages": "fr-FR,fr" } }
PREFEOF

# Favoris SUPPRIMABLES (barre de favoris) : la liste des applications « navigateur »
# que l'utilisateur peut voir (Intranet, Webfor2…), construite par le portail et
# passee en KIOSK_BOOKMARKS — un tableau JSON de children Bookmarks DEJA forme cote
# serveur (aucun parsing JSON en shell). Vide -> un seul signet vers l'accueil.
# On seede le fichier Bookmarks du profil (et NON une policy ManagedBookmarks qui
# le verrouillerait). Profil neuf a chaque session ; checksum vide => Chrome le
# recalcule. NB: visible en fullscreen (barre affichee).
if [ -n "${KIOSK_BOOKMARKS:-}" ]; then
  BOOKMARK_CHILDREN="${KIOSK_BOOKMARKS}"
else
  BOOKMARK_CHILDREN='[ { "date_added": "0", "id": "2", "name": "Intranet", "type": "url", "url": "'"${HOMEPAGE}"'" } ]'
fi
cat > "/home/kiosk/.config/google-chrome/Default/Bookmarks" <<BMKEOF
{
  "checksum": "",
  "roots": {
    "bookmark_bar": {
      "children": ${BOOKMARK_CHILDREN},
      "date_added": "0", "id": "1", "name": "Barre de favoris", "type": "folder"
    },
    "other":  { "children": [], "date_added": "0", "id": "3", "name": "Autres favoris",  "type": "folder" },
    "synced": { "children": [], "date_added": "0", "id": "4", "name": "Favoris mobiles", "type": "folder" }
  },
  "version": 1
}
BMKEOF

# --- xrdp session ---
cat > /etc/xrdp/startwm.sh <<'EOF'
#!/bin/sh
[ -r /etc/profile ] && . /etc/profile
exec dbus-run-session -- /usr/local/bin/launch-browser.sh
EOF
chmod +x /etc/xrdp/startwm.sh

# --- Drive de l'utilisateur ---
# Le dossier /data/guacamole/drive/<user> de l'hote est bind-monte DIRECTEMENT
# dans /home/kiosk/Drive par le broker (docker run -v). Fiable, sans FUSE/chansrv
# (la redirection RDP rdpdr ne se montait jamais dans la session xrdp Linux).
# Le kiosk tourne en uid 64200 (= proprio guacd des dossiers drive en 0700) pour
# les lire/ecrire. Chromium y accede via ses dialogues fichier GTK.

# Traces d'anciens montages : xrdp/chansrv monte un FUSE ~/thinclient_drives
# (redirection rdpdr) qui, ici, reste VIDE et inutile (on passe par le bind-mount).
# Il apparait comme un faux emplacement dans les dialogues fichier -> on le DESACTIVE.
if grep -q '^\[Chansrv\]' /etc/xrdp/sesman.ini; then
  sed -i 's/^#\?[[:space:]]*EnableFuseMount[[:space:]]*=.*/EnableFuseMount=false/' /etc/xrdp/sesman.ini
  grep -q '^EnableFuseMount=false' /etc/xrdp/sesman.ini \
    || sed -i '/^\[Chansrv\]/a EnableFuseMount=false' /etc/xrdp/sesman.ini
fi

# Emplacement clair du partage : alias "Partage de l'utilisateur" -> /home/kiosk/Drive
# dans le selecteur de fichiers GTK (Chromium utilise le file chooser GTK sous Linux).
# NB: on NE chown PAS /home/kiosk/Drive (bind-mount de l'hote, deja uid 64200) ;
# seulement la config du profil.
mkdir -p /home/kiosk/Drive /home/kiosk/.config/gtk-3.0
printf "file:///home/kiosk/Drive Partage de l'utilisateur\n" \
  > /home/kiosk/.config/gtk-3.0/bookmarks
chown -R kiosk:kiosk /home/kiosk/.config

mkdir -p /var/run/xrdp
rm -f /var/run/xrdp/*.pid 2>/dev/null || true
[ -f /etc/xrdp/rsakeys.ini ] || xrdp-keygen xrdp auto || true
xrdp-sesman
exec xrdp --nodaemon
