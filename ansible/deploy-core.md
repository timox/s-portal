# deploy-core.yml

Deploie le coeur du portail : infrastructure Docker, certificats TLS, `.env`,
HAProxy (+ `portal-web`), oauth2-proxy + Redis, la base Postgres du portail,
`credentials-api` et l'agent unifié (+ `api-v2`, agrégateur, core only).

C'est le playbook qui **genere les secrets** (`.generated_secrets` sur le cœur) et
rend le `.env` du cœur ; les `deploy-<service>.yml` exigent qu'il ait tourne une
fois (`tasks/assert_env_exists.yml`). Il n'est **pas** le seul a rendre le `.env` :
tout playbook qui inclut `pomeguac_config` (`deploy-guacamole`, `-oidcwarden`,
`-openbao`, `-bastion`, `-intranet-proxy`, `satellite.yml`, …) le re-rend sur sa
cible a chaque run (`pomeguac_config/tasks/main.yml` → `env.yml`). L'en-tete de
`deploy-core.yml:5-6` (« le SEUL qui genere le .env ») est perime.

| | |
|---|---|
| **Hotes cibles** | groupe `pomeguac` (par defaut `portal-core.example.lan` / 10.0.1.85) |
| **Become** | `true` |
| **Roles** | `pomeguac_common`, `pomeguac_config`, `pomeguac_certs`, `pomeguac_haproxy`, `pomeguac_oauth2_proxy`, `pomeguac_portal_db`, `pomeguac_credentials_api`, `pomeguac_agent` |
| **Template AWX** | `Portail - Deploy Core` |

## Ce qu'il fait

1. **`pomeguac_common`** — reseau Docker `pomeguac-net`, CA bundle (`/data/certs/ca-bundle.crt`), login ghcr.io, cron de purge des images Docker
2. **`pomeguac_config`** — synchronisation du projet depuis le controleur (clone git en repli), generation des secrets manquants dans
   `.generated_secrets`, rendu du `.env` depuis `dot_env.j2`. Ne deploie plus
   aucun conteneur applicatif lui-meme — chaque service a son role dedie
   (ci-dessous) — mais retire `portal-api`/`portal-nginx` s'ils traînent
   (legacy, absorbes/remplaces)
3. **`pomeguac_certs`** — copie cert + cle wildcard vers `/data/certs/` (le PEM
   concatene `haproxy.pem` est produit par `pomeguac_haproxy`, `tasks/deploy.yml`)
4. **`pomeguac_haproxy`** — rendu `haproxy.cfg` depuis le template, validation
   container ephemere, deploy HAProxy **et `portal-web`** (statique), reload sur
   changement
5. **`pomeguac_oauth2_proxy`** — rendu `oauth2-proxy.cfg`, deploy oauth2-proxy +
   Redis, rendu du `config.json` du portail (le sous-systeme nginx-apps a ete
   retire le 24/09/2026, cf. `roles/pomeguac_oauth2_proxy/tasks/generate_configs.yml`)
6. **`pomeguac_portal_db`** — base Postgres dediee (`pomeguac-postgres`), avant
   `credentials-api` (sa connexion par defaut pointe ici)
