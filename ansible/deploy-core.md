# deploy-core.yml

Deploie le coeur du portail : infrastructure Docker, certificats TLS, `.env`,
HAProxy (+ `portal-web`), oauth2-proxy + Redis, la base Postgres du portail,
`credentials-api` et l'agent unifié (+ `api-v2`, agrégateur, core only).

C'est le playbook qui **genere les secrets** (`.generated_secrets` sur le cœur) et
rend le `.env` du cœur ; les `deploy-<service>.yml` exigent qu'il ait tourne une
fois (`tasks/assert_env_exists.yml`). Il n'est **pas** le seul a rendre le `.env` :
tout playbook qui inclut `sportal_config` (`deploy-guacamole`, `-oidcwarden`,
`-openbao`, `-bastion`, `-intranet-proxy`, `satellite.yml`, …) le re-rend sur sa
cible a chaque run (`sportal_config/tasks/main.yml` → `env.yml`). L'en-tete de
`deploy-core.yml:5-6` (« le SEUL qui genere le .env ») est perime.

| | |
|---|---|
| **Hotes cibles** | groupe `sportal` (par defaut `portal-core.example.lan` / 10.0.1.85) |
| **Become** | `true` |
| **Roles** | `sportal_common`, `sportal_config`, `sportal_certs`, `sportal_haproxy`, `sportal_oauth2_proxy`, `sportal_portal_db`, `sportal_credentials_api`, `sportal_agent` |
| **Template AWX** | `Portail - Deploy Core` |

## Ce qu'il fait

1. **`sportal_common`** — reseau Docker `sportal-net`, CA bundle (`/data/certs/ca-bundle.crt`), login ghcr.io, cron de purge des images Docker
2. **`sportal_config`** — synchronisation du projet depuis le controleur (clone git en repli), generation des secrets manquants dans
   `.generated_secrets`, rendu du `.env` depuis `dot_env.j2`. Ne deploie plus
   aucun conteneur applicatif lui-meme — chaque service a son role dedie
   (ci-dessous) — mais retire `portal-api`/`portal-nginx` s'ils traînent
   (legacy, absorbes/remplaces)
3. **`sportal_certs`** — copie cert + cle wildcard vers `/data/certs/` (le PEM
   concatene `haproxy.pem` est produit par `sportal_haproxy`, `tasks/deploy.yml`)
4. **`sportal_haproxy`** — rendu `haproxy.cfg` depuis le template, validation
   container ephemere, deploy HAProxy **et `portal-web`** (statique), reload sur
   changement
5. **`sportal_oauth2_proxy`** — rendu `oauth2-proxy.cfg`, deploy oauth2-proxy +
   Redis, rendu du `config.json` du portail (le sous-systeme nginx-apps a ete
   retire le 24/09/2026, cf. `roles/sportal_oauth2_proxy/tasks/generate_configs.yml`)
6. **`sportal_portal_db`** — base Postgres dediee (`sportal-postgres`), avant
   `credentials-api` (sa connexion par defaut pointe ici)
