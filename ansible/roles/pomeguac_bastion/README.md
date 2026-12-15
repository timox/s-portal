# pomeguac_bastion — Navigateur confiné (spawner kiosk)

Dépose sur la VM `portal-sat5.example.lan` (`10.0.1.90`, groupe `pomeguac_bastion_guac`)
ce qu'il faut pour créer et détruire des conteneurs xrdp jetables (« navigateur
confiné ») : le script `bastion-agent.sh`, le fichier des signets `targets.json`,
les deux images kiosk et un cron de nettoyage. Le cycle de vie est piloté par le
conteneur `agent` (rôle `pomeguac_agent`, capability `bastion`), lui-même appelé par
`credentials-api` sur le cœur. État au 24/09/2026, établi depuis le rôle, le
playbook `deploy-bastion.yml`, `credentials-api/routes/bastion.py` et l'inventaire.

Le fonctionnel (public, plafond RAM, limites d'exploitation) est dans
`environments/prod/docs/04-modules/navigateur-confine/README.md`. Le Guacamole
dédié qui affiche les sessions (`/ephnav`) est déployé par
[`pomeguac_bastion_guac`](../pomeguac_bastion_guac/README.md).

## Architecture

**Il n'y a plus de broker ni de jeton.** Le service `bastion-broker` (systemd,
`X-Bastion-Token`, `broker.token`) est **retiré par le rôle lui-même**
(`tasks/deploy.yml:58-77`), de même que l'unité `pomeguac-bastion-agent`
(`tasks/deploy.yml:84-98`) : elle tenait le port 9099 que le conteneur `agent`
doit publier. L'authentification vers l'agent est une **allowlist d'IP source**
(`AGENT_ALLOWLIST` = `pomeguac_core_ip`, `10.0.1.85`), sans secret partagé.

```mermaid
sequenceDiagram
  participant U as "Utilisateur (portail)"
  participant C as "credentials-api (.85)"
  participant G as "guac-agent .86 (:9098)"
  participant A as "agent .90 (:9099, capability bastion)"
  participant S as "bastion-agent.sh (docker run)"
  participant B as "bastion-guac-web .90 (/ephnav, json-auth)"
  U->>C: POST /api/applications/bastion/self-launch {url}
  C->>G: provision_drive(user) — /data/guacamole/drive/<user> doit exister
  C->>A: POST /api/vms/self/agent/bastion/sessions {user,url,name,variant,allowedDomains,bookmarks}
  A->>S: spawn <user> <url> <name> <variant> <allowed> <bookmarks>
  S-->>A: OK spawn -> container=bastion-eph-<user> port=<port>
  A-->>C: {result: "..."} (enveloppe agent)
  C->>C: carnet pomeguac_bastion_assignment (mode=self)
  C->>B: POST token json-auth (connexion RDP inline 127.0.0.1:<port>, kiosk/kiosk, drive)
  C-->>U: {url: https://portail.example.com/ephnav/...}
```

