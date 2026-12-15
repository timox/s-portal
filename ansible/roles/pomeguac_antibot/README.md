# pomeguac_antibot

Déploie le service anti-bot du portail (tests psychotechniques : captcha texte,
puzzle, quiz logique, détection d'attaques) sur le cœur, via Docker Compose.

## Description

Deux conteneurs sur `pomeguac-net` : `antibot` (Node, port interne 5000) et
`antibot-redis` (sessions, tokens, statistiques). **Aucun port hôte, aucune
route HAProxy dédiée** : le service n'est joignable que depuis le réseau
Docker du cœur.

Il est piloté depuis *Administration › Anti-bot* du portail **par l'API
unifiée**, comme Etherpad ou privacyIDEA :

```
Navigateur → HAProxy (auth-request) → api-v2 (gate admin GG-ADMIN-PORTAIL)
          → agent du cœur (APP_PROXY antibot=http://antibot:5000)
          → antibot:5000   (en-tête X-API-Key posé par api-v2, lu dans OpenBao)
```

L'image est construite par la CI (`release.yml`, matrice `antibot`) et tirée de
`ghcr.io` sur `pomeguac_release_version` — aucun build ni `npm install` sur la
VM. Le compose est **rendu par Ansible** (`templates/docker-compose.yml.j2`)
dans `environments/prod/anti-bot/docker-compose.yml` (gitignoré) : le service
ne lit pas le `.env`.

## Secrets : OpenBao uniquement

`tasks/secrets.yml` lit `secret/data/apps/antibot`, engendre ce qui manque sur
le contrôleur et n'écrit que si le document change (mécanique de
`pomeguac_privacyidea`). Le document porte à la fois ce que lit `api-v2`
(`scheme: apikey`, `header: X-API-Key`, `token`) et ce que consomme le service
(`token` = secret d'administration, `token_secret`, `cookie_secret`,
`redis_password`). Rien dans `secrets.yml`, rien dans `.generated_secrets`.

Prérequis : `pomeguac_openbao_write_approle_role_id` / `_secret_id`
(contrôleur) et l'AppRole de lecture d'`api-v2` déjà en place.

## Câblage dans le modèle d'objets (inventaire)

| Où | Quoi |
|---|---|
| `host_vars/<cœur>.yml` | `pomeguac_host_agent_app_proxy: "antibot=http://antibot:5000"` — capability `app:antibot` de l'agent du cœur |
| `group_vars/all/main.yml` › `pomeguac_api_v2_agents` | `antibot=http://agent:9099` (clé = id d'application) |
| `group_vars/all/main.yml` › `pomeguac_api_routes` | `antibot_api` : `/api/applications/antibot/api/` → `api_v2` |
| `group_vars/all/main.yml` › `pomeguac_access_matrix` | `antibot` : admins seuls |
| `pomeguac_host_services` | `antibot` → `/data/antibot`, `/data/logs/antibot` |

## Activation et déploiement

```yaml
# inventory/group_vars/all/main.yml
pomeguac_deploy_antibot: true
```

```bash
# 1. Service (inclut pomeguac_config : sync du projet + .env, sans secret anti-bot)
ansible-playbook ansible/deploy-antibot.yml
# 2. Agent du cœur (nouvelle capability app:antibot) + route HAProxy + api-v2
ansible-playbook ansible/deploy-core.yml --tags haproxy,agent
```

## Variables

| Variable | Défaut | Rôle |
|---|---|---|
| `pomeguac_deploy_antibot` | `false` | Active le rôle (no-op sinon) |
| `pomeguac_antibot_data_dir` | `/data/antibot` | `data/` (SQLite), `redis/` (AOF) |
| `pomeguac_antibot_port` | `5000` | Port interne du conteneur |
| `pomeguac_antibot_storage` | `redis` | Backend : `redis`, `sqlite` ou `memory` (dev) |
| `pomeguac_antibot_redis_version` | `7.4-alpine` | Tag de l'image Redis |
| `pomeguac_antibot_session_duration` | `86400` | Validité d'un token réussi (s) |
| `pomeguac_antibot_internal_cidr` | `10.0.0.0/8,172.16.0.0/12` | Plages exemptées de test |
| `pomeguac_antibot_cors_origins` | `https://<portail>` | Origines CORS de l'UI de test |
| `pomeguac_antibot_alert_email` | `""` | Destinataires des alertes attaque (vide = off) |
| `pomeguac_antibot_fortinet_host` · `_kemp_host` · `_kemp_user` · `_grafana_url` | `""` | Intégrations : hôte vide = plugin non chargé ; jetons dans OpenBao (`fortinet_token`, `kemp_password`, `grafana_token`) |
| `pomeguac_antibot_openbao_addr` | `pomeguac_openbao_api_addr` | Coffre |
| `pomeguac_antibot_openbao_path` | `apps/antibot` | Document KV v2 |
| `pomeguac_antibot_recreate` | `auto` | Politique `recreate` de docker compose |

## Exploitation

| Besoin | Où |
|---|---|
| Statut, plugins de test, intégrations, règles IP, statistiques, alertes, purge, rechargement de config | Vue admin du portail (Administration › Anti-bot), via `/api/applications/antibot/api/*` |
| Redémarrer / arrêter / logs / clean | `ansible-playbook ansible/manage.yml --tags "restart,antibot"` (`stop`, `logs`, `clean`) |
| Changer de backend de stockage, de version d'image, de CIDR | Inventaire puis `deploy-antibot.yml` |
| Rotation du secret d'administration | Supprimer la clé `token` du document OpenBao puis `deploy-antibot.yml` (regénérée, service recréé) |
| Détruire (données comprises) | `manage.yml --tags "destroy,antibot"` — supprime aussi les bind-mounts `/data/antibot/redis` et `/data/antibot/data` (`data_dirs` de `pomeguac_manage`) |
| Désactiver durablement | `manage.yml --tags "stop,antibot"`, puis `pomeguac_deploy_antibot: false` et `deploy-core.yml --tags config,agent` : l'`APP_PROXY` de l'agent du cœur et le registre api-v2 sont rendus conditionnellement au drapeau, donc la capability `app:antibot` disparaît. Masquer l'entrée de menu via *Configuration › Affichage* |

## Endpoints du service (relayés sous `/api/applications/antibot/api/`)

| Méthode | Chemin | Auth | Rôle |
|---|---|---|---|
| GET | `health` | — | État, backend de stockage, plugins chargés |
| GET | `api/config` | — | Configuration publique + plugins de test |
| GET / POST | `api/test` | — | Génération / validation d'un test |
| GET | `api/stats` | — | Compteurs |
| GET / POST | `api/admin/config` | X-API-Key | Lecture / écriture des règles |
| POST | `api/admin/config/reload` | X-API-Key | Relire la configuration depuis le stockage |
| POST | `api/admin/plugins/:id/enable` · DELETE `api/admin/plugins/:id` | X-API-Key | Plugins de test |
| GET | `api/admin/integrations` | X-API-Key | État des intégrations (Fortinet, Kemp, Grafana) |
| GET / PUT | `api/admin/alerts` | X-API-Key | Seuils de détection et destinataires |
| GET | `api/admin/alerts/recent` | X-API-Key | Dernières alertes émises |
| POST | `api/admin/maintenance/purge` | X-API-Key | Purge des entrées expirées du stockage |
| POST | `api/stats/reset` | X-API-Key | Remise à zéro des compteurs |
