#!/bin/sh
URL=$(cat /etc/kiosk-url 2>/dev/null || echo http://intranet.example.lan/)
openbox-session &
firefox-esr "$URL" &
# Attendre la fenêtre Firefox, la maximiser, puis basculer en plein écran (F11) :
# barre d'outils cachée (look sans menu) MAIS raccourcis conservés (Alt+<-, F5,
# F11 re-bascule). xdotool simule l'appui (Firefox n'a pas de flag CLI fullscreen).
for i in $(seq 1 60); do
  WID=$(xdotool search --onlyvisible --class firefox 2>/dev/null | head -1)
  if [ -n "$WID" ]; then
    wmctrl -ir "$WID" -b add,maximized_vert,maximized_horz 2>/dev/null || true
    xdotool windowactivate --sync "$WID" key --clearmodifiers F11 2>/dev/null || true
    break
  fi
  sleep 0.5
done
wait
