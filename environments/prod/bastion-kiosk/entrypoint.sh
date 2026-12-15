#!/bin/sh
set -e

# --- URL kiosk ---
echo "${KIOSK_URL:-http://intranet.example.lan/}" > /etc/kiosk-url

# --- Policies Firefox (générées au runtime depuis env vars) ---
# KIOSK_HOMEPAGE     : URL de la page d'accueil (défaut = KIOSK_URL)
# KIOSK_ALLOWED_DOMAINS : JSON array de domaines autorisés
#                       ex: '["*://*.example.lan/*","*://*.intranet.example.com/*"]'
#                       défaut: ["*://*.example.lan/*"]
HOMEPAGE="${KIOSK_HOMEPAGE:-${KIOSK_URL:-http://intranet.example.lan/}}"

# Filtre d'URL (WebsiteFilter) : PILOTE PAR KIOSK_ALLOWED_DOMAINS.
#   vide / [] / ""  -> AUCUN filtre (le kiosque navigue librement)
#   ex ["*://*.example.lan/*"] -> Block all + exceptions
# Modifiable via l'env du broker, SANS rebuild d'image.
ALLOWED="${KIOSK_ALLOWED_DOMAINS:-[]}"
FILTER=""
if [ -n "$ALLOWED" ] && [ "$ALLOWED" != "[]" ] && [ "$ALLOWED" != '""' ]; then
  FILTER=$(printf ',\n    "WebsiteFilter": { "Block": ["<all_urls>"], "Exceptions": %s }' "$ALLOWED")
fi


POLICIES=$(cat <<POLEOF
{
  "policies": {
    "Homepage": {
      "URL": "${HOMEPAGE}",
      "Locked": true,
      "StartPage": "homepage"
    },
    "OverrideFirstRunPage": "",
    "OverridePostUpdatePage": "",
    "DontCheckDefaultBrowser": true,
    "DisableFirefoxAccounts": true,
    "DisableTelemetry": true,
    "DisablePocket": true,
    "DisablePrivateBrowsing": true,
    "DisableProfileImport": true,
    "NoDefaultBookmarks": true,
    "BlockAboutConfig": true,
    "BlockAboutProfiles": true,
    "RequestedLocales": ["fr"],
    "Proxy": { "Mode": "none", "Locked": true }${FILTER}
  }
}
POLEOF
)

echo "$POLICIES" > /usr/lib/firefox-esr/distribution/policies.json
echo "$POLICIES" > /etc/firefox-esr/policies/policies.json

# Signet par defaut (barre d'outils), SUPPRIMABLE par l'utilisateur : via
# distribution.ini (et NON la policy Bookmarks qui verrouille). Cree a la creation
# du profil — profil neuf a chaque session ephemere. Pointe sur le homepage.
# Ajouter d'autres signets : item.2, item.3, ...
cat > /usr/lib/firefox-esr/distribution/distribution.ini <<DISTEOF
[Global]
id=pomeguac-bastion
version=1.0
about=Pomeguac Bastion

[BookmarksToolbar]
item.1.title=Intranet
item.1.link=${HOMEPAGE}
DISTEOF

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
# les lire/ecrire. Firefox y accede via ses dialogues fichier.

# Traces d'anciens montages : xrdp/chansrv monte un FUSE ~/thinclient_drives
# (redirection rdpdr) qui, ici, reste VIDE et inutile (on passe par le bind-mount).
# Il apparait comme un faux emplacement dans les dialogues fichier -> on le DESACTIVE.
if grep -q '^\[Chansrv\]' /etc/xrdp/sesman.ini; then
  sed -i 's/^#\?[[:space:]]*EnableFuseMount[[:space:]]*=.*/EnableFuseMount=false/' /etc/xrdp/sesman.ini
  grep -q '^EnableFuseMount=false' /etc/xrdp/sesman.ini \
    || sed -i '/^\[Chansrv\]/a EnableFuseMount=false' /etc/xrdp/sesman.ini
fi

# Emplacement clair du partage : alias "Partage de l'utilisateur" -> /home/kiosk/Drive
# dans le selecteur de fichiers GTK (Firefox). Profil neuf a chaque session ephemere.
# NB: on NE chown PAS /home/kiosk/Drive (bind-mount de l'hote, deja uid 64200) ;
# seulement la config GTK.
mkdir -p /home/kiosk/Drive /home/kiosk/.config/gtk-3.0
printf "file:///home/kiosk/Drive Partage de l'utilisateur\n" \
  > /home/kiosk/.config/gtk-3.0/bookmarks
chown -R kiosk:kiosk /home/kiosk/.config

mkdir -p /var/run/xrdp
rm -f /var/run/xrdp/*.pid 2>/dev/null || true
[ -f /etc/xrdp/rsakeys.ini ] || xrdp-keygen xrdp auto || true
xrdp-sesman
exec xrdp --nodaemon
