# pomeguac_credentials_api

API Python (Flask) de gestion des identifiants de connexion RDP/SSH pour le portail.
Stocke ses donnees dans la base dediee du portail (`pomeguac-postgres`, role `pomeguac_portal_db`,
`DB_HOST` dans `environments/prod/credentials-api/docker-compose.yml`) et lit la base Guacamole
(`GUACAMOLE_DB_HOST`) pour les connexions.

## Variables principales

| Variable | Defaut | Description |
|----------|--------|-------------|
| `credentials_api_state` | `present` | Etat du service : `present` ou `absent` |
| `credentials_api_project_name` | `credentials-api` | Nom du projet Docker Compose |
| `credentials_api_port` | `5000` | Port d'ecoute de l'API |
| `credentials_api_network` | `portal-net` | Reseau Docker (affiche seulement ; le compose attache le conteneur a `pomeguac-net`) |
| `credentials_api_db_host` | `guacamole-postgres` | Hote PostgreSQL |
| `credentials_api_db_port` | `5432` | Port PostgreSQL |
| `credentials_api_db_name` | `guacamole_db` | Nom de la base |
| `credentials_api_db_user` | `guacamole_user` | Utilisateur PostgreSQL |
| `credentials_api_expiry_hours` | `8` | Duree de vie des credentials en heures (0 = illimite) |
| `credentials_api_cors_origins` | `https://{{ domain }}` | Origines CORS autorisees |
| `credentials_api_init_schema` | `true` | Initialiser le schema SQL au premier deploiement (force a `false` par `deploy-core.yml` : le schema est cree par l'application au demarrage) |
| `credentials_api_health_retries` | `12` | Nombre de tentatives du health check |
| `credentials_api_health_delay` | `5` | Delai entre tentatives (secondes) |
| `credentials_api_log_max_size` | `10m` | Taille max par fichier log Docker |
| `credentials_api_log_max_file` | `3` | Nombre de fichiers log conserves |
| `credentials_api_retention_purge_enabled` | `true` | Cron de purge des credentials expires |
| `credentials_api_retention_purge_schedule` | `20 3 * * *` | Horaire du cron de purge |

## Tags

| Tag | Description |
|-----|-------------|
| `credentials-api` | Toutes les taches du role (validation, deploy, remove) |
| `credentials-api-config` | Configuration uniquement |
| `credentials-api-deploy` | Deploiement uniquement |
| `credentials_retention_purge` | Cron de purge des credentials expires |

## Utilisation

Prerequis : `deploy_credentials_api: true` (pose par `deploy-core.yml`), base portail `pomeguac-postgres` et base Guacamole accessibles, secrets (cle de chiffrement, mot de passe DB) fournis via `secrets.yml`.

Les variables transverses (domaine, issuer OIDC, SMTP) sont documentees dans le [README central](../../README.md).
Pour les commandes CLI, voir la section [Index des playbooks](../../README.md#index-des-playbooks) du README central.
