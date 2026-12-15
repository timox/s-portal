# Serveur ICAP de Fichiers (Drive) : c-icap et son module virus_scan, paquets
# Debian. Aucune base de signatures ici : l'analyse est déléguée au clamd du
# conteneur clamav/clamav officiel (clamd_mod, socket Unix partagé).
#
# clamd_mod transmet à clamd le CHEMIN du fichier reçu, pas son contenu : le
# répertoire temporaire (/scan) est partagé entre les deux conteneurs, et
# c-icap tourne sous l'uid/gid de l'utilisateur clamav de l'image officielle
# (100:101), pour que clamd puisse lire ce qu'il dépose. Le paquet crée déjà
# l'utilisateur c-icap en uid 100 et le groupe c-icap en gid 101 : il suffit
# d'en faire son groupe principal.
#
# La configuration (c-icap.conf) est rendue par le rôle pomeguac_drive et
# montée en lecture seule.
FROM debian:trixie-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends c-icap libc-icap-mod-virus-scan \
 && rm -rf /var/lib/apt/lists/* \
 && usermod -g c-icap c-icap \
 && test "$(id -u c-icap):$(id -g c-icap)" = "100:101" \
 && mkdir -p /scan /run/c-icap /var/log/c-icap \
 && chown c-icap:c-icap /scan /run/c-icap /var/log/c-icap

USER 100:101
EXPOSE 1344
# -N : premier plan ; -D : journal sur la sortie standard.
ENTRYPOINT ["/usr/bin/c-icap", "-N", "-D", "-d", "1", "-f", "/etc/c-icap/c-icap.conf"]
