#!/bin/sh
# Session kiosque (lancee par startwm.sh via dbus-run-session, apres le Xorg xorgxrdp).

# Locale FR GARANTIE dans la session xrdp : les ENV du conteneur ne sont pas
# toujours herites par la session xrdp-sesman -> on les repose ici, sinon Chrome
# retombe sur en-US (UI ET Accept-Language envoye aux sites).
export LANG=fr_FR.UTF-8
export LC_ALL=fr_FR.UTF-8
export LANGUAGE=fr_FR:fr
URL=$(cat /etc/kiosk-url 2>/dev/null || echo http://intranet.example.lan/)

# Couper economiseur / mise en veille ecran (evite blank + re-render CPU).
xset -dpms     2>/dev/null || true
xset s off     2>/dev/null || true
xset s noblank 2>/dev/null || true

# WM kiosque minimal : sans barre de titre, sans compositeur (aucun GL decoratif).
matchbox-window-manager -use_titlebar no &

# Sandbox Chrome ACTIF par defaut. --no-sandbox seulement si l'entrypoint l'a
# demande (fichier /etc/kiosk-no-sandbox=1). Sandbox actif => on garde le zygote
# (c'est lui qui porte le sandbox) ; --no-zygote uniquement en mode --no-sandbox.
SANDBOX_FLAGS=""
[ "$(cat /etc/kiosk-no-sandbox 2>/dev/null)" = "1" ] && SANDBOX_FLAGS="--no-sandbox --no-zygote"
#
# Boucle de resilience : relance l'app si crash, sans jamais exposer de shell.
# --disable-gpu = coupe SwiftShader/GL, repasse en rasterisation 2D CPU (flag central
# du sujet GPU-less). --disable-dev-shm-usage : /dev/shm petit en conteneur.
while true; do
  google-chrome-stable \
    --start-maximized \
    --disable-gpu \
    $SANDBOX_FLAGS \
    --lang=fr \
    --accept-lang=fr-FR,fr \
    --no-first-run \
    --no-default-browser-check \
    --disable-session-crashed-bubble \
    --disable-infobars \
    --disable-dev-shm-usage \
    --user-data-dir=/home/kiosk/.config/google-chrome \
    "$URL"
  sleep 2
done