7. **`sportal_credentials_api`** — API du portail : identifiants, connexions,
   catalogue, RDWeb (a absorbe l'ancien `portal-api` Node)
8. **`sportal_agent`** — agent unifie (meme image sur toutes les VMs) et,
   uniquement sur le cœur, l'agrégateur `api-v2`

## Tags

| Tag | Effet |
|---|---|
| (aucun) | Tout executer |
| `config` | Role `sportal_config` uniquement (regen `.env` seul, ne redeploie plus rien d'applicatif) |
| `certs` | Role `sportal_certs` uniquement |
| `haproxy` | Role `sportal_haproxy` uniquement (HAProxy + `portal-web`, regen cfg + reload) |
| `oauth2_proxy` | Role `sportal_oauth2_proxy` uniquement |
| `portal_db` | Role `sportal_portal_db` uniquement |
| `credentials_api` | Role `sportal_credentials_api` uniquement |
| `agent` | Role `sportal_agent` uniquement (`agent` partout, `api-v2` sur le cœur seul) |
| `deploy` | Tous les roles marques `deploy` (tous, sauf `sportal_common` qui est `always`) |
| `always` | Role `sportal_common` (toujours execute) |

## Variables obligatoires

| Variable | Emplacement | Role |
|---|---|---|
| `sportal_domain` | `all/main.yml` | Domaine principal (FQDN, cookies, SANs) |
| `sportal_keycloak_issuer` | `all/main.yml` | URL issuer OIDC |
| `sportal_portal_hostname` | `all/main.yml` | FQDN du portail (callback oauth2) |
| `sportal_tls_cert_src_path` | `host_vars/<host>.yml` | Chemin source cert wildcard (sur le controleur) |
| `sportal_tls_key_src_path` | `host_vars/<host>.yml` | Chemin source cle privee (sur le controleur) |
| `sportal_oidc_client_secret` | `all/secrets.yml` | Secret du client oauth2-proxy |
| `sportal_config_git_token` | `all/secrets.yml` | PAT GitHub pour le `git clone` de **repli** (le chemin nominal est le rsync depuis le controleur, `sportal_config/tasks/checkout.yml`) |

## Secrets auto-generes

Si non renseignes dans `all/secrets.yml`, generes au premier run et persistes dans
`/data/sportal/environments/prod/.generated_secrets` sur le core :

- `sportal_cookie_secret` — cookie encryption oauth2-proxy (stabilite inter-deploy cruciale)
- `sportal_redis_password` — AUTH Redis session store
- `sportal_guacamole_db_password`, `sportal_guacamole_admin_password`
- `sportal_credentials_encryption_key`, `sportal_json_secret_key`
- `sportal_keycloak_admin_password`, `sportal_keycloak_db_password`
- `sportal_headplane_cookie_secret`
- `sportal_syncin_*`
- `sportal_oidcwarden_admin_token`
- `sportal_linshare_db_password`, `sportal_linshare_mongo_password`
- `sportal_intranet_proxy_shared_secret`

## Prerequis certificats

Les certs wildcard doivent exister **sur le controleur Ansible** aux chemins
declares dans `host_vars/<host>.yml` :

```yaml
sportal_tls_cert_src_path: /data/certs/wildcard.example.com.crt
sportal_tls_key_src_path:  /data/certs/wildcard.example.com.key
```

Sur AWX, `/data/certs` est monte dans l'EE `awx-task` (volume bind). Injection via
credential `EXAMPLE - TLS Wildcard Cert`.

## Exemples CLI

```bash
# Deploiement core complet
ansible-playbook ansible/deploy-core.yml

# Regenerer .env uniquement (ne redeploie plus rien d'applicatif)
ansible-playbook ansible/deploy-core.yml --tags config

# Redeployer credentials-api (apres modif du code ou d'une variable sportal_*)
ansible-playbook ansible/deploy-core.yml --tags credentials_api

# Reload HAProxy apres edit de haproxy.cfg.j2
ansible-playbook ansible/deploy-core.yml --tags haproxy

# Upgrade oauth2-proxy (apres bump sportal_oauth2_proxy_version)
ansible-playbook ansible/deploy-core.yml --tags oauth2_proxy

# Dry-run avec diff
ansible-playbook ansible/deploy-core.yml --check --diff
```

## Lancer depuis AWX

Job Template **`Portail - Deploy Core`** :

- **Inventory** : `sportal`
- **Limit** : `portal-core.example.lan` (ou laisser vide pour le groupe `sportal`)
- **Credentials** : `ssh-portail-root`, `EXAMPLE - TLS Wildcard Cert` (pas d'ansible-vault dans ce depot, principe 7 ; templates AWX non verifiables depuis le depot)
- **Job Tags** : vide pour tout, `haproxy` / `oauth2_proxy` / `config` pour ciblage
- **Extra Vars** : vide en operation normale

## Ordre des operations (et gotchas)

- `sportal_config` genere `.env` AVANT les roles applicatifs : si tu modifies
  uniquement un template haproxy, lance avec `--tags haproxy` sinon `.env` serait
  regenere inutilement.
- Chaque role applicatif gere son propre `recreate` — plus de handler centralise
  dans `sportal_config` depuis que celui-ci ne deploie plus rien lui-meme.
  `sportal_credentials_api` et `sportal_agent` recreent leur conteneur a
  CHAQUE run (`recreate: always`) ; `sportal_haproxy` ne recree que si sa
  config rendue a change (`recreate: auto` sinon).
- HAProxy valide la config dans un container ephemere avant de recharger (fail fast).
- Apres deploy core, penser a lancer `configure-keycloak.yml` si les hostnames ou
  redirect URIs ont change (un `--tags keycloak-clients` ne restreint rien, cf.
  [configure-keycloak.md](configure-keycloak.md#tags)).

## Dependances

- Role `sportal_common` — voir [roles/sportal_common/README.md](roles/sportal_common/README.md)
- Role `sportal_config` — voir [roles/sportal_config/README.md](roles/sportal_config/README.md)
- Role `sportal_certs` — voir [roles/sportal_certs/README.md](roles/sportal_certs/README.md)
- Role `sportal_haproxy` — voir [roles/sportal_haproxy/README.md](roles/sportal_haproxy/README.md)
- Role `sportal_oauth2_proxy` — voir [roles/sportal_oauth2_proxy/README.md](roles/sportal_oauth2_proxy/README.md)
- Role `sportal_credentials_api` — voir [roles/sportal_credentials_api/README.md](roles/sportal_credentials_api/README.md)
- Role `sportal_agent` — voir [roles/sportal_agent/README.md](roles/sportal_agent/README.md)
