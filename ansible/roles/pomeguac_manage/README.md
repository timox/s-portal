# pomeguac_manage

Operations de cycle de vie sur les services du portail via `community.docker.docker_compose_v2`. Le role deduit l'action (tag d'action) et le service cible (tag de service) depuis les tags Ansible passes a l'execution.

> **Perimetre : le cœur.** `manage.yml` a `hosts: pomeguac` (le cœur `.85`) ; `--limit`
> ne peut pas elargir cette cible. Les entrees `guacamole`, `linshare`, `oidcwarden`,
> `headscale`, `syncin` de `pomeguac_manage_service_map` designent des projets compose
> de VM **satellites** : via `manage.yml`, l'action s'execute sur le cœur ou le projet
> n'existe pas. Pour un satellite : `deploy-<service>.yml` (ou `satellite.yml --limit <vm>`),
> ou `docker compose` sur la VM. Le `.env` prerequis (`pomeguac_manage_env_file`) est
> rendu par tout playbook incluant `pomeguac_config`, pas seulement `deploy-core.yml`.

## Variables principales

| Variable | Defaut | Description |
|----------|--------|-------------|
| `pomeguac_manage_env_file` | `{{ pomeguac_project_dir }}/environments/prod/.env` | Chemin du fichier `.env` (verifie avant execution) |
| `pomeguac_manage_destroy_pause` | `10` | Secondes de pause avant `destroy_all` (annulation possible par Ctrl+C) |
| `pomeguac_manage_service_map` | Voir `defaults/main.yml` | Mapping tag service → repertoire compose + project_name |

## Tags

Deux types de tags doivent etre combines : un tag d'action et un tag de service.

### Tags d'action

| Tag | Description |
|-----|-------------|
| `stop` | Arrete un service via docker_compose_v2 |
| `restart` | Redemarre un service via docker_compose_v2 |
| `clean` | Supprime et redeploie un service |
| `destroy` | Detruit un service et ses volumes |
| `destroy_all` | Reset complet (tous les services, pause avant) |
| `info` | Etat des reseaux et services |
| `status` | Containers actifs |
| `prune` | Nettoyage des ressources Docker inutilisees |
| `logs` | Affiche les logs d'un service |

### Tags de service

Utilisables sur le cœur : `haproxy`, `oauth2_proxy`, `credentials_api`, `intranet_proxy`, `keycloak`, `mss`, `oxidized`.
Presents dans la map mais **sans effet utile** (projets satellites) : `guacamole`, `linshare`, `oidcwarden`, `headscale`, `syncin`.

`agent`, `api-v2` et `portal-web` n'ont pas de tag `pomeguac_manage` dedie : ils
ne sont pas dans `pomeguac_manage_service_map` (`defaults/main.yml`) ; les
gerer passe par leur role Ansible (`deploy-core.yml --tags agent`/`haproxy`),
pas par `manage.yml`.

> `syslog` n'est pas dans la liste : `pomeguac_syslog` deploie rsyslog natif (systemd unit) et non un container. Pour le lifecycle : `systemctl restart rsyslog` ou `ansible-playbook ansible/deploy-syslog.yml`.

Les underscores sont convertis en tirets pour correspondre aux noms de services compose (`oauth2_proxy` → `oauth2-proxy`).

Les actions `destroy_all`, `info`, `status` et `prune` ne necessitent pas de tag de service.

Pour les commandes CLI, voir la section [Playbooks > manage.yml](../../PLAYBOOKS.md#manageyml) du README central.
