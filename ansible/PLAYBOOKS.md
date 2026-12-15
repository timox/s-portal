# Référence des playbooks et tags

Détails d'utilisation de chaque playbook et de la composition par tags.

- Index résumé : [`README.md`](README.md#index-des-playbooks)
- Documentation par rôle : `roles/<role>/README.md`

---

## Sommaire

- [Playbooks de déploiement](#playbooks-de-déploiement)
  - [`site.yml`](#siteyml)
  - [`provision.yml`](#provisionyml)
  - [`deploy-core.yml`](#deploy-coreyml)
  - [`satellite.yml`](#satelliteyml)
  - [`deploy-<service>.yml`](#deploy-serviceyml)
  - [`deploy-dns-records.yml` et `deploy-acme-client.yml`](#deploy-dns-recordsyml-et-deploy-acme-clientyml)
  - [`configure-keycloak.yml`](#configure-keycloakyml)
  - [`backup.yml`](#backupyml)
  - [`manage.yml`](#manageyml)
- [Référence des tags](#référence-des-tags)
- [Composition — exemples de commandes](#composition--exemples-de-commandes)

---

## Playbooks de déploiement

### `site.yml`

Déploiement séquentiel complet depuis une VM vierge. Enchaîne :

1. **Provisionnement OS** (paquets, Docker, sysctl, répertoires `/data`)
2. **Déploiement certificats TLS**
3. **`deploy-core.yml`** (import) : checkout git, secrets auto-générés,
   génération `.env`, déploiement HAProxy + oauth2-proxy + portal + creds-api
4. **Configuration Keycloak** (optionnel, si `pomeguac_keycloak_admin_password` est fourni)
5. **Crons de backup**

Les services optionnels (Guacamole, LinShare, Headscale, …) ne sont **pas**
déployés par `site.yml` — utiliser le playbook dédié.

```bash
# Déploiement complet depuis zéro
ansible-playbook ansible/site.yml -i ansible/inventory/hosts.yml

# Dry-run
ansible-playbook ansible/site.yml --check --diff

# Avec config Keycloak (clients OIDC créés via API)
ansible-playbook ansible/site.yml \
  -e "pomeguac_keycloak_admin_password=XXX"

# Stage uniquement (provision / certs / config / deploy / backup)
ansible-playbook ansible/site.yml --tags provision
ansible-playbook ansible/site.yml --tags certs
ansible-playbook ansible/site.yml --tags config
```

### `provision.yml`

Exécute uniquement `pomeguac_host`, sur `pomeguac:pomeguac_satellites` (cœur et
satellites). `site.yml --tags provision` fait la même chose sur le seul cœur.

```bash
ansible-playbook ansible/provision.yml -i ansible/inventory/hosts.yml

# Sysctl uniquement
ansible-playbook ansible/provision.yml --tags sysctl

# Paquets apt uniquement
ansible-playbook ansible/provision.yml --tags packages
```

### `deploy-core.yml`

Déploie le cœur du portail. C'est le playbook qui **génère les secrets**
(`pomeguac_config/tasks/secrets.yml`, persistés dans `.generated_secrets` sur le
cœur) et rend le `.env` du cœur ; les `deploy-<service>.yml` exigent qu'il ait
tourné une fois (`tasks/assert_env_exists.yml`, `load_generated_secrets.yml`).
Il n'est **pas** le seul à rendre le `.env` : tout playbook qui inclut
`pomeguac_config` (`deploy-guacamole`, `-oidcwarden`, `-openbao`, `-pingvin`,
`-bastion`, `-intranet-proxy`,
`satellite.yml`, …) re-rend le `.env` **de sa cible** à chaque run
(`pomeguac_config/tasks/main.yml` inclut `env.yml` sous les tags `prep`/`deploy`).
Les satellites lisent les secrets du cœur par `slurp + delegate_to`.

Rôles : `pomeguac_common` → `pomeguac_config` → `pomeguac_certs` →
`pomeguac_haproxy` → `pomeguac_oauth2_proxy` → `pomeguac_portal_db` →
`pomeguac_credentials_api` → `pomeguac_agent`.

```bash
ansible-playbook ansible/deploy-core.yml -i ansible/inventory/hosts.yml

# .env uniquement (sans déployer)
ansible-playbook ansible/deploy-core.yml --tags config

# Un seul service core
ansible-playbook ansible/deploy-core.yml --tags haproxy
ansible-playbook ansible/deploy-core.yml --tags oauth2_proxy
```

### `satellite.yml`

Provisionne et déploie un service sur une VM satellite dédiée. Le play commun
cible le méta-groupe `pomeguac_satellites` ; les plays de service ciblent
`pomeguac_pingvin`,
`pomeguac_oidcwarden`, `pomeguac_guacamole` (+ drive-scan,
guac-agent), `pomeguac_openbao`, `pomeguac_bastion_guac`.

**Prérequis** :

- VM déclarée dans `inventory/hosts.yml` sous le bon groupe
- `host_vars/portal-core.example.lan.yml` renseigné avec `pomeguac_<service>_backend_host`
  (voir `host_vars/portal-core.example.lan.yml.example`)
- `deploy-core.yml` déjà exécuté sur le core (les secrets viennent de là)

```bash
# Déployer un satellite (provision + certs + service)
ansible-playbook ansible/satellite.yml --limit portal-sat2.example.lan

# Dry-run
ansible-playbook ansible/satellite.yml --limit portal-sat2.example.lan --check --diff

# Tous les satellites
ansible-playbook ansible/satellite.yml -i ansible/inventory/hosts.yml

# Étapes individuelles (tags)
ansible-playbook ansible/satellite.yml --limit portal-sat2.example.lan --tags provision
ansible-playbook ansible/satellite.yml --limit portal-sat2.example.lan --tags certs

# Après déploiement satellite : mettre à jour HAProxy sur le core
ansible-playbook ansible/deploy-core.yml --tags haproxy
```

#### Options opérationnelles (extra-vars)

`pomeguac_<service>_recreate` — force `docker compose --force-recreate`
(containers recréés, volumes préservés) :

```bash
ansible-playbook ansible/satellite.yml --limit portal-sat1.example.lan \
  -e pomeguac_guacamole_recreate=always
```

Disponible sur les rôles des plays satellites : `guacamole`, `oidcwarden`, `openbao`, `pingvin`, `bastion_guac`, `guacamole_drive_scan`.

`pomeguac_<service>_wipe_data` — **DESTRUCTIF**. Down + wipe data dirs.
Backup `pg_dumpall` + `mongodump` exécuté avant par défaut vers
`pomeguac_<service>_backup_dir`.

```bash
# Reset Guacamole .86 avec backup
ansible-playbook ansible/satellite.yml --limit portal-sat1.example.lan \
  -e pomeguac_guacamole_wipe_data=true

# Reset LinShare sans backup
ansible-playbook ansible/satellite.yml --limit portal-sat1.example.lan \
  -e pomeguac_guacamole_wipe_data=true
```

Disponible sur : `guacamole`.

### `deploy-<service>.yml`

Un playbook par service optionnel, autonome. Ceux qui incluent `pomeguac_config`
(la quasi-totalité, cf. `grep -l pomeguac_config ansible/deploy-*.yml`)
**re-rendent le `.env` de la cible** ; `deploy-syslog.yml` et les
trois `deploy-guacamole-*-ext.yml` ne l'incluent pas et consomment le `.env` existant.

Liste complète dans l'[index des playbooks](README.md#index-des-playbooks).

```bash
ansible-playbook ansible/deploy-guacamole.yml
ansible-playbook ansible/deploy-oidcwarden.yml
ansible-playbook ansible/deploy-syslog.yml         # core only
ansible-playbook ansible/deploy-intranet-proxy.yml
ansible-playbook ansible/deploy-antibot.yml         # core only, secrets OpenBao apps/antibot
```


### `deploy-dns-records.yml` et `deploy-acme-client.yml`

| Playbook | Cible | Ce qu'il touche |
|---|---|---|
| `deploy-dns-records.yml` | `localhost` (contrôleur) | Enregistrements `pomeguac_dns_records` des zones AD, par `nsupdate -g` (rôle `pomeguac_dns_record`) ; écriture seulement en cas d'écart, `--check` = lecture seule |
| `deploy-acme-client.yml` | `pomeguac:pomeguac_satellites`, à limiter par `--limit` | Hôtes qui déclarent `pomeguac_acme_client_certs` : CNAME de défi dans l'AD, `lego`, défi DNS-01, minuteur de renouvellement (rôle `pomeguac_acme_client`) ; sans effet ailleurs |

### `configure-keycloak.yml`

Configure le realm + les clients OIDC dans Keycloak via l'API admin. **Autonome,
ne dépend pas de Docker** (cible `localhost`, lance des requêtes HTTPS vers
le serveur Keycloak).

```bash
ansible-playbook ansible/configure-keycloak.yml \
  -e "pomeguac_keycloak_admin_password=XXX"

```

Pas de filtrage par client : aucun tag `client_*` n'existe, et
`configure-keycloak.yml` inclut `tasks/configure.yml` avec `apply: tags: always`
— tout le fichier s'exécute quels que soient les `--tags`.

### `backup.yml`

Installe les scripts `backup-*.sh` sur la VM cible + configure les crons
(via `cron` module). Les crons des services optionnels (oidcwarden,
…) ne sont activés que si `pomeguac_deploy_<service>: true`.

```bash
# Tous les crons
ansible-playbook ansible/backup.yml

# Surcharger rétention
ansible-playbook ansible/backup.yml \
  -e "pomeguac_backup_retention_days=60"

# Changer le schedule Guacamole
ansible-playbook ansible/backup.yml \
  -e "pomeguac_backup_guacamole_cron='0 3 * * *'"

# Exécution immédiate des backups (en plus de l'install cron)
ansible-playbook ansible/backup.yml --tags run_backup
```

### `manage.yml`

Lifecycle des services. Action ET service cible sont déduits des tags.

**Périmètre : le cœur seulement.** `manage.yml` a `hosts: pomeguac`
(`manage.yml:71`). `--limit` restreint, il n'élargit jamais : `--limit portal-sat1.example.lan`
ne sélectionne aucun hôte. Les tags de service `guacamole`,
`oidcwarden` existent dans `pomeguac_manage_service_map`
mais désignent des projets compose qui vivent sur des **satellites** : lancés
depuis `manage.yml`, ils s'exécutent sur le cœur, où le projet n'existe pas.
Pour un satellite : rejouer `deploy-<service>.yml` (ou `satellite.yml --limit <vm>`),
ou `docker compose` sur la VM.

```bash
# Stacks du cœur
ansible-playbook ansible/manage.yml --tags "restart,haproxy"
ansible-playbook ansible/manage.yml --tags "restart,oauth2_proxy"
ansible-playbook ansible/manage.yml --tags "logs,credentials_api"
ansible-playbook ansible/manage.yml --tags "clean,intranet_proxy"   # destroy + redeploy
ansible-playbook ansible/manage.yml --tags "destroy,antibot"         # ⚠ supprime volumes
ansible-playbook ansible/manage.yml --tags "destroy_all"            # ⚠ reset complet du cœur (pause 10s)
ansible-playbook ansible/manage.yml --tags "info"
ansible-playbook ansible/manage.yml --tags "status"
ansible-playbook ansible/manage.yml --tags "prune"

# Désactiver la pause destroy_all (CI)
ansible-playbook ansible/manage.yml --tags "destroy_all" \
  -e "pomeguac_manage_destroy_pause=0"

# Service satellite : pas manage.yml
ansible-playbook ansible/deploy-guacamole.yml -e pomeguac_guacamole_recreate=always
ssh root@10.0.1.88 'cd /data/pomeguac/environments/prod/oidcwarden && docker compose logs --tail 100'
```

> `syslog` n'est pas un service `manage.yml` : `pomeguac_syslog` déploie
> `rsyslog` natif (systemd), pas un container. Lifecycle via `systemctl restart rsyslog`
> ou ré-exécution de `deploy-syslog.yml`.

---

## Référence des tags

### Tags d'action (`manage.yml`)

| Tag | Action | Service requis | Description |
|-----|--------|----------------|-------------|
| `stop` | Arrête | Oui | `docker_compose_v2 state=stopped` |
| `restart` | Redémarre | Oui | `docker_compose_v2 state=restarted` |
| `clean` | Détruit + redéploie | Oui | suppression containers puis up |
| `destroy` | Détruit | Oui | containers + volumes (⚠ données perdues) |
| `destroy_all` | Détruit tout | Non | toutes les stacks avec pause 10s |
| `info` | État global | Non | services + réseaux + URLs |
| `status` | Containers actifs | Non | `docker ps` filtré |
| `prune` | Purge | Non | images dangling + conteneurs arrêtés + réseaux inutilisés + cache de build (pas les volumes) |
| `logs` | Logs | Oui | `docker compose logs --tail 100` |

### Tags de service

| Tag | Service | Type |
|-----|---------|------|
| `haproxy` | HAProxy | core |
| `oauth2_proxy` | oauth2-proxy | core |
| `portal_db` | pomeguac-postgres | core |
| `credentials_api` | credentials-api | core |
| `agent` | agent + api-v2 (core only) | core |
| `guacamole` | Guacamole | optionnel — **satellite `.86`**, hors de portée de `manage.yml` |
| `oidcwarden` | OIDCWarden | optionnel — **satellite `.88`**, hors de portée |
| `intranet_proxy` | Intranet Proxy | optionnel |
| `keycloak` | Keycloak local | standalone |

> `portal_db` et `agent` sont des tags de `deploy-core.yml`, pas des services
> `manage.yml` : ils ne figurent pas dans `pomeguac_manage_service_map`.

> Les underscores sont convertis en tirets pour matcher les noms compose
> (`oauth2_proxy` → `oauth2-proxy`).

### Tags transversaux (`site.yml`, `provision.yml`, `deploy-core.yml`)

| Tag | Rôles concernés | Description |
|-----|-----------------|-------------|
| `provision` | `pomeguac_host` | OS, Docker, sysctl, répertoires |
| `certs` | `pomeguac_certs` | Certificats TLS |
| `config` | `pomeguac_config` (env) | Génération `.env` uniquement |
| `deploy` | `pomeguac_config` + services core | `.env` + déploiement services |
| `backup` | `pomeguac_backup` | Install crons backup |
| `run_backup` | `pomeguac_backup` | Exécution immédiate des backups |
| `packages` | `pomeguac_host/packages.yml` | apt uniquement |
| `sysctl` | `pomeguac_host/sysctl.yml` | kernel params |
| `directories` | `pomeguac_host/directories.yml` | `/data` |

---

## Composition — exemples de commandes

```bash
# Premier déploiement complet
ansible-playbook ansible/site.yml -i ansible/inventory/hosts.yml

# Déployer un satellite déjà inventorié
ansible-playbook ansible/satellite.yml --limit portal-sat4.example.lan

# Rotation cert TLS
ansible-playbook ansible/site.yml --tags certs --diff
# puis redémarrer HAProxy
ansible-playbook ansible/manage.yml --tags "restart,haproxy"

# Bump version d'un service : la valeur se change dans l'INVENTAIRE (principe 0),
# puis le playbook du service re-rend le .env et redéploie
ansible-playbook ansible/deploy-oidcwarden.yml

# Audit "qu'est-ce qui tourne ?"
ansible-playbook ansible/manage.yml --tags info

# Test idempotence (3 runs successifs)
for i in 1 2 3; do
  ansible-playbook ansible/site.yml --check --diff | grep -E "changed|ok"
done
```