7. **`pomeguac_credentials_api`** — API du portail : identifiants, connexions,
   catalogue, RDWeb (a absorbe l'ancien `portal-api` Node)
8. **`pomeguac_agent`** — agent unifie (meme image sur toutes les VMs) et,
   uniquement sur le cœur, l'agrégateur `api-v2`

## Tags

| Tag | Effet |
|---|---|
| (aucun) | Tout executer |
| `config` | Role `pomeguac_config` uniquement (regen `.env` seul, ne redeploie plus rien d'applicatif) |
| `certs` | Role `pomeguac_certs` uniquement |
| `haproxy` | Role `pomeguac_haproxy` uniquement (HAProxy + `portal-web`, regen cfg + reload) |
| `oauth2_proxy` | Role `pomeguac_oauth2_proxy` uniquement |
| `portal_db` | Role `pomeguac_portal_db` uniquement |
| `credentials_api` | Role `pomeguac_credentials_api` uniquement |
| `agent` | Role `pomeguac_agent` uniquement (`agent` partout, `api-v2` sur le cœur seul) |
| `deploy` | Tous les roles marques `deploy` (tous, sauf `pomeguac_common` qui est `always`) |
| `always` | Role `pomeguac_common` (toujours execute) |

## Variables obligatoires

| Variable | Emplacement | Role |
|---|---|---|
| `pomeguac_domain` | `all/main.yml` | Domaine principal (FQDN, cookies, SANs) |
| `pomeguac_keycloak_issuer` | `all/main.yml` | URL issuer OIDC |
| `pomeguac_portal_hostname` | `all/main.yml` | FQDN du portail (callback oauth2) |
| `pomeguac_tls_cert_src_path` | `host_vars/<host>.yml` | Chemin source cert wildcard (sur le controleur) |
| `pomeguac_tls_key_src_path` | `host_vars/<host>.yml` | Chemin source cle privee (sur le controleur) |
| `pomeguac_oidc_client_secret` | `all/secrets.yml` | Secret du client oauth2-proxy |
| `pomeguac_config_git_token` | `all/secrets.yml` | PAT GitHub pour le `git clone` de **repli** (le chemin nominal est le rsync depuis le controleur, `pomeguac_config/tasks/checkout.yml`) |

## Secrets auto-generes

Si non renseignes dans `all/secrets.yml`, generes au premier run et persistes dans
`/data/pomeguac/environments/prod/.generated_secrets` sur le core :

- `pomeguac_cookie_secret` — cookie encryption oauth2-proxy (stabilite inter-deploy cruciale)
- `pomeguac_redis_password` — AUTH Redis session store
- `pomeguac_guacamole_db_password`, `pomeguac_guacamole_admin_password`
- `pomeguac_credentials_encryption_key`, `pomeguac_json_secret_key`
- `pomeguac_keycloak_admin_password`, `pomeguac_keycloak_db_password`
- `pomeguac_headplane_cookie_secret`
- `pomeguac_syncin_*`
- `pomeguac_oidcwarden_admin_token`
- `pomeguac_linshare_db_password`, `pomeguac_linshare_mongo_password`
- `pomeguac_intranet_proxy_shared_secret`

## Prerequis certificats

Les certs wildcard doivent exister **sur le controleur Ansible** aux chemins
declares dans `host_vars/<host>.yml` :

```yaml
pomeguac_tls_cert_src_path: /data/certs/wildcard.example.com.crt
pomeguac_tls_key_src_path:  /data/certs/wildcard.example.com.key
```

Sur AWX, `/data/certs` est monte dans l'EE `awx-task` (volume bind). Injection via
credential `EXAMPLE - TLS Wildcard Cert`.

## Exemples CLI

```bash
# Deploiement core complet
ansible-playbook ansible/deploy-core.yml

# Regenerer .env uniquement (ne redeploie plus rien d'applicatif)
ansible-playbook ansible/deploy-core.yml --tags config

# Redeployer credentials-api (apres modif du code ou d'une variable pomeguac_*)
ansible-playbook ansible/deploy-core.yml --tags credentials_api

# Reload HAProxy apres edit de haproxy.cfg.j2
ansible-playbook ansible/deploy-core.yml --tags haproxy

# Upgrade oauth2-proxy (apres bump pomeguac_oauth2_proxy_version)
ansible-playbook ansible/deploy-core.yml --tags oauth2_proxy

# Dry-run avec diff
ansible-playbook ansible/deploy-core.yml --check --diff
```

## Lancer depuis AWX

Job Template **`Portail - Deploy Core`** :

- **Inventory** : `pomeguac`
- **Limit** : `portal-core.example.lan` (ou laisser vide pour le groupe `pomeguac`)
- **Credentials** : `ssh-portail-root`, `EXAMPLE - TLS Wildcard Cert` (pas d'ansible-vault dans ce depot, principe 7 ; templates AWX non verifiables depuis le depot)
- **Job Tags** : vide pour tout, `haproxy` / `oauth2_proxy` / `config` pour ciblage
- **Extra Vars** : vide en operation normale

## Ordre des operations (et gotchas)

- `pomeguac_config` genere `.env` AVANT les roles applicatifs : si tu modifies
  uniquement un template haproxy, lance avec `--tags haproxy` sinon `.env` serait
  regenere inutilement.
- Chaque role applicatif gere son propre `recreate` — plus de handler centralise
  dans `pomeguac_config` depuis que celui-ci ne deploie plus rien lui-meme.
  `pomeguac_credentials_api` et `pomeguac_agent` recreent leur conteneur a
  CHAQUE run (`recreate: always`) ; `pomeguac_haproxy` ne recree que si sa
  config rendue a change (`recreate: auto` sinon).
- HAProxy valide la config dans un container ephemere avant de recharger (fail fast).
- Apres deploy core, penser a lancer `configure-keycloak.yml` si les hostnames ou
  redirect URIs ont change (un `--tags keycloak-clients` ne restreint rien, cf.
  [configure-keycloak.md](configure-keycloak.md#tags)).

## Dependances

- Role `pomeguac_common` — voir [roles/pomeguac_common/README.md](roles/pomeguac_common/README.md)
- Role `pomeguac_config` — voir [roles/pomeguac_config/README.md](roles/pomeguac_config/README.md)
- Role `pomeguac_certs` — voir [roles/pomeguac_certs/README.md](roles/pomeguac_certs/README.md)
- Role `pomeguac_haproxy` — voir [roles/pomeguac_haproxy/README.md](roles/pomeguac_haproxy/README.md)
- Role `pomeguac_oauth2_proxy` — voir [roles/pomeguac_oauth2_proxy/README.md](roles/pomeguac_oauth2_proxy/README.md)
- Role `pomeguac_credentials_api` — voir [roles/pomeguac_credentials_api/README.md](roles/pomeguac_credentials_api/README.md)
- Role `pomeguac_agent` — voir [roles/pomeguac_agent/README.md](roles/pomeguac_agent/README.md)
