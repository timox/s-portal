# pomeguac_bastion_guac — Guacamole dédié au navigateur confiné

Déploie sur `portal-sat5.example.lan` (`10.0.1.90`, groupe `pomeguac_bastion_guac`) une
stack Guacamole allégée, **json-auth uniquement** (pas de PostgreSQL, pas de JDBC),
servie sous le contexte `/ephnav`. Elle affiche les sessions RDP des conteneurs
kiosk créés par [`pomeguac_bastion`](../pomeguac_bastion/README.md) ; les jetons
sont signés par `credentials-api` (cœur `.85`) avec `pomeguac_json_secret_key`.
État au 24/09/2026, établi depuis le rôle, `deploy-bastion-guac.yml`, `satellite.yml`,
`environments/prod/bastion-guac/docker-compose.yml` et l'inventaire.

## Chaîne

```mermaid
flowchart LR
  U["Navigateur"] --> H["HAProxy .85\npath_beg /ephnav = no_auth_path\nbk_bastion_guac"]
  H -->|"10.0.1.90:8080"| W["bastion-guac-web\n(contexte /ephnav, json-auth)"]
  C["credentials-api .85"] -->|"POST token json-auth\nBASTION_GUAC_TOKEN_URL"| W
  W -->|"host-gateway:4822"| D["bastion-guac-daemon\n(network_mode: host)"]
  D -->|"RDP 127.0.0.1:<port>"| K["bastion-eph-<user> (kiosk xrdp)"]
  D --- V["/data/guacamole/drive (CIFS, pomeguac_fileshare)"]
```

| Élément | Valeur | Source |
|---|---|---|
| Playbook dédié | `deploy-bastion-guac.yml` (`hosts: pomeguac_bastion_guac`, `become: false`) : `load_generated_secrets`, `pomeguac_common`, `pomeguac_config` (`satellite_mode`, `.env` rendu), ce rôle | playbook |
| Aussi dans | `satellite.yml`, dernier play (`hosts: pomeguac_bastion_guac`, tag `bastion_guac`) | `satellite.yml` |
| Flag | `pomeguac_deploy_bastion_guac` : `false` dans `all/main.yml:1007`, `true` dans `group_vars/pomeguac_bastion_guac.yml` | inventaire |
| Compose | `environments/prod/bastion-guac/docker-compose.yml` (versionné, synchronisé par `pomeguac_config`), `project_name: bastion-guac`, `env_files: environments/prod/.env` | `tasks/deploy.yml` |
| Conteneurs | `bastion-guac-daemon` (image `guacamole-daemon:${POMEGUAC_IMAGE_TAG}`, `network_mode: host`) ; `bastion-guac-web` (image `guacamole-web:${POMEGUAC_IMAGE_TAG}`, port hôte `8080:8080`, `GUACAMOLE_CONTEXT: ephnav`, `pomeguac-net`) | compose |
| Route HAProxy | `acl is_ephnav path_beg /ephnav` sur `host_portal`, **exempt de l'auth-request** (`no_auth_path`), `bk_bastion_guac` → `pomeguac_bastion_guac_backend_host:port` (`10.0.1.90:8080`) | `haproxy.cfg.j2:399-404,790-791,917-922` ; `all/main.yml:460-461` |
| URL publique | `pomeguac_bastion_guac_public_url: https://portail.example.com/ephnav` ; jeton posté sur `pomeguac_bastion_guac_token_url: http://10.0.1.90:8080` | `all/main.yml:457-458` |
| Secret | `json-secret-key` dans `guacamole.properties` = `pomeguac_json_secret_key`, généré sur le cœur (`.generated_secrets`) et relu sur le satellite par `satellite.yml` (`slurp` + `set_fact`) ou `tasks/load_generated_secrets.yml` | `templates/guacamole.properties.j2`, `satellite.yml` |

## Ce que fait le rôle

| Fichier | Tâches |
|---|---|
| `tasks/main.yml` | no-op (message) si le flag est faux ; sinon `directories.yml` → `config.yml` → `deploy.yml`, tout sous le tag `bastion_guac` |
| `tasks/directories.yml` | crée `/data/bastion-guac`, `…/drive`, `…/ca-certs`, `…/extensions`, `/data/logs/bastion-guac` (root, `0755`) |
| `tasks/config.yml` | rend `guacamole.properties` (`guacd-hostname`, `guacd-port`, `json-secret-key`, `log-level`) en `0640`, `no_log` |
| `tasks/deploy.yml` | vérifie compose et `.env` présents ; `docker_compose_v2` `state: present`, `pull: missing`, `recreate: {{ pomeguac_bastion_guac_recreate \| default('auto') }}` ; **redémarre `bastion-guac-web` si `guacamole.properties` a changé** (bind-mount de fichier : l'inode change, le conteneur garde l'ancien) ; attend `healthy` (6 × 30 s, non bloquant) ; assert que les deux conteneurs tournent |

