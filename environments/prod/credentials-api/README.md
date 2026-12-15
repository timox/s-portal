# credentials-api

API Flask du portail : comptes d'identification (credentials AD) des utilisateurs,
connexions Guacamole (modèles, clones, packs), lancement de sessions par jeton JSON
Auth, navigateur confiné, drives RDP, catalogue et politique d'accès, certificats.
État du code au 24/09/2026 (`CREDENTIALS_API_VERSION` par défaut `3.11.1`, `config.py`).

## Où il tourne

| Élément | Valeur | Source |
|---|---|---|
| Conteneur | `credentials-api`, image `ghcr.io/<owner>/pomeguac/credentials-api:${POMEGUAC_IMAGE_TAG}`, réseau `pomeguac-net`, port `5000` **non publié** sur l'hôte | `docker-compose.yml` |
| Serveur | `gunicorn --bind 0.0.0.0:5000 --workers 2 app:app`, utilisateur `appuser` | `Dockerfile` |
| Déployé par | rôle `pomeguac_credentials_api` (tag `credentials_api` dans `deploy-core.yml`), `pull: missing`, `build: never`, `recreate: always` | `ansible/roles/pomeguac_credentials_api/tasks/deploy.yml`, `ansible/deploy-core.yml` |
| Configuration | `../.env` rendu par `pomeguac_config` (`dot_env.j2`), remappé par le bloc `environment:` du compose | `docker-compose.yml` |
| Routage | HAProxy route par object-URL (`pomeguac_api_routes`, `backend: credentials_api` → `bk_credentials_api` = `credentials-api:5000`) | `group_vars/all/main.yml`, `haproxy.cfg.j2` |
| Limitation de débit | `st_rate_api` (`haproxy_rate_limit_api` req/min/IP) sur `/api/users/me/credentials`, `/api/applications/guacamole-web/connections`, `/api/sessions`, `/api/applications/guacamole-web/remoteapps` | `haproxy.cfg.j2` |
| Fichiers montés | `/data/credentials-api` → `/app/policy` (ro : `policy-manifest.json`, `infra-map.json` rendus par le rôle) ; `/data/portal` → `/app/portal-data` (rw) ; `../haproxy/haproxy.cfg` → `/app/haproxy/haproxy.cfg` (ro) | `docker-compose.yml` |

## Authentification des appels

`auth.py` : l'utilisateur est lu dans les en-têtes posés par oauth2-proxy, dans cet
ordre : `X-Forwarded-Preferred-Username`, puis `X-Forwarded-User`, puis la partie
locale de `X-Forwarded-Email`. Sans en-tête : `401`. Les groupes viennent de
`X-Forwarded-Groups`. Le droit admin est l'appartenance à `PORTAL_ADMIN_GROUP`
(inventaire `pomeguac_portal_admin_group` = `GG-ADMIN-PORTAIL`), comparée à plat,
sans imbrication ; `_require_admin()` renvoie `403` sinon.

Deux exceptions n'utilisent pas ces en-têtes : `POST /api/applications/guacamole-web/connections/actions/import`
(secret partagé `X-Intranet-Proxy-Secret`, `routes/internal.py`) et `GET /health`.

## Modèle de stockage (v3)

```mermaid
flowchart LR
    UI["Portail (SPA)"] -->|"X-Forwarded-*"| API["credentials-api"]
    API -->|"comptes, liaisons, ownership, réglages"| PDB[("pomeguac_portal\n(pomeguac-postgres)")]
    API -->|"secret : login + mot de passe\nKV v2 users/<login>/creds/<id>"| BAO["OpenBao\n(AppRole credentials-api)"]
    API -->|"lecture/écriture connexions\nguacamole_*"| GDB[("guacamole_db\n(10.0.1.86)")]
    API -->|"POST /guacamole/api/tokens"| GW["guacamole-web"]
```

