FROM debian:bookworm-slim
ENV DEBIAN_FRONTEND=noninteractive
# Locale francaise (Chromium FR + session)
ENV LANG=fr_FR.UTF-8 LANGUAGE=fr_FR:fr LC_ALL=fr_FR.UTF-8
# Backend Xorg/xorgxrdp (PAS Xvnc) = rendu software en RAM, sans /dev/dri.
# WM = matchbox (kiosque, sans barre de titre, sans compositeur). Navigateur =
# Google Chrome car --disable-gpu sort reellement du pipeline 3D (Firefox/WebRender
# retombe sur SwiftShader). IMPORTANT : on N'utilise PAS le paquet `chromium` de
# Debian (150.0.7871.46) qui SIGTRAP a l'init sur cet hote (bug packaging) ; le
# build officiel Google fonctionne (verifie sur .86).
RUN apt-get update && apt-get install -y --no-install-recommends \
      xrdp xorgxrdp xserver-xorg-core \
      matchbox-window-manager x11-xserver-utils \
      dbus dbus-x11 ca-certificates tini procps wget fonts-liberation \
      locales \
 && sed -i 's/^# *\(fr_FR.UTF-8\)/\1/' /etc/locale.gen && locale-gen \
 && wget -q https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -O /tmp/chrome.deb \
 && apt-get install -y --no-install-recommends /tmp/chrome.deb \
 && rm -f /tmp/chrome.deb \
 && adduser --disabled-password --gecos "" --uid 64200 kiosk \
 && echo "kiosk:kiosk" | chpasswd \
 && adduser xrdp ssl-cert \
 && rm -rf /var/lib/apt/lists/*
# Policies Google Chrome generees au runtime depuis KIOSK_HOMEPAGE / KIOSK_ALLOWED_DOMAINS
# (pas de bake-in au build — contenu specifique a l'environnement).
RUN mkdir -p /etc/opt/chrome/policies/managed /etc/opt/chrome/policies/recommended
# Baisser la profondeur de couleur = moins d'encode RDP (levier CPU reel).
RUN sed -i 's/^max_bpp=.*/max_bpp=16/' /etc/xrdp/xrdp.ini || true
COPY launch-browser.sh /usr/local/bin/launch-browser.sh
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /usr/local/bin/launch-browser.sh /entrypoint.sh
EXPOSE 3389
ENTRYPOINT ["/usr/bin/tini","--","/entrypoint.sh"]
