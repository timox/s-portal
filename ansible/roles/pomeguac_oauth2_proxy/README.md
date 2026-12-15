# pomeguac_oauth2_proxy

Deploie la stack d'authentification oauth2-proxy + Redis (session storage). Genere la configuration oauth2-proxy depuis un template Jinja2 et demarre les containers via `community.docker.docker_compose_v2`.

## Variables principales

| Variable | Defaut | Description |
|----------|--------|-------------|
| `oauth2_proxy_image` | `quay.io/oauth2-proxy/oauth2-proxy:{{ oauth2_proxy_version }}` | Declaree mais non consommee par le role : l'image est fixee par le compose via `OAUTH2_PROXY_VERSION` du `.env` (`pomeguac_oauth2_proxy_version`, inventaire : `v7.15.2`) |
| `redis_image` | `redis:{{ pomeguac_redis_version }}` | Declaree mais non consommee par le role (inventaire : `7.4-alpine`) |
| `oauth2_proxy_session_store_type` | `redis` | Type de session store |
| `oauth2_proxy_ssl_insecure_skip_verify` | `true` | Ignorer la verification TLS backend |
| `oauth2_proxy_restart_policy` | `unless-stopped` | Politique de redemarrage |

Les secrets (`pomeguac_oidc_client_secret`, `pomeguac_cookie_secret`, `pomeguac_redis_password`) et les variables transverses (domaine, issuer, feature flags, hostnames) sont documentees dans le [README central](../../README.md).

## Tags

| Tag | Description |
|-----|-------------|
| `oauth2_proxy` | Toutes les taches |
| `oauth2_proxy_config` | Generation de configuration uniquement |
| `oauth2_proxy_deploy` | Deploiement Docker Compose uniquement |

## Handlers

- `restart oauth2-proxy` : redemarre le container oauth2-proxy (throttle 1) — seul handler du role

## Points d'attention

- Le cookie secret doit etre 32 bytes, base64-encode (`openssl rand -base64 32`)
- Les sessions sont stockees dans Redis (pas dans les cookies) pour la securite et les limites de taille
- Le role inclut une validation automatique : health check `/ping` et presence des conteneurs `oauth2-proxy` et `oauth2-redis` en etat running (pas de controle de syntaxe ni de connectivite Redis)

Pour les commandes CLI, voir la section [Index des playbooks](../../README.md#index-des-playbooks) du README central.
