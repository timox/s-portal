# pomeguac_intranet_proxy — proxysites (intranet, PharmSap, CRPlus)

Rôle du cœur (`10.0.1.85`) qui rend les vhosts nginx et déploie, par profils
compose, jusqu'à trois conteneurs OpenResty issus de la **même image**
`ghcr.io/<owner>/pomeguac/intranet-proxy:${POMEGUAC_IMAGE_TAG}` : `intranet-proxy`,
`pharmsap-proxy`, `crplus-proxy`. Chacun expose un site interne HTTP sous le
portail, derrière l'authentification oauth2-proxy de HAProxy. État au 24/09/2026,
établi depuis le rôle, `deploy-intranet-proxy.yml`, `environments/prod/intranet-proxy/`
et l'inventaire.

> **Le proxysite intranet est désactivé** : `pomeguac_deploy_intranet_proxy: false`
> (`group_vars/all/main.yml:1191`), avec la consigne « NE PAS RALLUMER SANS
> DÉCISION EXPLICITE ». L'intranet s'atteint par le **navigateur confiné**
> (tuile `id: intranet`, `category: bastion`, rôle
> [`pomeguac_bastion`](../pomeguac_bastion/README.md)). Le profil `intranet`
> n'est donc pas activé et `remove_orphans: true` retire le conteneur s'il existait.
>
> Les deux proxysites **actifs**, PharmSap et CRPlus (`pomeguac_deploy_pharmsap:
> true`, `pomeguac_deploy_crplus: true`), sont documentés côté HAProxy dans
> `environments/prod/docs/04-modules/haproxy/PROXYSITES.md`. Ce README ne
> décrit que ce que le rôle en fait.

## Ce que fait le rôle

