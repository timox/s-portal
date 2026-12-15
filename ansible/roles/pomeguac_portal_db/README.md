# pomeguac_portal_db — base PostgreSQL du portail

Déploie sur le cœur (`10.0.1.85`) le conteneur `pomeguac-postgres` : instance
PostgreSQL dédiée aux données propres du portail (paramètres, identifiants v3,
affectations, journal de scan…), découplée de la base Guacamole. Port **non publié**
sur l'hôte : joignable uniquement par `pomeguac-net` sous le nom `pomeguac-postgres`.
État au 24/09/2026, établi depuis le rôle, `deploy-core.yml`,
`environments/prod/portal-db/docker-compose.yml` et l'inventaire.

| Élément | Valeur | Source |
|---|---|---|
| Playbook | `deploy-core.yml` (`hosts: pomeguac`), rôle exécuté **avant** `pomeguac_credentials_api` (sa connexion par défaut pointe ici), tags `portal_db`, `deploy` | `deploy-core.yml:79-86` |
| Vars passées par le playbook | `prod_dir: {{ pomeguac_project_dir }}/environments/prod`, `env_file: {{ pomeguac_project_dir }}/environments/prod/.env` (variables courtes, reliquat listé dans `CLAUDE.md` « Reste à finaliser ») | `deploy-core.yml:80-83` |
| Compose | `environments/prod/portal-db/docker-compose.yml` (versionné) : image `${PORTAL_DB_IMAGE:-postgres:16-alpine}`, `POSTGRES_DB/USER/PASSWORD` depuis le `.env`, volume `/data/pomeguac-postgres:/var/lib/postgresql/data`, healthcheck `pg_isready` | compose |
| Variables `.env` | `PORTAL_DB_IMAGE`, `PORTAL_DB_HOST`, `PORTAL_DB_PORT`, `PORTAL_DB_NAME`, `PORTAL_DB_USER`, `PORTAL_DB_PASSWORD` | `dot_env.j2:119-124` |
| Inventaire | `pomeguac_portal_db_image: postgres:16-alpine`, `_host: pomeguac-postgres`, `_port: 5432`, `_name: pomeguac_portal`, `_user: pomeguac` ; `pomeguac_portal_db_password` dans `secrets.yml` (généré) | `all/main.yml:398-407` |
| Schéma | créé par `credentials-api` au démarrage (`bootstrap_schema()`, `db.py`) ; `credentials_api_init_schema: false` dans `deploy-core.yml` | `deploy-core.yml:95-99` |
| Sauvegarde | cron `pomeguac_backup_portal_db_cron: "0 1 * * *"` (`pomeguac_backup_portal_db_enabled: true`), script `environments/prod/scripts/backup-portal-db.sh` | `all/main.yml:1156`, `pomeguac_backup/defaults/main.yml:31,68` |

## Ce que fait le rôle (`tasks/main.yml`)

| Ordre | Tâche | Détail |
|---|---|---|
| 1 | `file` | `pomeguac_portal_db_data_dir` en `0700` (propriétaire laissé à l'entrypoint postgres au premier init) |
| 2 | `docker_compose_v2` | `project_src: pomeguac_portal_db_compose_dir`, `project_name: pomeguac-portal-db`, `env_files: [env_file]`, `state: present`, `pull: missing`, `build: never`, `wait: true` ; tag `portal-db` |

Pas de template, pas de handler, `meta/main.yml` : `dependencies: []`.

## Variables (`defaults/main.yml`)

| Variable | Défaut | Rôle |
|---|---|---|
| `pomeguac_portal_db_compose_dir` | `{{ prod_dir }}/portal-db` | dossier du compose (dépend de `prod_dir`, fourni par le playbook) |
| `pomeguac_portal_db_project_name` | `pomeguac-portal-db` | nom du projet compose |
| `pomeguac_portal_db_data_dir` | `/data/pomeguac-postgres` | volume de données (le compose code le même chemin en dur) |
| `env_file` | — | **requis**, fourni par `deploy-core.yml` |

## Déploiement

```bash
cd ansible
ansible-playbook deploy-core.yml --tags portal_db
ansible-playbook deploy-core.yml --tags portal_db --check --diff
```

## Pièges

| Constat | Preuve |
|---|---|
| Le rôle dépend de `prod_dir` et `env_file`, définies seulement dans le bloc `vars:` de `deploy-core.yml` : inutilisable seul sans les fournir | `defaults/main.yml`, `deploy-core.yml:80-83` |
| Le tag interne `portal-db` (tiret) diffère du tag de play `portal_db` (souligné) ; seul le second est documenté et utile en CLI | `tasks/main.yml:22`, `deploy-core.yml:84` |
| Le chemin du volume est écrit deux fois : `pomeguac_portal_db_data_dir` (création du dossier) et `/data/pomeguac-postgres` en dur dans le compose ; changer la variable seule ne déplace pas les données | `defaults/main.yml`, `docker-compose.yml:20` |
| `manage.yml` n'a pas de tag `portal_db` : arrêt/redémarrage par `deploy-core.yml --tags portal_db` ou `docker` sur la VM | `pomeguac_manage/defaults/main.yml` |

## Sources

- `ansible/roles/pomeguac_portal_db/{defaults/main.yml,meta/main.yml,tasks/main.yml}`
- `ansible/deploy-core.yml` (l. 79-99)
- `environments/prod/portal-db/docker-compose.yml`
- `ansible/roles/pomeguac_config/templates/dot_env.j2` (l. 116-124)
- `ansible/inventory/group_vars/all/main.yml` (l. 398-407, 1156), `ansible/roles/pomeguac_backup/defaults/main.yml`
