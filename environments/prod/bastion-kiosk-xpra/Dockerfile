FROM debian:bookworm-slim
ENV DEBIAN_FRONTEND=noninteractive
ENV LANG=fr_FR.UTF-8 LANGUAGE=fr_FR:fr LC_ALL=fr_FR.UTF-8

# Chrome officiel (PAS le paquet `chromium` Debian, qui SIGTRAP a l'init sur cet
# hote) : --disable-gpu sort reellement du pipeline 3D. Firefox/WebRender retombe
# sur SwiftShader (rendu logiciel 3D quand meme, plante sur un GL casse) --
# verifie sur bastion-kiosk-chromium (xrdp), meme constat ici.
RUN apt-get update && apt-get install -y --no-install-recommends \
      gnupg2 wget ca-certificates apt-transport-https \
 && wget -qO /usr/share/keyrings/xpra.asc https://xpra.org/xpra.asc \
 && echo "deb [signed-by=/usr/share/keyrings/xpra.asc] https://xpra.org/ bookworm main" \
      > /etc/apt/sources.list.d/xpra.list \
 && apt-get update && apt-get install -y --no-install-recommends \
      xpra xpra-x11 xpra-html5 xvfb \
      matchbox-window-manager x11-xserver-utils \
      dbus dbus-x11 xauth ca-certificates tini procps wget fonts-liberation \
      locales \
 && sed -i 's/^# *\(fr_FR.UTF-8\)/\1/' /etc/locale.gen && locale-gen \
 && wget -q https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -O /tmp/chrome.deb \
 && apt-get install -y --no-install-recommends /tmp/chrome.deb \
 && rm -f /tmp/chrome.deb \
 && adduser --disabled-password --gecos "" --uid 64201 kiosk \
 && rm -rf /var/lib/apt/lists/*

RUN mkdir -p /etc/opt/chrome/policies/managed
COPY launch-browser.sh /usr/local/bin/launch-browser.sh
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /usr/local/bin/launch-browser.sh /entrypoint.sh

EXPOSE 9877
ENTRYPOINT ["/usr/bin/tini","--","/entrypoint.sh"]