Montages notables du compose : `guacd` monte `/data/guacamole/drive:/drive:rw` (le
partage CIFS du drive utilisateur, monté par `pomeguac_fileshare`, le même que le kiosk
bind-monte) ; `/data/bastion-guac/ca-certs` (CA pour passerelle RDS) ;
`bastion-guac-web` monte `/data/bastion-guac/guacamole.properties:ro`,
`/data/bastion-guac/extensions:/opt/guacamole/extensions-extra:ro`, `./ROOT`, `/data/certs:ro`.
`/data/bastion-guac/drive`, créé par le rôle, **n'est monté par aucun conteneur**
(commentaire du compose : l'ancien montage a été retiré).

## Variables (`defaults/main.yml`)

| Variable | Défaut | Rôle |
|---|---|---|
| `pomeguac_deploy_bastion_guac` | — (inventaire : `false` global, `true` sur le groupe) | flag |
| `pomeguac_bastion_guac_project_dir` | `{{ pomeguac_project_dir }}` | racine du checkout (`/data/pomeguac`) |
| `pomeguac_bastion_guac_version` | `"1.6.0"` | **non consommée** : l'image vient de `POMEGUAC_IMAGE_TAG` |
| `pomeguac_bastion_guac_json_secret_key` | `{{ pomeguac_json_secret_key \| default('') }}` | clé json-auth (vide si les secrets du cœur ne sont pas chargés) |
| `pomeguac_bastion_guac_daemon_hostname` / `_daemon_port` | `bastion-guac-daemon` / `4822` | `guacd-hostname` / `guacd-port` (le compose résout le nom en `host-gateway`) |
| `pomeguac_bastion_guac_context` | `ephnav` | **non consommée** par les templates (le contexte est `GUACAMOLE_CONTEXT` dans le compose) |
| `pomeguac_bastion_guac_log_level` | `info` | `log-level` |
| `pomeguac_bastion_guac_data_base` | `/data/bastion-guac` | racine des dossiers |
| `pomeguac_bastion_guac_drive_path` / `_ca_certs_path` / `_extensions_path` | `<base>/drive`, `<base>/ca-certs`, `<base>/extensions` | dossiers créés |
| `pomeguac_bastion_guac_logs_path` | `/data/logs/bastion-guac` | journaux guacd et Tomcat |
| `pomeguac_bastion_guac_data_owner` / `_group` / `_mode` | `root` / `root` / `0755` | droits des dossiers |
| `pomeguac_bastion_guac_recreate` | non défini (`auto`) | extra-var `always` pour forcer la recréation |

Variables côté cœur consommées par HAProxy et `credentials-api` :
`pomeguac_bastion_guac_backend_host` (`10.0.1.90`), `_backend_port` (`8080`),
`_token_url`, `_public_url` (`all/main.yml:446-461`).

## Déploiement

```bash
cd ansible
ansible-playbook deploy-bastion-guac.yml
ansible-playbook deploy-bastion-guac.yml --check --diff
ansible-playbook deploy-bastion-guac.yml -e pomeguac_bastion_guac_recreate=always
ansible-playbook satellite.yml --limit portal-sat5.example.lan --tags bastion_guac
```

Prérequis : `deploy-core.yml` exécuté (secrets générés, dont `json_secret_key`) ;
`pomeguac_fileshare` pour le montage CIFS de `/data/guacamole/drive` sur `.90` ;
la route `/ephnav` est rendue par `deploy-core.yml --tags haproxy`.

## Pièges

| Constat | Preuve |
|---|---|
| `deploy-bastion-guac.yml` est en `become: false` ; toutes les tâches du rôle portent `become: true` individuellement. `satellite.yml` est en `become: true` | playbooks |
| Le rôle n'a pas de `handlers/` : le redémarrage sur changement de `guacamole.properties` est une tâche conditionnelle, pas un handler | `tasks/deploy.yml` |
| `pomeguac_bastion_guac_version` et `pomeguac_bastion_guac_context` ne sont lues par aucun template ni tâche | `grep -rn` dans le rôle |
| `/ephnav` est exempt de l'auth-request HAProxy : la sécurité repose entièrement sur le jeton json-auth signé | `haproxy.cfg.j2:404` |
| Aucune sauvegarde : rien à sauvegarder (pas de base), les enregistrements ne sont pas activés dans ce compose | `pomeguac_backup` (aucune entrée `bastion_guac`) |

## Sources

- `ansible/roles/pomeguac_bastion_guac/{defaults/main.yml,meta/main.yml,tasks/*.yml,templates/guacamole.properties.j2}`
- `ansible/deploy-bastion-guac.yml`, `ansible/satellite.yml`
- `environments/prod/bastion-guac/docker-compose.yml`
- `ansible/inventory/group_vars/all/main.yml` (l. 446-461, 1007), `group_vars/pomeguac_bastion_guac.yml`, `hosts.yml`
- `ansible/roles/pomeguac_haproxy/templates/haproxy.cfg.j2` (l. 399-410, 790-791, 917-922)
