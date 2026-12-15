# pomeguac_keycloak

Déploie Keycloak (Identity Provider) en standalone et/ou configure ses
clients OIDC via l'API admin. **Deux modes d'usage** :

1. **Standalone** (rare) : `pomeguac_deploy_keycloak: true` — le rôle déploie
   un container Keycloak local sur le core. Utilisé pour les POC / dev.
2. **Configuration** (commun) : le playbook `configure-keycloak.yml` cible un
   Keycloak externe et crée/synchronise les clients OIDC (oauth2-proxy,
   guacamole, linshare, pingvin-share, oidcwarden, headscale, headplane,
   sync-in, etherpad) + les mappers `groups`, `email`, `preferred_username`.
   `portal-api` et `grafana` ne sont **pas** gérés ici — voir plus bas.

Le mode configuration est **autonome** (cible `localhost`, n'a pas de
dépendance Docker). Voir [`../../PLAYBOOKS.md`](../../PLAYBOOKS.md#configure-keycloakyml).

## Variables principales

| Variable | Défaut | Description |
|----------|--------|-------------|
| `pomeguac_deploy_keycloak` | `false` | Active le déploiement standalone |
| `pomeguac_keycloak_issuer` | — | URL issuer OIDC (`https://kc.X/realms/portal`) |
| `pomeguac_keycloak_admin_password` | — | Mot de passe admin (extra-var pour configure) |
| `pomeguac_keycloak_realm` | dérivé de `issuer` | Nom du realm |
| `pomeguac_keycloak_version` | `26.0.7` | Image Docker |
| `keycloak_readiness_timeout` | `300` | Timeout du readiness check (s) |
| `keycloak_readiness_delay` | `10` | Délai entre tentatives (s) |
| `keycloak_readiness_retries` | `30` | Nombre de tentatives |

Variables transverses (domaine, ports, hostnames) dans
[`inventory/group_vars/all/main.yml`](../../inventory/group_vars/all/main.yml).

## Tags

| Tag | Description |
|-----|-------------|
| `keycloak` | Toutes les tâches |
| `keycloak-validate` | Validation des inputs |
| `keycloak-deploy` | Déploiement compose |
| `keycloak-readiness` | Readiness check uniquement |
| `keycloak-remove` | Suppression |
| `keycloak-configure` | Configuration via API (`tasks/configure.yml`, tag `never` dans `main.yml`) ; sous-tags `keycloak-realm`, `keycloak-scopes`, `keycloak-ldap`, `keycloak-clients`, `keycloak-test-users`, `keycloak-service-accounts`. Via `configure-keycloak.yml`, l'`include_role` applique `tags: always` : tout `configure.yml` s'exécute, les sous-tags ne filtrent rien |

## Readiness check

Le rôle interroge l'endpoint OIDC discovery :

```
GET {{ pomeguac_keycloak_issuer }}/.well-known/openid-configuration
```

Vérifie : HTTP 200, JSON valide, champ `issuer` correspondant à
`pomeguac_keycloak_issuer`.

---

## Scripts colocalisés

Les scripts de **backup** et **restauration** Keycloak sont déposés sur la
VM cible par le rôle `pomeguac_backup` (qui pose les `backup-*.sh` dans
`/usr/local/bin/` + le cron). Les scripts originels vivent dans
`environments/prod/scripts/`.

### `backup-keycloak.sh`

Exporte les realms via API admin + dump PostgreSQL. **Plus lancé par cron** :
`pomeguac_backup_keycloak_enabled: false` (Keycloak externe) et
`pomeguac_backup` retire le cron `pomeguac-backup-keycloak`
(`roles/pomeguac_backup/tasks/core.yml`).

**Configuration manuelle** (premier déploiement) :

```bash
cp environments/prod/scripts/backup-keycloak.conf.example \
   environments/prod/scripts/backup-keycloak.conf
chmod 600 environments/prod/scripts/backup-keycloak.conf
# Renseigner KC_ADMIN_PASSWORD, KC_URL, PG_PASSWORD
```

**Exécution manuelle** :

```bash
ssh root@core
cd /data/pomeguac/environments/prod/scripts
KC_SAVE_DIR=/save/backups/keycloak ./backup-keycloak.sh
```

### `restore-keycloak.sh`

Restauration **interactive**, non couverte par Ansible (pas de cron, opérateur
en SSH). Le script reste shell par design : wrapper Ansible apporterait zéro
valeur (il faudrait quand même passer `--realm` vs `--pgdump`, le fichier
précis et `--dry-run` via extra-vars).

```bash
ssh root@core
cd /data/pomeguac/environments/prod/scripts

# Lister les backups disponibles
./restore-keycloak.sh --list

# Restaurer la config realm via API (clients, roles, groupes, scopes, federation)
# NE restaure PAS les users/credentials. Keycloak reste en ligne.
./restore-keycloak.sh --realm portal

# Restaurer le dump PostgreSQL complet (config + users + credentials)
# Nécessite redémarrage Keycloak. ÉCRASE toutes les données existantes.
./restore-keycloak.sh --pgdump /save/backups/keycloak/portal-pgdump-YYYY-MM-DD.sql

# Simulation
./restore-keycloak.sh --realm portal --dry-run
```

Le script est disponible sur la VM via la synchronisation du projet par le rôle
`pomeguac_config` (`/data/pomeguac/environments/prod/scripts/`). Inutile de
le copier dans `/usr/local/bin/` (pas de cron à câbler).

### Procédure de test trimestriel (DR)

Recommandé tous les trimestres pour valider la restauration :

1. Snapshot de la VM Keycloak
2. `./restore-keycloak.sh --realm portal --dry-run` sur le backup le plus récent
3. Si OK : `./restore-keycloak.sh --realm portal` sur un Keycloak de test
4. Vérifier l'authentification via le portail
5. Documenter le résultat (date + version dump + temps de restau)

---

## Configuration Keycloak — clients OIDC

La création des clients OIDC dans le realm est faite par le playbook
`configure-keycloak.yml` (tasks dans `tasks/configure.yml`). Clients gérés :

| Client | Type | Apps consommatrices |
|--------|------|---------------------|
| `oauth2-proxy` | confidential | Portail, MSS, GLPI, Zabbix |
| `guacamole` | public (PKCE) | Guacamole bastion |
| `pingvin-share` | confidential | Pingvin Share |
| `oidcwarden` (client id `vaultwarden`) | confidential | OIDCWarden (coffre-fort) |
| `headscale` | confidential | Headscale (clients VPN) |
| `headplane` | confidential | Headplane (UI VPN) |
| `sync-in` | confidential | Sync-in |
| `docs` | confidential | Docs (La Suite) |
| `drive` | confidential | Fichiers (La Suite) ; audience du jeton d'`oauth2-proxy` |
| `etherpad` | confidential | Etherpad |
| `portal-api` | confidential, compte de service seul (`realm-admin`) | `credentials-api` : lecture de l'API admin, synchronisation LDAP. Secret dans `secrets.yml` (`pomeguac_keycloak_service_client_secret`) |
| `openbao` | confidential | Connexion OIDC à OpenBao (interface et `bao login -method=oidc`). Secret saisi dans OpenBao, absent du dépôt : Keycloak garde le sien |
| `proconnect` | confidential | ProConnect — Keycloak Fournisseur d'Identité (commit `74636a37`) |

**Service arrêté = client désactivé.** Chaque client d'un service porte
`enabled: "{{ pomeguac_deploy_<service> }}"` : le client est désactivé, pas
supprimé (secret, mappers et sessions conservés), et se réactive par le seul
drapeau. Les clients des services retirés du dépôt (`linshare`, `rustguac`) sont
listés dans `keycloak_clients_retired` et désactivés à chaque passage.

Les rôles du compte de service d'un client se déclarent par
`service_account_client_roles` (tâche `keycloak_user_rolemapping`).

Mappers communs : `groups` (Group Membership), `email`, `preferred_username`.

**Présents dans le realm, non gérés ici :**
- `synology` — SSO du NAS, hors portail.
- `grafana` — aucun client de ce nom dans le realm au 13/11/2026 ; l'OIDC de
  Grafana est configuré hors de ce dépôt.

### Mappers spécifiques

- **Vaultwarden/OIDCWarden** : rôles via `resource_access.vaultwarden.roles`.

Voir [`../../../environments/prod/docs/04-modules/`](../../../environments/prod/docs/04-modules/)
pour les guides détaillés par service.

---

## Backup files

Voir [`pomeguac_backup`](../pomeguac_backup/README.md) pour la configuration
des crons et la liste des fichiers persistés.

## Commandes CLI

Détails dans [`../../PLAYBOOKS.md`](../../PLAYBOOKS.md#configure-keycloakyml).