| Où | Quoi | Source |
|---|---|---|
| Base **portail** `pomeguac_portal` (`DB_*`, connexion par défaut de `get_db_connection()`) | `pomeguac_credential_account` (label, login, TTL, `auth_method`, tags), `pomeguac_credential_binding` (préférence compte ↔ connexion), `pomeguac_connection_ownership` (preuve de clone personnel), `pomeguac_settings`, `pomeguac_connection_pack_*`, `pomeguac_bastion_assignment`, `user_connection_credentials` (legacy, conservée) — créées par `bootstrap_schema()` au démarrage | `db.py`, `config.py` |
| **OpenBao** KV v2, `secret/data/users/<login>/creds/<account_id>` | le seul endroit où vit le mot de passe (ou la clé privée SSH + passphrase). Pas de chiffrement applicatif en doublon : « OpenBao EST le coffre ». Pas de repli : coffre indisponible = `OpenBaoError`, jamais un store local | `openbao_store.py`, `credential_store.py` |
| Base **Guacamole** (`GUACAMOLE_DB_*`, sources supplémentaires `GUACAMOLE_EXTRA_DBS`) | tables `guacamole_*` : connexions, groupes, paramètres, permissions. Jamais de `password`/`gateway-password` écrit dans `guacamole_connection_parameter` (`strip_template_secrets`, `guac_params.py` exclut les secrets du catalogue) | `guacamole.py`, `guac_params.py` |

Les colonnes `encrypted_password`/`encryption_nonce` de `pomeguac_credential_account`
existent encore (`NOT NULL`) mais sont neutralisées : le secret n'y est plus
(`credential_store._upsert_account`).

**Rétention.** Le TTL d'un compte est une durée de rétention du secret : `_store_secret`
pose `delete_version_after` sur OpenBao **avant** d'écrire, le coffre périme donc la
version à l'échéance ; `purge_expired_secrets()` détruit ensuite toutes les versions
(compte conservé, l'utilisateur ressaisit : `409 credential_no_password` au lancement).
TTL effectif = `pomeguac_settings.credential_ttl_hours` (modifiable par
`PUT /api/applications/credentials-api/config`, bornes 1–8760 h), repli
`CREDENTIALS_EXPIRY_HOURS` (inventaire `pomeguac_credentials_expiry_hours: 24`).
`expires_in_hours = 0` = jamais.

## Lancement d'une session (`POST /api/sessions`)

`routes/launch.py`. Corps JSON : `connection_id` (entier, obligatoire), `source`
(défaut `local`), `credential_account_id` (optionnel).

1. `503` si `JSON_SECRET_KEY` absent. Résolution de la base source (`find_db_for_connection`).
2. Si la connexion est sous le sous-arbre `TEMPLATES` : **clone à la volée** dans le
   dossier de l'utilisateur (`_perform_clone`, même code que l'endpoint de clonage) +
   `create_ownership` ; c'est la copie qui est lancée, jamais le modèle.
