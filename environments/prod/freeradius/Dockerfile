# =============================================================================
# FreeRADIUS + plugin privacyIDEA
# =============================================================================
# privacyIDEA n'est PAS un serveur RADIUS : il valide en HTTP sur
# /validate/check. Pour que NPS (passerelle RDS) et le FortiGate (VPN) puissent
# lui parler, il faut un FreeRADIUS devant, avec le module perl officiel.
# Conception : docs/05-securite/MFA-RADIUS-NPS-CONCEPTION.md
#
# POURQUOI CETTE BASE ET PAS L'ALPINE. Verifie le 24/08/2026 sur .84 :
#   freeradius/freeradius-server:3.2.10-alpine  -> rlm_perl ABSENT, perl absent
#   freeradius/freeradius-server:3.2.10 (Ubuntu) -> rlm_perl.so present, perl 5.34
# Le module privacyIDEA est un rlm_perl : sans lui, rien ne fonctionne.
#
# POURQUOI rlm_perl ET PAS rlm_rest. La documentation privacyIDEA est explicite :
# rlm_rest existe mais ne gere NI le defi/reponse NI le mappage d'attributs.
# Sans defi/reponse, pas de MFA.
#
# Le plugin est recupere a un COMMIT EPINGLE, pas sur une branche : le depot
# amont bouge lentement (derniers changements fonctionnels 04/12/2025) mais il
# bouge, et une image doit etre reproductible.
# =============================================================================
FROM freeradius/freeradius-server:3.2.10

ARG PRIVACYIDEA_RADIUS_COMMIT=d4c789fcc1ba14396d8c7e436f66cb0d1962295e

