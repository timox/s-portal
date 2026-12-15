# pomeguac_docker_app

Role generique (helper) pour deployer une application Docker Compose avec un cycle de vie standardise :
validation, creation des repertoires, generation des configs, deploiement, health check et suppression.

## Variables principales

| Variable | Defaut | Description |
|----------|--------|-------------|
| `docker_app_name` | `""` | Nom de l'application (obligatoire) |
| `docker_app_state` | `present` | Etat du service : `present` ou `absent` |
| `docker_app_compose_dir` | `""` | Repertoire contenant le docker-compose.yml (obligatoire) |
| `docker_app_compose_project` | `{{ docker_app_name }}` | Nom du projet Docker Compose |
| `docker_app_compose_files` | `["docker-compose.yml"]` | Fichiers compose a utiliser |
| `docker_app_compose_profiles` | `[]` | Profils compose a activer |
| `docker_app_env_files` | `[]` | Fichiers .env a passer a docker compose |
| `docker_app_directories` | `[]` | Repertoires a creer avant deploiement (chemin ou dict path/owner/group/mode) |
| `docker_app_templates` | `[]` | Templates Jinja2 a rendre (dict src/dest/notify/mode/no_log) |
| `docker_app_health_checks` | `[]` | Health checks post-deploiement (dict type/container/url/retries/delay) |
| `docker_app_containers` | `[]` | Containers geres (pour les handlers de restart) |
| `docker_app_remove_configs` | `true` | Supprimer les configs generees lors du state=absent |

## Tags

Ce role ne definit pas de tags propres. Les tags sont portes par le role appelant.

## Utilisation

Ce role est destine a etre inclus par d'autres roles via `include_role` ou `import_role`, pas a etre appele directement depuis un playbook. **Aucun role ni playbook du depot ne l'inclut a ce jour** (recherche `pomeguac_docker_app` dans `ansible/`). Le role appelant passe les variables `docker_app_*` pour decrire l'application a deployer.

Les variables transverses (domaine, issuer OIDC, SMTP) sont documentees dans le [README central](../../README.md).
Pour les commandes CLI, voir la section [Index des playbooks](../../README.md#index-des-playbooks) du README central.
