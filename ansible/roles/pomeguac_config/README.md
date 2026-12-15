# pomeguac_config

Assure la presence du projet sur l'hote (synchronisation rsync depuis le controleur ; clone Git seulement en repli si le projet est absent), genere les secrets auto (cookie, Redis, DB passwords) dans `.generated_secrets`, produit le fichier `.env` depuis un template Jinja2. Ne deploie plus aucun conteneur applicatif lui-meme — HAProxy/portal-web, oauth2-proxy et credentials-api ont chacun leur propre role (`pomeguac_haproxy`, `pomeguac_oauth2_proxy`, `pomeguac_credentials_api`) — mais retire les conteneurs legacy `portal-nginx`/`portal-api` s'ils trainent encore sur la cible.

## Variables principales

| Variable | Defaut | Description |
|----------|--------|-------------|
| `pomeguac_config_project_dir` | `{{ pomeguac_project_dir }}` | Chemin absolu du projet sur l'hote |
| `pomeguac_config_git_repo` | `https://github.com/<owner>/s-portal.git` | URL du depot Git a cloner (vide = projet deja present) |
| `pomeguac_config_git_version` | `master` | Branche ou tag Git |
| `pomeguac_config_git_token` | `""` | Token d'acces Git (passe via extra var) |
| `pomeguac_config_env_file` | `{{ pomeguac_config_project_dir }}/environments/prod/.env` | Chemin du `.env` genere |

Les variables transverses (domaine, OIDC, feature flags, hostnames) sont documentees dans le [README central](../../README.md).

## Tags

| Tag | Description |
|-----|-------------|
| `prep` | Checkout + generation secrets + `.env` (prerequis pour toute VM) |
| `deploy` | `prep` + `tasks/deploy.yml` : retrait des conteneurs legacy `portal-nginx`/`portal-api` et controle post-deploiement des conteneurs en boucle de redemarrage ou arretes. Saute quand `pomeguac_config_satellite_mode` est vrai |

## Points d'attention

- Le role genere automatiquement les secrets manquants (cookie, Redis, DB) dans `{{ pomeguac_config_project_dir }}/environments/prod/.generated_secrets`. Ces secrets sont reutilises aux deploiements suivants.
- `tasks/deploy.yml` (tag `deploy`) ne s'execute que sur le coeur : `pomeguac_config_satellite_mode` (derive de `pomeguac_is_core` dans l'inventaire) le saute sur les satellites.

Pour les commandes CLI, voir la section [Index des playbooks](../../README.md#index-des-playbooks) du README central.
