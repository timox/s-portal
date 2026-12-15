#!/bin/sh
# Session kiosque, lancee par xpra (--start) sur le display virtuel deja actif.

export LANG=fr_FR.UTF-8
export LC_ALL=fr_FR.UTF-8
export LANGUAGE=fr_FR:fr
URL=$(cat /etc/kiosk-url 2>/dev/null || echo http://intranet.example.lan/)

xset -dpms     2>/dev/null || true
xset s off     2>/dev/null || true
xset s noblank 2>/dev/null || true

# WM kiosque minimal : sans barre de titre, sans compositeur (aucun GL decoratif).
matchbox-window-manager -use_titlebar no &

SANDBOX_FLAGS=""
[ "$(cat /etc/kiosk-no-sandbox 2>/dev/null)" = "1" ] && SANDBOX_FLAGS="--no-sandbox --no-zygote"

# Boucle de resilience : un crash Chrome (page lourde, WebGL, etc.) relance
# juste le navigateur -- le serveur xpra, lui, reste vivant (pas de
# --exit-with-children ici, contrairement au 1er essai Firefox qui faisait
# tomber toute la session au moindre crash de l'enfant).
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
