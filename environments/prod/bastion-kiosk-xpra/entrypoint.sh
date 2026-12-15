#!/bin/sh
set -e

# --- URL kiosk ---
echo "${KIOSK_URL:-http://intranet.example.lan/}" > /etc/kiosk-url

# --- Sandbox Chrome : 1 -> --no-sandbox ; defaut 0 -> sandbox ACTIF ---
echo "${KIOSK_NO_SANDBOX:-0}" > /etc/kiosk-no-sandbox

# --- Managed policies Chromium (memes conventions que bastion-kiosk-chromium) ---
HOMEPAGE="${KIOSK_HOMEPAGE:-${KIOSK_URL:-http://intranet.example.lan/}}"

ALLOWED="${KIOSK_ALLOWED_DOMAINS:-[]}"
FILTER=""
if [ -n "$ALLOWED" ] && [ "$ALLOWED" != "[]" ] && [ "$ALLOWED" != '""' ]; then
  BUILTIN='"chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai/*","blob:*","data:*","chrome://print/*","chrome-untrusted://print/*"'
  INNER=$(printf '%s' "$ALLOWED" | sed 's/^\[//; s/\]$//')
  if [ -n "$INNER" ]; then MERGED="[$BUILTIN,$INNER]"; else MERGED="[$BUILTIN]"; fi
  FILTER=$(printf ',\n  "URLBlocklist": ["*"],\n  "URLAllowlist": %s' "$MERGED")
fi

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

cat > "/home/kiosk/.config/google-chrome/Default/Preferences" <<'PREFEOF'
{ "intl": { "accept_languages": "fr-FR,fr", "app_locale": "fr", "selected_languages": "fr-FR,fr" } }
PREFEOF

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

# --- Drive de l'utilisateur : bind-mount hote direct (pas de FUSE) ---
mkdir -p /home/kiosk/Drive /home/kiosk/.config/gtk-3.0
printf "file:///home/kiosk/Drive Partage de l'utilisateur\n" \
  > /home/kiosk/.config/gtk-3.0/bookmarks
chown -R kiosk:kiosk /home/kiosk/.config

# --- Auth applicative xpra (module http-header, natif) ---
# Container assigne a UN user (KIOSK_ASSIGNED_USER) : HAProxy pose
# X-Forwarded-User APRES verification oauth2-proxy (anti-spoofing en amont).
AUTH_OPT=""
if [ -n "${KIOSK_ASSIGNED_USER:-}" ]; then
  AUTH_OPT=",auth=http-header(property=X-Forwarded-User,value=${KIOSK_ASSIGNED_USER})"
fi

# --- Session xpra HTML5 ---
# Pas de --exit-with-children : launch-browser.sh porte SA PROPRE boucle de
# resilience (Chrome peut crasher/redemarrer sans faire tomber le serveur xpra).
exec su -s /bin/sh kiosk -c "
  xpra start :100 \
    --bind-tcp='0.0.0.0:9877${AUTH_OPT}' \
    --html=on \
    --daemon=no \
    --start=/usr/local/bin/launch-browser.sh \
    --speaker=disabled --microphone=disabled --webcam=no \
    --notifications=no \
    --system-tray=no
"