3. `403` si l'utilisateur n'a pas la permission `READ` Guacamole sur la connexion.
4. Résolution du credential (`credential_store.resolve_for_launch`) : compte explicite
   (doit appartenir à l'utilisateur) > liaison sur la connexion > compte par défaut
   `AD principal`. Mot de passe lu dans OpenBao ; `409 credential_no_password` s'il n'y
   a ni mot de passe ni clé privée.
5. `build_launch_payload` : login stocké sur la connexion (ou celui du compte),
   mot de passe injecté ; idem `gateway-username`/`gateway-password` si
   `gateway-hostname` est renseigné.
6. `generate_json_auth_token` : `base64(AES-128-CBC(HMAC-SHA256(json) || json))`, clé
   `JSON_SECRET_KEY` (16 octets hex), POST `data=<token>` vers
   `GUACAMOLE_INTERNAL_URL/guacamole/api/tokens`.
7. Réponse `{url, authToken}` : `url` = `GUACAMOLE_INSTANCE_URLS[source]/guacamole/#/client/<base64(nom\0c\0json)>?token=…`.

## Routes enregistrées

Blueprints enregistrés par `routes/__init__.py` (`register_all`), plus `rdweb_sync_bp`
et les routes de `rdweb.py` enregistrées dans `app.py`. Les routes `connections_v3`,
`launch_v3`, `legacy_v3` **ne sont pas enregistrées**.

| Blueprint (fichier) | Routes |
|---|---|
| `system` | `GET /health` ; `GET /api/openapi.yaml` ; `GET /api/docs` (Swagger UI) |
| `keycloak` | `GET /api/users/me` ; `GET /api/applications/keycloak/clients` ; `GET /api/keycloak/groups` et `GET /api/groups/suggest` ; `GET /api/users` ; `GET /api/users/<login>/groups` |
| `connections` | `GET|POST /api/applications/guacamole-web/connections` ; `GET|PUT|DELETE …/connections/<id>` ; `GET …/connection-groups/templates` ; `POST …/connections/base-templates` (admin, cinq modèles fondateurs dans `TEMPLATES/BASE_MODELES`) ; `POST …/connections/clone`, `POST …/connections/<template_id>/clone` ; `POST …/connections/actions/bulk-clone` ; `DELETE …/connections/<id>/static-password` |
| `credentials` | `GET /api/users/me/credentials` ; `GET|POST|DELETE …/credentials/<connection_id>` ; `GET|POST|DELETE …/credentials/default` ; `GET|POST …/credentials/named`, `DELETE …/named/<cred_id>` ; `GET|PUT /api/applications/credentials-api/config` (TTL, admin) |
| `credentials_v3` | `GET|POST /api/users/me/credentials/accounts` ; `PUT|DELETE …/accounts/<account_id>` |
| `binding_v3` | `GET|PUT|DELETE /api/users/me/credentials/bindings/<source>/<connection_id>` |
| `launch` | `POST /api/sessions` |
| `admin` | `GET /api/applications/guacamole-web/drives`, `…/drives/scan-log`, `POST …/drives/purge` ; `POST …/connections/<id>/drive`, `…/auth-mode`, `GET|POST …/recording` ; `GET /api/sessions` ; `GET /api/vms/<host>` ; `GET|DELETE /api/users/<login>/connections` ; `POST /api/admin/credentials/purge-expired` (`?apply=true`) |
| `internal` | `POST /api/applications/guacamole-web/connections/actions/import` (intranet-proxy, secret partagé) |
| `bastion` | `/api/applications/bastion/{mine, assign, sessions, sessions/<cname>, self-sessions, targets, launch, self-launch, self-close, self-stats}` |
| `policy` | `GET|POST /api/policy` ; `GET|PUT /api/policy/correspondant-tabs` |
| `drive` | `GET /api/applications/guacamole-web/drives/files`, `GET|DELETE …/drives/file`, `POST …/drives/upload`, `POST …/drives/upload-ticket` ; `POST /api/applications/guacamole-clamav/scan` |
| `app_links` | `GET /api/catalogue` |
| `links` | `GET|POST /api/links` ; `PUT|DELETE /api/links/<link_id>` |
| `content` | `GET|PUT /api/applications/portail/content/<view_id>/texts`, `…/presentation` ; `GET|POST …/help-pages`, `GET|PUT|DELETE …/help-pages/<slug>` |
| `session_lifecycle` | `GET /api/users/me/sessions` ; `GET|DELETE /api/users/<username>/sessions` ; `GET|PUT /api/policy/session` ; `GET /api/applications/<app>/sessions` ; `GET /api/applications/keycloak/clients/<client>/sessions` ; `POST /api/session-events` |
| `portal_apps` (ex-portal-api) | `GET /api/applications` ; `GET /api/users/groups` ; `GET /api/applications/portail-ui/{config, capabilities, dns-check}` ; `GET /api/applications/haproxy/config` ; `GET /api/applications/<app_id>/state` |
| `correspondants` | `GET|PUT /api/connections/<source>/<connection_id>/application` ; `POST /api/users/<login>/provision-drive` |
| `certs` | `GET|POST /api/certs/letsencrypt`, `GET …/<fqdn>/material`, `GET …/<fqdn>/export/<fmt>`, `DELETE …/<fqdn>` ; `GET|POST /api/certs/pki`, `GET …/<serial>/material`, `GET …/<serial>/export/<fmt>`, `POST …/<serial>/revoke`, `DELETE …/<serial>` |
| `rdweb_sync` | `GET /api/applications/guacamole-web/remoteapps/state` ; `POST|DELETE …/remoteapps/transpose` (admin) |
| `rdweb.py` | `GET /api/applications/guacamole-web/remoteapps` ; `POST …/remoteapps/sync` ; `DELETE …/remoteapps/cache` |

La liste qui fait foi est celle des décorateurs `@…_bp.route(...)` dans `routes/`.
**`openapi.yaml` (servi par `/api/docs`) est désaligné** : il décrit `/api/credentials`,
`/api/templates`, `/api/launch/{connection_id}`, `/api/bastion/*`, `/api/admin/connections/*`
et `info.version: 4.0.0`, chemins qui n'existent pas dans le code. À recaler côté code.

## Variables d'environnement

Valeurs par défaut telles que lues par `config.py` (ou le module indiqué) ; la colonne
`.env` donne la variable rendue par `dot_env.j2` que le compose remappe.

| Variable conteneur | Défaut (code) | `.env` (inventaire) | Rôle |
|---|---|---|---|
| `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` / `DB_PASS` | `pomeguac-postgres` / `5432` / `pomeguac_portal` / `pomeguac` / — | `PORTAL_DB_*` (`pomeguac_portal_db_*`) | base portail ; `DB_PASS` **obligatoire** |
| `GUACAMOLE_DB_HOST` / `_PORT` / `_NAME` / `_USER` / `_PASSWORD` | `guacamole-postgres` / `5432` / `guacamole_db` / `guacamole_user` / — | `GUACAMOLE_DB_*` (`pomeguac_guacamole_db_host: 10.0.1.86`) | source Guacamole `local` ; mot de passe **obligatoire** |
| `GUACAMOLE_DEFAULT_SOURCE` | `local` | `pomeguac_guacamole_default_source` | source visée par défaut |
| `GUACAMOLE_EXTRA_DBS` | vide | idem | `name:host:port:db:user:pass,…` |
| `ENCRYPTION_KEY` | — (**obligatoire**, dérivée par scrypt) | `CREDENTIALS_ENCRYPTION_KEY` | clé de `crypto.py` (AES-256-GCM) — toujours exigée au démarrage bien que le secret des credentials vive dans OpenBao |
| `CREDENTIALS_EXPIRY_HOURS` | `8` | `pomeguac_credentials_expiry_hours` (24) | repli du TTL |
| `OPENBAO_ADDR` / `OPENBAO_ROLE_ID` / `OPENBAO_SECRET_ID` / `OPENBAO_MOUNT` / `OPENBAO_USERS_PREFIX` | vide / vide / vide / `secret` / `users` | `OPENBAO_ADDR`, `CREDENTIALS_OPENBAO_ROLE_ID`, `CREDENTIALS_OPENBAO_SECRET_ID` | coffre des credentials (`openbao_store.py`, TLS non vérifié) |
| `OPENBAO_CERTS_ROLE_ID` / `_SECRET_ID` | vide | `CERTS_SUBDOMAINS_READER_*` | lecture des certificats LE (`openbao_certs.py`) |
| `OPENBAO_PKI_ROLE_ID` / `_SECRET_ID` / `PKI_ROLE_NAME` | vide / vide / `internal` | `PKI_ISSUER_*`, `PKI_ROLE_NAME` | PKI interne (`openbao_pki.py`) |
| `ACME_AGENT_URL` / `ACME_EMAIL` | vide | `ACME_AGENT_URL`, `AGENT_ACME_EMAIL` | émission LE via l'agent OpenBao |
| `JSON_SECRET_KEY` | vide (→ `503` au lancement) | `pomeguac_json_secret_key` | jeton JSON Auth (partagé avec `guacamole.properties`) |
| `GUACAMOLE_INTERNAL_URL` | `http://guacamole-web:8080` | `pomeguac_guacamole_internal_url` (`http://10.0.1.86:8081`) | POST du jeton |
| `GUACAMOLE_INSTANCE_URLS` | vide | `local:https://guacamole.example.com` | URL publique de redirection par source |
| `GUAC_ADMIN_USERNAME` / `GUAC_ADMIN_PASSWORD` / `GUAC_DATASOURCE` | vide / vide / `postgresql` | `GUAC_ADMIN_*` (mot de passe lu dans OpenBao au rendu du `.env`) | sessions actives via l'API Guacamole |
| `GUAC_TEMPLATES_GROUP` / `GUAC_PACKS_GROUP` / `GUAC_RDWEB_GROUP` / `GUAC_BASE_MODELES_GROUP` / `GUAC_SPECIFIQUE_GROUP` / `GUAC_USERS_PARENT_GROUP` | `Templates` / `PACKS` / `RDWEB` / `BASE_MODELES` / `SPECIFIQUE` / vide | `GUAC_USERS_PARENT_GROUP` (`UTILISATEURS`) | arborescence Guacamole |
| `GUACAMOLE_USER_GROUP` | `GG-USER-GUACAMOLE` | — | groupe exigé pour voir ses connexions |
| `PORTAL_ADMIN_GROUP` / `PORTAL_USER_GROUP` / `PORTAL_CORRESPONDANTS_GROUP` / `PORTAL_VIEW_AUDIENCES` | `GG-ADMIN-PORTAIL` / `GG-USER-PORTAIL` / `GG-CORRESPONDANTS-PORTAIL` / vide | `pomeguac_portal_*` | gates et audiences |
| `RDWEB_URL` / `RDWEB_DOMAIN` / `RDWEB_REALM_DNS` / `RDWEB_GATEWAY_HOST` / `RDWEB_GATEWAY_PORT` / `RDWEB_BROKER_HOST` / `RDWEB_CLIENT_NAME` / `RDWEB_CACHE_TTL` / `RDWEB_LANG` (`rdweb.py`) | vide / vide / vide / vide / `443` / vide / `GUAC83` / `300` / `fr-FR` | `pomeguac_rdweb_*` | passerelle RDS, voir `docs/04-modules/credentials-api/RDWEB-SYNC.md` |
| `RDWEB_SA_USER` / `RDWEB_SA_PASSWORD` | vide (→ `503` sur `remoteapps/state`) | `pomeguac_rdweb_sa_user`, `pomeguac_rdweb_sa_password` | compte de service RDWeb |
| `INTRANET_PROXY_SHARED_SECRET` / `INTRANET_RDP_GROUP_NAME` | vide / `intranet-rdp` | `INTRANET_PROXY_SHARED_SECRET` | import `.rdp` depuis intranet-proxy |
| `BASTION_BROKER_URL` / `BASTION_GUAC_TOKEN_URL` / `BASTION_GUAC_PUBLIC_URL` | vide | `pomeguac_bastion_*` | navigateur confiné (agent `.90`) |
| `BASTION_SELFSERVICE_ENABLED` / `_URL` / `_VARIANT` / `_ALLOWED_DOMAINS` / `_GROUP` / `_TTL_MINUTES` / `BASTION_REAPER_INTERVAL_SECONDS` | `false` / vide / `chromium` / vide / vide / `30` / `60` | `pomeguac_bastion_selfservice_*` | self-service + reaper |
| `GUAC_AGENT_URL` / `GUAC_AGENT_TOKEN` / `GUAC_HOST_AGENT_URL` / `DRIVE_MAX_UPLOAD_BYTES` | vide / vide / vide / `524288000` | `pomeguac_guac_agent_url` (`:9098`), `pomeguac_guac_host_agent_url` (`:9099`) | drives RDP |
| `KEYCLOAK_URL` / `KEYCLOAK_AUTH_REALM` / `KEYCLOAK_REALMS` / `KEYCLOAK_SERVICE_CLIENT_ID` / `_SECRET` | vide / `master` / `oidc` / `portal-api` / vide | `KEYCLOAK_*` (`pomeguac_keycloak_realms: portal`) | API admin Keycloak |
| `POLICY_MANIFEST_PATH` / `INFRA_MAP_PATH` / `HAPROXY_CFG_PATH` / `PORTAL_DATA_DIR` | `/app/policy/policy-manifest.json` / `/app/policy/infra-map.json` / `/app/haproxy/haproxy.cfg` / `/app/portal-data` | fixés par le compose | fichiers rendus par Ansible |
| `API_V2_URL` / `CORE_AGENT_NAME` / `HOST_AGENT_URL` / `AGENT_PORT` | `http://api-v2:9100` / `portail-ansible` / `http://agent:9099` / `9099` | `pomeguac_api_v2_url` | relais vers api-v2 et agents |
| `DNS_EXTERNAL_NS` / `DNS_INTERNAL_NS` | `1.1.1.1` / vide | — | `portail-ui/dns-check` |
| `SESSION_TRACE_SYSLOG_TARGET` / `_HOSTNAME` (`session_trace.py`) | vide / vide | `<ansible_host>:514` / `portail-session-trace` | trace de session vers le rsyslog du cœur |
| `CORS_ORIGINS` | vide | `https://${DOMAIN}` (compose) | CORS |
| `DOMAIN`, `CREDENTIALS_API_VERSION`, `DB_CONNECT_TIMEOUT` (`5`), `DB_STATEMENT_TIMEOUT_MS` (`15000`), `CREDAPI_SKIP_BOOTSTRAP` | — | — | divers ; `CREDAPI_SKIP_BOOTSTRAP=1` saute `bootstrap_schema()` (tests) |

## Purge admin (rétention)

Le rôle pose un cron sur l'hôte (`credentials_api_retention_purge_schedule: "20 3 * * *"`,
`credentials_api_retention_purge_enabled: true`) qui exécute, **depuis le conteneur**,
`POST http://127.0.0.1:5000/api/admin/credentials/purge-expired?apply=true` avec
`X-Forwarded-Groups: {{ pomeguac_admin_group }}`, journal `/var/log/pomeguac-credentials-purge.log`.
Sans `apply=true`, l'endpoint simule et liste. Le port n'étant pas publié, l'endpoint
n'est pas joignable de l'extérieur par ce chemin (il n'est pas dans `pomeguac_api_routes`).

## Tests

Voir [`TESTING.md`](TESTING.md) : `test_routes.py` (119 tests, stockage et bases
mockés) et `test_credentials_api.py` (10 tests unitaires purs) ; `pytest.ini` pose
`CREDAPI_SKIP_BOOTSTRAP=1` et les secrets factices.

## Documentation liée

| Sujet | Document |
|---|---|
| Guide administrateur (ce qu'on fait via l'UI/API) | `environments/prod/docs/04-modules/credentials-api/ADMIN.md` |
| Parcours utilisateur | `environments/prod/docs/04-modules/credentials-api/UTILISATEUR.md` |
| Synchro RDWeb ↔ Guacamole | `environments/prod/docs/04-modules/credentials-api/RDWEB-SYNC.md` |
| Rôle Ansible | `ansible/roles/pomeguac_credentials_api/README.md` |
| Historique | `CHANGELOG.md` |

## Sources

`app.py`, `config.py`, `auth.py`, `db.py`, `credential_store.py`, `openbao_store.py`,
`guacamole.py`, `guac_params.py`, `rdweb.py`, `routes/__init__.py`, `routes/*.py`,
`docker-compose.yml`, `Dockerfile`, `pytest.ini`, `openapi.yaml` ;
`ansible/roles/pomeguac_credentials_api/{defaults/main.yml,tasks/main.yml,tasks/deploy.yml}`,
`ansible/deploy-core.yml`, `ansible/roles/pomeguac_config/templates/dot_env.j2`,
`ansible/roles/pomeguac_haproxy/templates/haproxy.cfg.j2`,
`ansible/inventory/group_vars/all/main.yml` (`pomeguac_api_routes`, `pomeguac_rdweb_*`,
`pomeguac_guacamole_*`, `pomeguac_portal_*`).