# Dependances perl du module, telles que declarees par le cpanfile amont :
# LWP, Config::IniFiles, Data::Dump, Try::Tiny, JSON, Time::HiRes, URI::Encode.
# Prises dans les paquets Debian plutot qu'au CPAN : versions suivies par la
# distribution, et pas de compilation dans l'image.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl \
      libwww-perl liblwp-protocol-https-perl \
      libconfig-inifiles-perl libdata-dump-perl libtry-tiny-perl \
      libjson-perl liburi-encode-perl \
 && rm -rf /var/lib/apt/lists/*

# CHEMIN DE CONFIGURATION : /etc/freeradius/, PAS /etc/freeradius/3.0/. Verifie
# par build local le 16/09/2026 : cette image officielle installe raddb a plat
# sous /etc/freeradius (le suffixe "3.0" est une convention du paquet .deb
# Debian/Ubuntu, absente de cette image amont). /etc/raddb y est un symlink.
# Le prefixe 3.0/ utilise dans une version precedente de ce fichier n'a jamais
# ecrit au bon endroit — non detecte faute de build local a l'epoque.

# Le module et sa configuration, au commit epingle.
RUN set -eu; \
    base="https://raw.githubusercontent.com/privacyidea/FreeRADIUS/${PRIVACYIDEA_RADIUS_COMMIT}"; \
    mkdir -p /usr/share/privacyidea/freeradius; \
    curl -fsSL "$base/privacyidea_radius.pm" \
         -o /usr/share/privacyidea/freeradius/privacyidea_radius.pm; \
    curl -fsSL "$base/dictionary.netknights" \
         -o /etc/freeradius/dictionary.netknights; \
    curl -fsSL "$base/config/freeradius3/mods-perl-privacyidea" \
         -o /etc/freeradius/mods-available/privacyidea; \
    ln -sf ../mods-available/privacyidea /etc/freeradius/mods-enabled/privacyidea

# CABLAGE DU SITE — sans lui, le module est CHARGE mais jamais INVOQUE. La
# documentation du plugin (privacyidea_radius.pm, section CONFIGURATION) donne
# trois etapes ; charger le module (ci-dessus) n'en couvre qu'une. Il en manque
# deux, absentes de la recette amont pour ce depot (elle documente un layout
# FreeRADIUS 2.x a fichier plat sous /etc/freeradius/, ce que cette image
# amont utilise justement, sans le suffixe de version) :
#
# 1. DEFAULT Auth-Type := perl dans le fichier utilisateurs (l'instance perl
#    est nommee "perl-privacyidea" dans mods-available/privacyidea, mais la
#    VALEUR d'Auth-Type est un identifiant libre choisi ici : "perl", assorti
#    au bloc authenticate{} pose au point 2).
# 2. Un bloc Auth-Type perl { perl-privacyidea } dans authenticate{} du site
#    "default" (sites-available/default, symlinke par defaut dans
#    sites-enabled/) : c'est ce qui route les requetes marquees Auth-Type=perl
#    vers l'instance du module.
# 3. Le dictionnaire NetKnights inclus (privacyIDEA-Serial dans la reponse) :
#    sans le $INCLUDE, l'attribut est inconnu et le module leve une erreur des
#    qu'il tente de le positionner.
#
# Insertion par sed sur un fichier a COMMIT/VERSION EPINGLEE (FROM fige plus
# haut) : l'ancre "authenticate {" est stable pour cette version precise.
RUN set -eu; \
    echo 'DEFAULT Auth-Type := perl' | cat - /etc/freeradius/mods-config/files/authorize \
        > /tmp/authorize.neuf; \
    mv /tmp/authorize.neuf /etc/freeradius/mods-config/files/authorize; \
    chmod 0644 /etc/freeradius/mods-config/files/authorize; \
    sed -i '/^authenticate {$/a \\tAuth-Type perl {\n\t\tperl-privacyidea\n\t}\n' \
        /etc/freeradius/sites-available/default; \
    grep -q '^authenticate {$' /etc/freeradius/sites-available/default; \
    grep -q 'perl-privacyidea' /etc/freeradius/sites-available/default; \
    echo '$INCLUDE dictionary.netknights' >> /etc/freeradius/dictionary

# THREAD POOL A 1 — rlm_perl embarque UN SEUL interpreteur Perl persistant,
# partage par tous les threads worker (commentaire du module amont,
# mods-available/perl : "Persistent, embedded Perl interpreter"). Avec le
# thread pool par defaut (start_servers=5, max_servers=32), deux requetes
# concurrentes suffisent a faire entrer deux threads dans le meme
# interpreteur en meme temps : 4 segfaults de radiusd observes sur .84 en 2
# jours (17-18/09/2026, meme signature noyau `ip == addr`), tous pendant des
# rafales de requetes rapprochees (tests Kemp ESP). Serialiser a 1 thread
# supprime la concurrence a la source ; le volume RADIUS de ce PoC (MFA hors
# du web) ne justifie pas un pool plus large.
# [[:blank:]] plutot que \t : sur cette image, l'echappement \t de sed/grep
# ne matche pas la tabulation reelle du fichier (verifie par build local
# 19/09/2026 — sed applique le remplacement mais le grep -q de controle
# echouait systematiquement avec \t).
RUN set -eu; \
    sed -i \
        -e 's/^[[:blank:]]\+start_servers = 5$/\tstart_servers = 1/' \
        -e 's/^[[:blank:]]\+max_servers = 32$/\tmax_servers = 1/' \
        -e 's/^[[:blank:]]\+min_spare_servers = 3$/\tmin_spare_servers = 1/' \
        -e 's/^[[:blank:]]\+max_spare_servers = 10$/\tmax_spare_servers = 1/' \
        /etc/freeradius/radiusd.conf; \
    grep -qE '^[[:blank:]]+start_servers = 1$' /etc/freeradius/radiusd.conf; \
    grep -qE '^[[:blank:]]+max_servers = 1$' /etc/freeradius/radiusd.conf; \
    grep -qE '^[[:blank:]]+min_spare_servers = 1$' /etc/freeradius/radiusd.conf; \
    grep -qE '^[[:blank:]]+max_spare_servers = 1$' /etc/freeradius/radiusd.conf

# rlm_perl.ini est RENDU PAR ANSIBLE et monte au deploiement : il porte l'URL de
# privacyIDEA et le controle du certificat. Le figer ici obligerait a
# reconstruire l'image pour changer une adresse.
