# pomeguac_etherpad

Déploie [Etherpad](https://etherpad.org/) (édition collaborative de texte
temps réel) via docker compose v2, avec le plugin officiel
[`ep_openid_connect`](https://github.com/ether/ep_openid_connect) pour
l'authentification OIDC native contre le Keycloak du portail, et
[`ep_padlist2`](https://github.com/ether/ep_padlist2) (officiel, org `ether`)
pour retrouver un pad sans connaître son nom exact.

**Plugins évalués et écartés** (notepads de groupe — besoin non couvert à ce
jour) : `ep_mypads` (Framasoft) testé build+boot le 24/09/2026, échec au
démarrage sur Etherpad 3.x — confirmé en amont par un commit explicite
« Prevent installing on Etherpad 3 » sur la branche `development` du dépôt ;
`ep_user_pads` non publié sur npm, pas maintenu ; `ep_maadix` boot correctement
mais exige une base **MySQL** dédiée (le projet n'a que Postgres) — écarté
faute de besoin prioritaire, pas d'obstacle technique si le besoin revient.

## Pourquoi ce montage

- **Plugin officiel, pas un fork tiers** — `ep_openid_connect` est maintenu
  par l'organisation `ether` elle-même et explicitement recommandé par la
  documentation Docker d'Etherpad pour l'auth OIDC.
- **`ETHERPAD_PLUGINS` est un ARG du Dockerfile AMONT** — utilisable
  seulement en construisant etherpad-lite depuis les sources, pas en
  `FROM etherpad/etherpad:x` + build-arg. Le Dockerfile de ce rôle installe
  donc le plugin via `local_plugins/` + `bin/installLocalPlugins.sh` (script
  livré par l'image officielle), vérifié par build + démarrage local le
  19/09/2026.
- **OIDC natif, pas oauth2-proxy** — comme LinShare/Guacamole/Vaultwarden/
  Pingvin : HAProxy bypasse l'auth-request pour l'hostname d'Etherpad
  (`haproxy_extra_backends`, `oidc_native: true`), Keycloak authentifie
  directement.
- **DirtyDB embarquée** — pas de service de base de données séparé, même
  choix que Pingvin Share. Étherpad lui-même déconseille DirtyDB en
  production (avertissement au démarrage) ; à revoir vers Postgres si la
  durabilité du contenu des pads devient critique.

## Le claim "roles" — limitation du plugin, pas un choix

`ep_openid_connect` lit un `role` dans `user_properties` en vérifiant un
claim **nommé `roles`** — nom figé par le plugin, pas configurable pour lire
`groups` à la place. Le rôle `pomeguac_keycloak` ajoute donc un protocol
mapper **dédié au client `etherpad`** (Group Membership, Token Claim
Name=`roles`) qui projette les MÊMES groupes AD sous ce nom supplémentaire —
ce n'est pas un filtrage ni un remplacement du claim `groups` standard
(cf. `feedback_jwt_groups_keep_all`), juste une deuxième vue dessus pour ce
seul client.

Dans `settings.json.j2`, `is_admin` est mappé sur `GG-ADMIN-ETHERPAD`
(décision opérateur du 19/09/2026 — groupe dédié, pas le générique
`GG-ADMIN-PORTAIL`, venu de l'AD). L'accès à l'édition reste
sur le groupe générique `GG-USER-PORTAIL` (`pomeguac_access_matrix.etherpad`)
— seuls les droits d'administration Etherpad sont resserrés, pas l'accès.

## API d'Etherpad relayée par l'agent (pas un angle mort)

Etherpad expose sa propre API HTTP de gestion des pads (`/api/1/listAllPads`,
`createPad`, `getText`...). Comme privacyIDEA, elle est relayée par l'agent
unifié pour rester joignable depuis le cœur — jamais en direct :
`/api/applications/etherpad/api/1/<méthode>` → api-v2 → agent de la VM
satellite (`network_mode: host`, `127.0.0.1:{{ pomeguac_etherpad_port }}`) →
Etherpad. Câblage dans `group_vars/pomeguac_etherpad.yml`
(`pomeguac_host_agent_app_proxy`).

**Particularité** : l'API Etherpad s'authentifie par un paramètre de requête
`apikey=`, pas par un en-tête — ça transite tel quel à travers l'agent, mais
l'appelant doit connaître la clé et la poser lui-même dans l'URL.

**Fait (commit `69af218d`, 21/09/2026)** : la VM est déclarée dans
`pomeguac_api_v2_agents` (`group_vars/all/main.yml`) sous la clé `etherpad`
(`http://10.0.1.87:9099`) — c'est cet id, pas un nom de VM, qui sert de clé dans `REGISTRY.get(app_id)`
(`environments/prod/api-v2/api_v2.py`).

**Deux bugs trouvés et corrigés le 19/09/2026 en vérifiant ce mécanisme bout
en bout pour de vrai sur privacyIDEA (premier consommateur réel)** :
1. `pomeguac_api_v2_agents` n'avait de clé que pour les VMs (`openbao`,
   `guacamole`...), jamais pour `privacyidea` elle-même — `REGISTRY.get(app_id)`
   ne matchait donc jamais. Corrigé : clé `privacyidea` ajoutée, même agent
   que `openbao` (même VM).
2. `agent.py` préfixait `target + '/api/' + sub` **en dur** — marche pour
   Etherpad (`/api/1/...`) mais casse silencieusement toute app SANS préfixe
   `/api`, comme privacyIDEA (`/system/...`, `/auth`). Corrigé : l'agent ne
   rajoute plus rien, `pomeguac_host_agent_app_proxy` porte désormais le
   préfixe complet — d'où le `.../api` en fin de valeur ci-dessus, absent de
   la déclaration privacyIDEA qui n'en a pas besoin.

Les deux corrections sont dans `environments/prod/agent/agent.py` et
`ansible/inventory/group_vars/all/main.yml` — hors périmètre de ce rôle,
signalées ici parce que trouvées en câblant Etherpad.

## Variables clés

| Variable | Défaut | Rôle |
|---|---|---|
| `pomeguac_deploy_etherpad` | — (main.yml) | Active le rôle |
| `pomeguac_etherpad_hostname` | `""` | Hostname public (route HAProxy) — **à déclarer côté Kemp** |
| `pomeguac_etherpad_oidc_client_id` | `etherpad` | Client OIDC Keycloak |
| `pomeguac_etherpad_oidc_client_secret` | — | Engendré et persisté dans `secrets.yml` par `configure-keycloak.yml` (mécanique générique `secret_var_name`, pas de code dédié ici) |
| `pomeguac_etherpad_data_dir` | `/data/etherpad` | DirtyDB + `settings.json` rendu |
| `pomeguac_etherpad_version` | `3.3.6` | Version épinglée de l'image amont — 24/09/2026, correctif sécurité OIDC amont |

## Déploiement

```bash
# 1. Inventaire : groupe pomeguac_etherpad (hosts.yml, colocalisé sur
#    portal-sat2.example.lan .87 depuis le commit 69af218d) + hostname côté Kemp.
# 2. Client OIDC + groupe(s) Keycloak :
ansible-playbook ansible/configure-keycloak.yml
# 3. Service :
ansible-playbook ansible/deploy-etherpad.yml
# 4. HAProxy (nouvelle route) :
ansible-playbook ansible/deploy-core.yml --tags haproxy
```

## Pièges connus

- **Bind-mount de fichier** : `settings.json` est monté en fichier unique.
  `tasks/deploy.yml` force un `recreate: always` quand son contenu change
  (sinon le conteneur garde l'ancien inode — incident déjà vécu sur
  HAProxy/FreeRADIUS).
- **`NODE_ENV=production` casse `installLocalPlugins.sh`** — cette version
  de `pnpm` refuse `--prod` combiné à `install -w`. Neutralisé dans le
  Dockerfile pour la seule étape d'installation des plugins.
- **UID du conteneur** : `etherpad` tourne en `5001:0`, pas `1001:1001`
  (vérifié par `docker run --rm etherpad/etherpad:3.3.6 id`, pas supposé —
  inchangé depuis 3.3.5).