| Étape | Fichier | Détail |
|---|---|---|
| Profils | `tasks/main.yml` | `pomeguac_intranet_proxy_profiles` = `['intranet' si pomeguac_deploy_intranet_proxy] + ['pharmsap' si pomeguac_deploy_pharmsap] + ['crplus' si pomeguac_deploy_crplus]` ; liste vide ⇒ message et rien d'autre |
| Rendu | `tasks/config.yml` | `nginx.conf.j2` → `nginx.conf` (intranet, si flag), `nginx-pharmsap.conf.j2` (si flag), `nginx-crplus.conf.j2` (si flag), `nginx-main.conf.j2` → `nginx-main.conf` (toujours) ; dans `environments/prod/intranet-proxy/` sur la cible ; `notify: restart intranet proxy` |
| Dossiers | `tasks/deploy.yml` | `/data/logs/{intranet-proxy,pharmsap-proxy,crplus-proxy}` ; `lua/` et présence de `lua/rdp-intercept.lua` (échec explicite s'il manque) seulement pour intranet |
| Compose | `tasks/deploy.yml` | `docker_compose_v2` `project_name: intranet-proxy`, `env_files: environments/prod/.env`, `profiles` = liste ci-dessus, `remove_orphans: true`, `pull: missing`, `build: never` |
| Handler | `handlers/main.yml` | `state: restarted` sur les profils actifs (défaut `['intranet','pharmsap']` si la variable manque) |
| Retrait | `tasks/remove.yml` | `state: absent` du projet ; inclus par aucun playbook (`manage.yml` a son propre tag `intranet_proxy`) |

Aucun build sur la VM : l'image est produite par la CI (`.github/workflows/release.yml`)
et le tag vient de `POMEGUAC_IMAGE_TAG` = `pomeguac_release_version` dans le `.env`.
`deploy-intranet-proxy.yml` inclut `pomeguac_config` pour cette raison : sans re-rendu
du `.env`, le compose repartait sur un ancien tag (commentaire du playbook).

## Les trois conteneurs (`environments/prod/intranet-proxy/docker-compose.yml`)

| Conteneur | Profil | Flag | vhost rendu | Montages particuliers | Route HAProxy (`haproxy.cfg.j2`) |
|---|---|---|---|---|---|
| `intranet-proxy` | `intranet` | `pomeguac_deploy_intranet_proxy` (**false**) | `nginx.conf` | `./lua:/etc/nginx/lua:ro`, cache `/data/intranet-proxy/cache`, env `INTRANET_PROXY_SHARED_SECRET` (obligatoire) | `path_beg /intranet` sur `host_portal`, **strip** `/intranet` → `/`, backend `bk_intranet` ; deny 403 hors `pomeguac_intranet_access_groups` (`[GG-USER-PORTAIL]`) |
| `pharmsap-proxy` | `pharmsap` | `pomeguac_deploy_pharmsap` (**true**) | `nginx-pharmsap.conf` | aucun (pass-through) | `path_beg /PharmSapWeb /PHARMSAPWEB_WEB`, **sans strip**, backend `bk_pharmsap` → `pharmsap-proxy:80` ; 403 hors `pomeguac_pharmsap_access_groups` (`[GG-USER-PORTAIL-PHARMSAP]`) |
| `crplus-proxy` | `crplus` | `pomeguac_deploy_crplus` (**true**) | `nginx-crplus.conf` | aucun | `path_beg` sur `pomeguac_crplus_path_prefixes` (`["/CR_EAU_WEB"]`), sans strip, backend `bk_crplus` → `crplus-proxy:80` ; `pomeguac_crplus_access_groups: []` |

Tous sur `pomeguac-net`, journaux dans `/data/logs/<conteneur>` (`nginx-main.conf`).

## Le vhost intranet (`templates/nginx.conf.j2`) — service désactivé

- `upstream intranet_backend` = `pomeguac_intranet_proxy_backend_host:port`
  (`intranet.example.lan:80`) ; cache proxy des statiques 12 h ; `Accept-Encoding` vidé.
- `proxy_redirect` et `sub_filter` réécrivent `http(s)://intranet.example.lan` et les
  `pomeguac_intranet_proxy_extra_aliases` (`[]`) vers
  `https://{{ pomeguac_intranet_proxy_public_hostname }}` =
  `portail.example.com/intranet` (sous-chemin du portail depuis le 18/05/2026 ;
  `pomeguac_intranet_hostname: intranet-proxy.example.com` n'est plus routé).
- **Interception `.rdp` (`lua/rdp-intercept.lua`)** — ce que fait réellement le code :
  1. `header_filter_by_lua_block` : si `Content-Type` est `application/x-rdp` ou
     `application/rdp`, ou si `Content-Disposition` contient `.rdp`, marque la réponse.
  2. `body_filter_by_lua_block` : accumule le corps ; à la fin, l'écrit dans
     `error.log` (niveau WARN, contenu complet) et planifie `ngx.timer.at(0, …)`.
  3. En tâche de fond : `POST http://credentials-api:5000/api/applications/guacamole-web/connections/actions/import`
     `{rdp_content, source_uri, triggered_by = X-Forwarded-User}`, en-tête
     `X-Intranet-Proxy-Secret` = `INTRANET_PROXY_SHARED_SECRET`.
  4. **La réponse n'est pas modifiée** : le navigateur reçoit le `.rdp` tel quel.
     Il n'y a ni redirection vers Guacamole ni blocage ; une erreur de l'API ne se
     voit que dans `error.log`.

Ce qui suit est **non vérifié depuis le dépôt** (dépend de `credentials-api`) :
le traitement de l'import côté API et le groupe de connexions créé.

## Variables

| Variable | Défaut | Inventaire (`all/main.yml`) | Usage |
|---|---|---|---|
| `pomeguac_deploy_intranet_proxy` | — | `false` (l. 1191) | profil `intranet` |
| `pomeguac_deploy_pharmsap` / `pomeguac_deploy_crplus` | — (`default(false)`) | `true` / `true` (l. 1218, 1226) | profils `pharmsap` / `crplus` |
| `pomeguac_intranet_proxy_compose_dir` | `{{ pomeguac_project_dir }}/environments/prod/intranet-proxy` | — | `project_src` |
| `pomeguac_intranet_proxy_env_file` | `{{ pomeguac_project_dir }}/environments/prod/.env` | — | `env_files` |
| `pomeguac_intranet_proxy_backend_host` / `_port` | `{{ pomeguac_intranet_backend_host }}` / `{{ pomeguac_intranet_backend_port \| default(80) }}` | `intranet.example.lan` / `80` (l. 1193-1194) | upstream intranet |
| `pomeguac_intranet_proxy_public_hostname` | `{{ pomeguac_intranet_hostname }}` (`intranet-proxy.example.com`, l. 1089) | **surchargé** : `portail.example.com/intranet` (l. 1202) | `sub_filter` / `proxy_redirect` |
| `pomeguac_intranet_proxy_extra_aliases` | — | `[]` (l. 1204) | alias supplémentaires réécrits |
| `pomeguac_intranet_access_groups` | — | `[GG-USER-PORTAIL]` (l. 1208) | ACL HAProxy (pas le rôle) |
| `pomeguac_pharmsap_backend_host` / `_port` / `_public_hostname` / `_access_groups` | — | `example-pharmsap.example.lan` / `80` / `portail.example.com` / `[GG-USER-PORTAIL-PHARMSAP]` (l. 1219-1239) | vhost PharmSap et ACL HAProxy |
| `pomeguac_crplus_backend_host` / `_port` / `_public_hostname` / `_path_prefixes` / `_access_groups` | — | `example-crplus.example.lan` / `80` / `portail.example.com` / `["/CR_EAU_WEB"]` / `[]` (l. 1227-1235) | vhost CRPlus et route HAProxy |
| `pomeguac_intranet_proxy_shared_secret` | — | auto-généré dans `.generated_secrets` (`pomeguac_config/tasks/secrets.yml`) | `INTRANET_PROXY_SHARED_SECRET` du `.env` (`dot_env.j2:510`) |

## Déploiement

```bash
cd ansible
ansible-playbook deploy-intranet-proxy.yml                 # pomeguac_common + pomeguac_config (.env) + ce rôle
ansible-playbook deploy-intranet-proxy.yml --check --diff
ansible-playbook manage.yml --tags "restart,intranet_proxy"  # projet compose intranet-proxy (les 3 conteneurs)
ansible-playbook manage.yml --tags "logs,intranet_proxy"
# après changement d'un flag ou d'un préfixe (la route est rendue par HAProxy) :
ansible-playbook deploy-core.yml --tags haproxy
```

Tags du rôle dans le playbook : `intranet_proxy`, `deploy`.

## Pièges

| Constat | Preuve |
|---|---|
| Le handler `restart intranet proxy` retombe sur `['intranet','pharmsap']` si `pomeguac_intranet_proxy_profiles` n'est pas défini : hors du rôle, il redémarrerait un profil désactivé et oublierait `crplus` | `handlers/main.yml:6` |
| Le commentaire du compose dit « on build localement (pas d'image hébergée sur ghcr) » ; la ligne `image:` juste dessous et `build: never` disent le contraire | `docker-compose.yml:6-9`, `tasks/deploy.yml` |
| L'en-tête de `deploy-intranet-proxy.yml` annonce « sans régénérer le `.env` » puis inclut `pomeguac_config` (qui le re-rend) | `deploy-intranet-proxy.yml:6,40-45` |
| `pomeguac_intranet_url: https://example.com/intranetproxy/` (l. 1562) est rendu dans le `.env` (`INTRANET_URL`) alors que ni ce hostname ni `/intranetproxy` ne sont servis (la route est `/intranet` sur `portail.example.com`) | `all/main.yml:1562`, `dot_env.j2:468`, `haproxy.cfg.j2:256` |
| `pomeguac_pharmsap_listen_port: 81` (l. 1236) n'est lu par aucun template : `nginx-pharmsap.conf.j2` écoute sur `80` et `bk_pharmsap` vise `pharmsap-proxy:80` ; le commentaire `haproxy.cfg.j2:262` (« port 81 ») date du conteneur mutualisé | `grep -rn pomeguac_pharmsap_listen_port ansible/roles` (vide), `nginx-pharmsap.conf.j2:20`, `haproxy.cfg.j2:898` |
| Rallumer `intranet` exige la décision explicite notée dans l'inventaire ; le rôle, lui, le fera dès que le flag passe à `true` | `all/main.yml:1185-1191` |

## Sources

- `ansible/roles/pomeguac_intranet_proxy/{defaults/main.yml,tasks/main.yml,tasks/config.yml,tasks/deploy.yml,tasks/remove.yml,handlers/main.yml,templates/*.j2}`
- `ansible/deploy-intranet-proxy.yml`, `ansible/manage.yml`, `ansible/roles/pomeguac_manage/defaults/main.yml`
- `environments/prod/intranet-proxy/{docker-compose.yml,lua/rdp-intercept.lua,Dockerfile}`
- `ansible/inventory/group_vars/all/main.yml` (l. 1089, 1182-1239, 1511-1541, 1562)
- `ansible/roles/pomeguac_haproxy/templates/haproxy.cfg.j2` (l. 252-270, 594-606, 735-758, 895-904)
- `ansible/roles/pomeguac_config/templates/dot_env.j2` (l. 468, 506-510), `ansible/roles/pomeguac_config/tasks/secrets.yml`
