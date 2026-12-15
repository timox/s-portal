# =============================================================================
# Etherpad — édition collaborative de texte, OIDC natif (plugin officiel)
# =============================================================================
# Etherpad-lite n'installe des plugins que par pnpm workspace : les paquets
# npm ep_* doivent vivre sous local_plugins/<nom>/ ET etre enregistres par
# bin/installLocalPlugins.sh (script livre par l'image, PAS un mecanisme
# invente ici). Verifie par build + boot local le 19/09/2026 :
#   - ETHERPAD_PLUGINS (argument documente par Etherpad) est un ARG du
#     Dockerfile AMONT, utilise seulement si on construit etherpad-lite
#     depuis les sources. Inutilisable en FROM sur l'image publiee.
#   - local_plugins/ + installLocalPlugins.sh fonctionne sur l'image publiee
#     et produit exactement le meme resultat (le loader de plugins d'Etherpad
#     scanne les paquets ep_* installes, qu'ils viennent du registre ou d'un
#     lien de workspace local).
#
# ep_openid_connect : plugin OFFICIEL (github.com/ether/ep_openid_connect,
# mainteneurs de l'organisation ether elle-meme), pas un fork tiers — c'est
# le plugin que la documentation Docker d'Etherpad recommande explicitement
# pour l'auth OIDC (docs.etherpad.org/docker.html).
# ep_user_displayname : companion officiel, affiche le displayname pose par
# ep_openid_connect (claim OIDC) comme nom d'auteur dans les pads — sans lui
# le displayname est calcule mais jamais utilise par l'UI.
#
# ep_padlist2 : plugin officiel (org `ether`, memes mainteneurs que le coeur),
# liste tous les pads existants — retrouver un bloc-notes sans en connaitre le
# nom exact. Verifie par build + boot local le 24/09/2026 sur Etherpad 3.3.5 :
# boot propre (~5s), "Etherpad is running", HTTP 200.
#
# ep_mypads (Framasoft, groupes de pads prives) ECARTE : teste build+boot le
# meme jour, npm 2.0.1 se bloque au demarrage sur Etherpad 3.x (jamais
# "Etherpad is running", HTTP inaccessible). Confirme en amont : la branche
# `development` du depot (framagit.org/framasoft/Etherpad/ep_mypads) porte un
# commit explicite "Prevent installing on Etherpad 3" — incompatibilite
# assumee par les mainteneurs, pas un bug a contourner.
# =============================================================================
FROM etherpad/etherpad:3.3.6

USER root
WORKDIR /opt/etherpad-lite

ARG EP_OPENID_CONNECT_VERSION=3.0.42
ARG EP_USER_DISPLAYNAME_VERSION=1.0.51
ARG EP_PADLIST2_VERSION=2.1.92

RUN set -eu; \
    mkdir -p local_plugins/ep_openid_connect local_plugins/ep_user_displayname local_plugins/ep_padlist2; \
    wget -qO- "https://registry.npmjs.org/ep_openid_connect/-/ep_openid_connect-${EP_OPENID_CONNECT_VERSION}.tgz" \
        | tar xz -C local_plugins/ep_openid_connect --strip-components=1; \
    wget -qO- "https://registry.npmjs.org/ep_user_displayname/-/ep_user_displayname-${EP_USER_DISPLAYNAME_VERSION}.tgz" \
        | tar xz -C local_plugins/ep_user_displayname --strip-components=1; \
    wget -qO- "https://registry.npmjs.org/ep_padlist2/-/ep_padlist2-${EP_PADLIST2_VERSION}.tgz" \
        | tar xz -C local_plugins/ep_padlist2 --strip-components=1

# NODE_ENV=production (heritee de l'image de base) fait passer --prod a
# installLocalPlugins.sh ; cette version de pnpm (livree dans l'image) refuse
# --prod combine a `install -w` ("unexpected argument '--prod'"). Neutralise
# pour ce seul RUN — bug amont, pas une option a nous.
RUN NODE_ENV= ETHERPAD_LOCAL_PLUGINS="ep_openid_connect ep_user_displayname ep_padlist2" \
    bin/installLocalPlugins.sh

USER etherpad

# settings.json est RENDU PAR ANSIBLE et monte au deploiement (secret OIDC,
# issuer, hostname) : le figer ici obligerait a reconstruire l'image pour
# changer une valeur d'inventaire.
