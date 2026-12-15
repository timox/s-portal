FROM debian:bookworm-slim
ENV DEBIAN_FRONTEND=noninteractive
# Locale francaise (Firefox FR + session)
ENV LANG=fr_FR.UTF-8 LANGUAGE=fr_FR:fr LC_ALL=fr_FR.UTF-8
RUN apt-get update && apt-get install -y --no-install-recommends \
      xrdp xorgxrdp openbox firefox-esr firefox-esr-l10n-fr \
      dbus dbus-x11 wmctrl xdotool ca-certificates tini procps \
      locales \
 && sed -i 's/^# *\(fr_FR.UTF-8\)/\1/' /etc/locale.gen && locale-gen \
 && adduser --disabled-password --gecos "" --uid 64200 kiosk \
 && echo "kiosk:kiosk" | chpasswd \
 && adduser xrdp ssl-cert \
 && rm -rf /var/lib/apt/lists/*
# Policies Firefox générées au runtime depuis KIOSK_HOMEPAGE / KIOSK_ALLOWED_DOMAINS
# (pas de bake-in au build — contenu spécifique à l'environnement)
RUN mkdir -p /usr/lib/firefox-esr/distribution /etc/firefox-esr/policies
COPY launch-browser.sh /usr/local/bin/launch-browser.sh
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /usr/local/bin/launch-browser.sh /entrypoint.sh
EXPOSE 3389
ENTRYPOINT ["/usr/bin/tini","--","/entrypoint.sh"]