| Composant | Où | Défini par |
|---|---|---|
| `bastion-agent.sh` | `/data/bastion-kiosk/bastion-agent.sh` (`.90`) | ce rôle, `templates/bastion-agent.sh.j2` |
| `targets.json` (signets admin, R/W par l'agent) | `/data/bastion-kiosk/targets.json` | ce rôle, `templates/targets.json.j2`, `force: false` (semé une fois) |
| `agent.py` (copie, non exécutée) | `/data/bastion-kiosk/agent.py` | ce rôle, `tasks/deploy.yml:38-47` — copie depuis le checkout ; l'agent qui tourne est le **conteneur** `agent` (`pomeguac_agent`, `deploy-host-agents.yml`) |
| Conteneur `agent` | `.90:9099`, monte `/data/bastion-kiosk:rw` et le socket Docker, lit `AGENT_BASTION_SCRIPT` / `AGENT_BASTION_TARGETS` du `.env` | `pomeguac_agent/templates/docker-compose.yml.j2:42-79`, `dot_env.j2:297-298` |
| Images kiosk | `ghcr.io/<owner>/pomeguac/bastion-kiosk:{{ pomeguac_release_version }}` (Firefox) et `bastion-kiosk-chromium:…` | `defaults/main.yml`, tirées par `tasks/deploy.yml:48-64` |
| Cron `pomeguac-bastion-agent-reap` | `0 23 * * *` root : `bastion-agent.sh reap >> /var/log/bastion/reap.log` | `tasks/deploy.yml:100-111` |
| Carnet d'affectations | table `pomeguac_bastion_assignment` de la base portail (`pomeguac-postgres`) | `credentials-api/db.py` ; **plus aucune écriture en base Guacamole** |
| Reaper TTL (self-service) | thread de `credentials-api`, `BASTION_SELFSERVICE_TTL_MINUTES` / `BASTION_REAPER_INTERVAL_SECONDS` | `credentials-api/bastion_reaper.py`, `app.py:176` |

## Commandes de `bastion-agent.sh` (sur `.90`, root)

| Commande | Effet | Codes de sortie |
|---|---|---|
| `spawn <user> [url] [name] [variant] [allowed_domains_json] [bookmarks_json]` | `docker run` du kiosk `bastion-eph-<slug user>`, port RDP attribué par Docker sur `127.0.0.1`, bind-mount `/data/guacamole/drive/<user>` → `/home/kiosk/Drive`, un `--add-host` par entrée de `pomeguac_bastion_extra_hosts` | `3` cap atteint, `4` partage absent, `5` session déjà ouverte pour l'utilisateur |
| `list` / `list-json` | sessions actives (labels `pomeguac.bastion=ephemeral`, `.user`, `.variant`, port) | |
| `max` | affiche `pomeguac_bastion_max_sessions` | |
| `stats` | une passe `docker stats` sur tous les bastions (échantillonnée par l'agent) | |
| `navigate <cname\|user> <url>` | ouvre `url` dans la session **vivante** (variant chromium uniquement, process singleton) | `1` sinon |
| `destroy <cname\|port\|user>` | `docker rm -f` | |
| `reap` | détruit **tous** les conteneurs bastion (cron 23 h) | |

Un conteneur vivant porte un nom dérivé de l'utilisateur : un seul navigateur par
personne, `spawn` sur un nom vivant renvoie `5` et ne le tue pas.

## Routes exposées par l'agent (`agent.py`, préfixe `/api/vms/<host>/agent/`)

`credentials-api` appelle `BASTION_BROKER_URL` (`pomeguac_bastion_broker_url =
http://10.0.1.90:9099`) + `/api/vms/self/agent/bastion/...`, en forwardant
`X-Forwarded-Groups` pour le gate admin de l'agent.

| Méthode et chemin | Effet |
|---|---|
| `GET bastion/sessions` | `list-json` + stats + `max` |
| `POST bastion/sessions` | `spawn` ; erreurs typées : `429 cap`, `409 drive_missing`, `409 already_running`, `500 spawn_failed` |
| `DELETE bastion/sessions/<cname>` | `destroy` |
| `POST bastion/sessions/<cname>/navigate` | `navigate` |
| `GET/POST/DELETE bastion/targets[...]` | signets `targets.json` |

## Routes du portail (`credentials-api`, `routes/bastion.py`)

Routées par HAProxy vers `credentials_api` (`pomeguac_api_routes`, id `app_bastion`,
`path_beg /api/applications/bastion/`). Identité par en-têtes oauth2-proxy.
« admin » = `_require_admin()` ; « correspondant » = `routes/correspondants._autorise`.

| Route | Accès | Effet |
|---|---|---|
| `GET /api/applications/bastion/mine` | utilisateur | l'affectation de l'appelant (`{assigned, cname, name, host, variant}`) ou `{assigned: false}` |
| `POST /api/applications/bastion/launch` | utilisateur | lance **mon** affectation (admin-provisionnée) : token json-auth construit inline (`127.0.0.1:<port>`, `kiosk/kiosk`, drive), POST au Guac `.90` (`BASTION_GUAC_TOKEN_URL`), redirection vers `BASTION_GUAC_PUBLIC_URL` (`/ephnav`) |
| `POST /api/applications/bastion/self-launch` `{url?}` | utilisateur (groupe `BASTION_SELFSERVICE_GROUP` si non vide) | crée ou relance **mon** navigateur self-service : cible validée par `_cible_autorisee`, `provision_drive`, `spawn` (variant `BASTION_SELFSERVICE_VARIANT`, allowlist `BASTION_SELFSERVICE_ALLOWED_DOMAINS`, favoris = tuiles `category: bastion` du catalogue), carnet `mode=self`, token. Si le conteneur vit déjà : `navigate` puis token (`reused: true`). `503 {full: true}` quand l'agent répond `cap` |
| `POST /api/applications/bastion/self-close` | utilisateur | détruit mon navigateur self-service (conteneur + carnet) ; aussi appelé à la déconnexion |
| `GET /api/applications/bastion/self-stats` | utilisateur | `{enabled, mine, mine_alive, total}` pour le bouton du portail |
| `GET /api/applications/bastion/self-sessions` | correspondant, admin | sessions **self-service** vivantes (filtre `mode=self`) |
| `POST /api/applications/bastion/assign` `{user, url, name, variant, allowedDomains}` | admin | `spawn` + carnet (affectation admin-provisionnée) |
| `GET /api/applications/bastion/sessions` | admin | toutes les sessions + `max` (emplacements) |
| `DELETE /api/applications/bastion/sessions/<cname>` | admin ; correspondant pour une session `mode=self` seulement | `destroy` + carnet, tracé dans le journal (`affectation-trace`) |
| `GET/POST/DELETE /api/applications/bastion/targets` | admin | signets (`targets.json` de l'agent) |

## Variables

Défauts dans `defaults/main.yml`. Le flag est `false` dans `group_vars/all/main.yml:64`
et `true` dans `group_vars/pomeguac_bastion_guac.yml` (`.90` seulement).

| Variable | Défaut | Inventaire | Rôle |
|---|---|---|---|
| `pomeguac_deploy_bastion` | `false` | `true` sur `pomeguac_bastion_guac` | le rôle est un no-op ailleurs |
| `pomeguac_bastion_image` / `pomeguac_bastion_chromium_image` | `ghcr.io/{{ pomeguac_github_owner }}/pomeguac/bastion-kiosk[-chromium]:{{ pomeguac_release_version }}` | — | images tirées à chaque run (`force_source: true`) |
| `pomeguac_bastion_max_sessions` | `4` | — | cap du `spawn` (exit 3) |
| `pomeguac_bastion_homepage` | `https://portail.example.com/intranet` | — | `KIOSK_HOMEPAGE` et URL par défaut du `spawn` |
| `pomeguac_bastion_allowed_domains` | `[]` | — | WebsiteFilter Firefox (vide = aucun filtre) |
| `pomeguac_bastion_chromium_allowed_domains` | `[]` | liste dans `all/main.yml:1650` | URLAllowlist Chromium (format domaines nus) |
| `pomeguac_bastion_targets` | `{intranet: http://intranet.example.lan/}` | — | contenu initial de `targets.json` |
| `pomeguac_bastion_agent_port` / `_agent_allowlist` | `9099` / `{{ pomeguac_core_ip }}` | — | déclaratifs ; les valeurs effectives du conteneur `agent` viennent de `pomeguac_agent_allowlist` (`all/main.yml:56`) via le `.env` |
| `pomeguac_bastion_reap_hour` | `"23"` | — | heure du cron `reap` |
| `pomeguac_bastion_agent_path` / `_targets_file` / `_data_dir` / `_log_dir` | `/data/bastion-kiosk/bastion-agent.sh`, `…/targets.json`, `/data/bastion-kiosk`, `/var/log/bastion` | — | chemins sur `.90` ; `pomeguac_agent_bastion_script` / `_targets` (`all/main.yml:68-71`) les reprennent pour le `.env` |
| `pomeguac_bastion_agent_src` / `_agent_script_path` | `<checkout>/environments/prod/agent/agent.py` → `/data/bastion-kiosk/agent.py` | — | copie sans consommateur (cf. pièges) |
| `pomeguac_bastion_build_dir` / `_chromium_build_dir` | `<projet>/environments/prod/bastion-kiosk[-chromium]` | — | seul `_build_dir` est créé (`tasks/directories.yml`) ; aucun build sur la VM |

Côté cœur (consommées par `credentials-api` via le `.env`, `dot_env.j2:513-532`) :

| Variable | Valeur (`all/main.yml:446-487`) |
|---|---|
| `pomeguac_bastion_broker_url` | `http://10.0.1.90:9099` (l'agent `.90`, nom historique conservé) |
| `pomeguac_bastion_guac_token_url` / `_guac_public_url` | `http://10.0.1.90:8080` / `https://portail.example.com/ephnav` |
| `pomeguac_bastion_selfservice_enabled` | `true` |
| `pomeguac_bastion_selfservice_url` / `_variant` | `http://intranet.example.lan` / `chromium` |
| `pomeguac_bastion_selfservice_allowed_domains` | `[example.com, example.lan, 10.10.1.28]` |
| `pomeguac_bastion_selfservice_group` | `""` (tout utilisateur authentifié) |
| `pomeguac_bastion_selfservice_ttl_minutes` / `pomeguac_bastion_reaper_interval_seconds` | `30` / `60` |

## Déploiement et exploitation

```bash
cd ansible
ansible-playbook deploy-bastion.yml                 # toute la flotte ; no-op sauf sur .90
ansible-playbook deploy-bastion.yml --check --diff
ansible-playbook deploy-host-agents.yml --limit portal-sat5.example.lan   # le conteneur agent (pomeguac_agent)
ansible-playbook deploy-bastion-guac.yml            # le Guacamole /ephnav (pomeguac_bastion_guac)
```

`deploy-bastion.yml` cible `pomeguac:pomeguac_satellites`, exécute `pomeguac_common`,
`pomeguac_config` (synchronisation + **re-rendu du `.env`**, `satellite_mode` hors
cœur) puis ce rôle, tags `bastion` et `deploy`. `satellite.yml` **n'inclut pas** ce
rôle (il n'y a que `pomeguac_bastion_guac` dans son play `.90`).

Sur `.90`, hors Ansible (état non vérifié depuis le dépôt) :

```bash
/data/bastion-kiosk/bastion-agent.sh list            # sessions actives
/data/bastion-kiosk/bastion-agent.sh destroy <user>  # fermer une session
docker ps -f label=pomeguac.bastion=ephemeral
docker logs agent --tail 100                         # l'agent (conteneur)
tail /var/log/bastion/reap.log                       # cron 23 h
crontab -l | grep pomeguac-bastion-agent-reap
```

## Pièges et défauts constatés dans le dépôt

| Constat | Preuve |
|---|---|
| L'en-tête de `deploy-bastion.yml` propose `satellite.yml --limit pomeguac_guacamole --tags bastion` : `satellite.yml` ne contient pas ce rôle | `deploy-bastion.yml:22`, `satellite.yml` |
| `handlers/main.yml` (`restart bastion-agent`, unité `pomeguac-bastion-agent`) n'est notifié par aucune tâche et vise une unité que `tasks/deploy.yml` supprime | `grep notify tasks/` (vide) ; `tasks/deploy.yml:84-98` |
| `tasks/deploy.yml:38-47` copie `agent.py` dans `/data/bastion-kiosk/` ; rien ne l'exécute (l'agent est le conteneur de `pomeguac_agent`) | `tasks/deploy.yml`, `pomeguac_agent/templates/docker-compose.yml.j2` |
| Le commentaire de `deploy-bastion.yml:18` donne `pomeguac_bastion_homepage` = `http://intranet.example.lan/` ; le défaut réel est `https://portail.example.com/intranet` | `defaults/main.yml` |
| La docstring de `routes/bastion.py:1-24` liste des routes `/api/bastion/*` ; les routes réelles sont sous `/api/applications/bastion/` et la docstring omet `self-*` | `routes/bastion.py:204-751` |
| Le `spawn` exige `/data/guacamole/drive/<user>` (partage CIFS, `pomeguac_fileshare`) : c'est `credentials-api` qui le provisionne via le guac-agent `.86` (`provision_drive`) avant l'appel ; un partage absent donne `409 drive_missing` | `bastion-agent.sh.j2` (exit 4), `routes/bastion.py:657-660` |

## Sources

- `ansible/roles/pomeguac_bastion/{defaults/main.yml,tasks/main.yml,tasks/directories.yml,tasks/deploy.yml,handlers/main.yml,templates/bastion-agent.sh.j2,templates/targets.json.j2}`
- `ansible/deploy-bastion.yml`, `ansible/satellite.yml`, `ansible/deploy-host-agents.yml`
- `ansible/inventory/group_vars/all/main.yml` (l. 46-71, 446-487, 1421, 1511-1534, 1643-1650), `group_vars/pomeguac_bastion_guac.yml`, `hosts.yml`
- `ansible/roles/pomeguac_config/templates/dot_env.j2` (l. 289-302, 513-532) ; `ansible/roles/pomeguac_agent/templates/docker-compose.yml.j2`
- `environments/prod/credentials-api/{routes/bastion.py,bastion_reaper.py,config.py,app.py}` ; `environments/prod/agent/agent.py` (l. 124-290, 1103-1330)
