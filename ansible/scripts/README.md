# Scripts utilitaires — administration / runtime / backup

État au 24/09/2026 (index recalé sur les fichiers réels ; le reste du document date du 13/05/2026).

Ces scripts sont des **utilitaires shell pour l'administration manuelle des
VMs** (backup ad-hoc, debug, regen, sync). Ils complètent les playbooks
Ansible mais NE SONT PAS des wrappers de playbooks : ils s'exécutent
directement sur la VM cible, hors du contexte Ansible.

> **Règle architecturale** : Ansible = déploiement idempotent reproductible.
> Tout utilitaire one-shot / debug / admin runtime → script shell, pas un
> playbook. Voir `docs/02-deploiement/SOURCE-DE-VERITE-CONTROLEUR.md`.

## Sommaire

- [Emplacement sur la VM](#emplacement-sur-la-vm)
- [Convention d'exécution](#convention-dexécution)
- [Mapping `.env` ↔ Ansible (`secrets.yml` / `group_vars`)](#mapping-env--ansible)
- [Index des scripts par catégorie](#index-des-scripts-par-catégorie)
- [Symlinks de compatibilité](#symlinks-de-compatibilité)

## Emplacement sur la VM

Les scripts vivent dans le repo sous `ansible/scripts/<catégorie>/`. Ils sont
copiés sur chaque VM par `pomeguac_config` (rsync) à :

```
/data/pomeguac/ansible/scripts/<catégorie>/<script>.sh
```

Aucune copie supplémentaire n'est faite — le rsync de `pomeguac_config`
suffit. Tout `deploy-*.yml` qui appelle `pomeguac_config` propage donc
automatiquement les nouvelles versions de scripts au prochain run.

## Convention d'exécution

Tous les scripts s'exécutent sur la VM cible, jamais sur le controleur
Ansible (sauf mention contraire). Workflow standard :

```bash
# 1. SSH sur la VM cible (core ou satellite selon le script)
ssh root@<vm>

# 2. cd dans le dossier du script
cd /data/pomeguac/ansible/scripts/<catégorie>

# 3. Charger le .env (qui contient les variables d'environnement
#    nécessaires : DB passwords, OIDC secrets, hostnames, etc.)
set -a
source /data/pomeguac/environments/prod/.env
set +a

# 4. Lancer le script
./<script>.sh [args...]
```

Le `set -a` exporte toutes les variables sourcées du `.env` dans
l'environnement shell, ce que les scripts attendent (la plupart utilisent
`${VARIABLE:-default}` pour les lire).

### Pourquoi pas Ansible ?

- **Trop lourd** pour un usage manuel ponctuel
- **Pas reproductible par essence** : debug d'un container, regen d'un
  token, restauration d'un backup → contexte différent à chaque fois
- **Le `.env` est déjà sur la VM** (rendu par `pomeguac_config`) → les
  scripts peuvent le lire directement

### Pourquoi un `.env` plutôt que de passer des args ?

Les scripts lisent `environments/prod/.env`, rendu sur la VM par le rôle
`pomeguac_config`. Ce contrat est conservé parce que :
- Le `.env` est la source unique sur la VM (sécurise les secrets)
- Les scripts peuvent aussi être appelés avec override CLI :
  `GUAC_DB_HOST=10.10.10.50 ./manage-connections.sh list`

## Mapping `.env` ↔ Ansible

Le `.env` sur la VM est rendu par `ansible/roles/pomeguac_config/templates/dot_env.j2`
depuis les variables d'inventaire (`group_vars/all/main.yml` +
`group_vars/all/secrets.yml`). Voici les variables consommées par les
scripts utilitaires et leur source canonique :

### Secrets (`secrets.yml`)

| Variable `.env` | Source `secrets.yml` | Utilisée par |
|---|---|---|
| `GUACAMOLE_DB_PASSWORD` / `GUAC_DB_PASS` | `pomeguac_guacamole_db_password` | `guacamole/manage-connections.sh`, `guacamole/sync-guacamole-admins.sh`, `backup/backup-guacamole.sh` |
| `KEYCLOAK_ADMIN_PASSWORD` / `KC_ADMIN_PASSWORD` | `pomeguac_keycloak_admin_password` | `backup/backup-keycloak.sh`, `guacamole/sync-guacamole-admins.sh` |
| `OIDC_CLIENT_SECRET` (par service) | `pomeguac_<service>_oidc_client_secret` | divers |
| ~~`HEADSCALE_API_KEY`~~ | `pomeguac_headscale_api_key` | Retiré du `.env` le 24/09/2026 (`dot_env.j2`, commit `910af875`) ; `headscale/headscale-admin.sh` ne le lit pas (il passe par `docker exec`) |
| `GUACAMOLE_ADMIN_PASSWORD` | `pomeguac_guacamole_admin_password` | `guacamole/sync-guacamole-admins.sh` |

### Variables non-sensibles (`group_vars/all/main.yml`)

| Variable `.env` | Source `group_vars/all/main.yml` | Utilisée par |
|---|---|---|
| `DOMAIN` | `pomeguac_domain` | la plupart |
| `KEYCLOAK_ISSUER` | `pomeguac_keycloak_issuer` | `audit-report.sh`, `sync-guacamole-admins.sh` |
| `PORTAL_HOSTNAME` | `pomeguac_portal_hostname` | `common/post-deploy-check.sh` |
| `GUACAMOLE_HOSTNAME` | `pomeguac_guacamole_hostname` | `audit-report.sh`, `common/post-deploy-check.sh` |
| `LINSHARE_HOSTNAME` | `pomeguac_linshare_hostname` | `common/post-deploy-check.sh` |
| `HEADSCALE_HOSTNAME` | `pomeguac_headscale_hostname` | `headscale/headscale-admin.sh` |
| `DEPLOY_GUACAMOLE` / `DEPLOY_LINSHARE` / `DEPLOY_HEADSCALE` / etc. | `pomeguac_deploy_<service>` | `common/post-deploy-check.sh`, `audit-report.sh` |
| `ADMIN_GROUP` | `pomeguac_admin_group` | `guacamole/sync-guacamole-admins.sh`, `audit-report.sh` |

### Variables locales aux scripts (overrides CLI)

Pas dans `.env`, pas dans Ansible — locales au script avec valeurs par
défaut sensibles, overridables en argument shell :

| Variable | Script | Défaut | Override |
|---|---|---|---|
| `GUAC_DB_HOST` | `manage-connections.sh` | vide (= docker exec local) | `GUAC_DB_HOST=10.10.10.50 ./script.sh` |
| `<SVC>_BACKUP_DIR` (ex. `GUAC_BACKUP_DIR`) | `backup-*.sh` | `/data/backups/<service>` (`/save/backups/oidcwarden` pour `backup-oidcwarden.sh`) | env ou CLI (`BACKUP_DIR` est interne au script) |
| `RETENTION_DAYS` | `backup-*.sh` | `7` à `30` selon | env ou CLI |
| `DRY_RUN` | `manage-connections.sh`, `purge-drive.sh` | `0` | `DRY_RUN=1 ./script.sh` |

Pour la liste exhaustive des variables consommées par un script :
```bash
grep -oE '\$\{?[A-Z_][A-Z0-9_]+\}?' <script>.sh | sort -u
```

## Index des scripts par catégorie

Relevé du 24/09/2026 : `find ansible/scripts -type f` (30 scripts) et
`ls -la environments/prod/scripts` (liens symboliques + 8 fichiers propres).
« Cron Ansible » = câblé par `pomeguac_backup` (`defaults/main.yml`, flag
`pomeguac_backup_<svc>_enabled`) ou par un autre rôle ; « statut non documenté » =
aucun rôle, playbook ni compose du dépôt ne l'appelle, usage manuel présumé.

### `backup/` — sauvegardes (7 scripts ici, 6 autres dans `environments/prod/scripts/`)

Chacun prend ses propres variables `<SVC>_BACKUP_DIR` / `<SVC>_RETENTION_DAYS`
(ex. `GUAC_BACKUP_DIR`, `HS_BACKUP_DIR`), défaut `/data/backups/<service>`
(sauf `backup-oidcwarden.sh` : `/save/backups/oidcwarden`).

| Script | Emplacement | Cible | Fonction (en-tête du script) | Cron Ansible (`pomeguac_backup`) |
|---|---|---|---|---|
| `backup-configs.sh` | `ansible/scripts/backup/` | cœur `.85` | configurations du portail | oui, `pomeguac_backup_configs_enabled: true` |
| `backup-guacamole.sh` | `ansible/scripts/backup/` | VM Guacamole `.86` | dump PostgreSQL + drive utilisateurs | oui, `pomeguac_backup_guacamole_enabled: true` (play `pomeguac_guacamole`) |
| `backup-oidcwarden.sh` | `ansible/scripts/backup/` | VM OIDCWarden `.88` | base SQLite + secrets | oui, `pomeguac_backup_oidcwarden_enabled: true` |
| `backup-headscale.sh` | `ansible/scripts/backup/` | VM Headscale `.89` | SQLite Headscale + config Headplane | conditionnel `pomeguac_deploy_headscale` (`false` : pas de cron) |
| `backup-mss.sh` | `ansible/scripts/backup/` | cœur | dump PostgreSQL MSS | conditionnel `pomeguac_deploy_mss` (`false`) |
| `backup-syncin.sh` | `ansible/scripts/backup/` | VM Sync-in | dump MariaDB | conditionnel `pomeguac_deploy_syncin` (groupe commenté) |
| `backup-keycloak.sh` | `ansible/scripts/backup/` | Keycloak **externe** (`kc.example.com`) | realms + dump PostgreSQL | **non** : `pomeguac_backup_keycloak_enabled: false`, cron retiré (`tasks/core.yml:57`) |
| `backup-portal-db.sh` | `environments/prod/scripts/` | cœur | base `pomeguac-postgres` | oui, `pomeguac_backup_portal_db_enabled: true` |
| `backup-akvorado.sh` | `environments/prod/scripts/` | VM `.89` | configuration Akvorado (pas les flux) | conditionnel `pomeguac_deploy_akvorado` |
| `backup-pingvin.sh` | `environments/prod/scripts/` | VM `.87` | SQLite + fichiers partagés | conditionnel `pomeguac_deploy_pingvin` (`true`) |
| `backup-etherpad.sh` | `environments/prod/scripts/` | VM `.87` | DirtyDB + données | conditionnel `pomeguac_deploy_etherpad` |
| `backup-openbao.sh` | `environments/prod/scripts/` | VM OpenBao `.84` | snapshot RAFT vers `/save` | conditionnel `pomeguac_deploy_openbao` (`true`) |
| `backup-linshare.sh` | `environments/prod/linshare/` | VM `.87` | LinShare | conditionnel `pomeguac_deploy_linshare` (`false`) |

`environments/prod/scripts/backup-keycloak.conf.example` : modèle de configuration
pour `backup-keycloak.sh` (statut non documenté).

### `guacamole/` — administration Guacamole (VM `.86`)

| Script | Fonction | Statut dans le dépôt |
|---|---|---|
| `manage-connections.sh` | CRUD connexions via PostgreSQL | manuel (cf. `roles/pomeguac_guacamole/README.md`) |
| `purge-drive.sh` | purge des dossiers utilisateurs du drive | **aucun cron posé par Ansible** (cf. `roles/pomeguac_guacamole/README.md`) |
| `sync-guacamole-admins.sh` | synchronise les admins Guacamole depuis Keycloak | statut non documenté |
| `diagnose-guacamole.sh` | diagnostic conteneurs / DB / extensions / OIDC | manuel |
| `diagnose-rds-certificates.sh` | vérification des certificats de la passerelle RDS | manuel |
| `install-rds-certs.sh` | installe les certificats RDS dans `/data/guacamole/ca-certs` | manuel |
| `install-usertrust-ca.sh` | installe une CA externe pour guacd | statut non documenté |
| `setup-rdp-gateway-cert.sh` | génère + installe un certificat TLS pour la passerelle RDP | **à ne plus prescrire** : écrit dans le magasin de l'hôte et redémarre des services inexistants (`AUDIT-DOCUMENTATION-2026-09-24.md`, bloquant 7) |

Scripts propres à `environments/prod/guacamole/scripts/` (pas des liens) :
`purge-recordings.sh` (cron posé par `pomeguac_guacamole/tasks/purge.yml`) et
`scan-airlock.sh` (exécuté dans l'image `guacamole-drive-scanner`,
`Dockerfile.drive-scanner`, rôle `pomeguac_guacamole_drive_scan`).

### `headscale/` — service retiré

| Script | Fonction | Statut |
|---|---|---|
| `headscale-admin.sh` | wrapper CLI `docker exec headscale …` | sans objet tant que `pomeguac_deploy_headscale: false` (commit `910af875`) |

### `common/` — vérifications transverses

| Script | Fonction | Statut |
|---|---|---|
| `audit-report.sh` | rapport d'audit (services, versions, certificats, historique git) | manuel, statut non documenté |
| `test-external.sh` | tests réseau / sécurité depuis l'extérieur | manuel |
| `post-deploy-check.sh` | vérifications post-déploiement | statut non documenté |
| `post-deployment-verification.sh` | variante détaillée | statut non documenté (`environments/prod/scripts/README.md` : « smoke tests legacy ») |

### `misc/` — outils ponctuels

| Script | Fonction (en-tête) | Statut |
|---|---|---|
| `docker-purge.sh` | purge Docker (conteneurs stoppés, volumes orphelins, images dangling) | manuel, destructif |
| `generate-selfsigned-certs.sh` | certificat auto-signé pour POC | jamais en production |
| `prepare-system.sh` | préparation OS d'une nouvelle VM | remplacé par `pomeguac_host` (`provision.yml`) ; conservé en bootstrap manuel |
| `restore-keycloak.sh` | restauration d'une sauvegarde Keycloak | interactif |
| `performance-tuning.sh` | tuning sysctl + Docker | partiellement couvert par `pomeguac_host` |
| `vm-optimization.sh` | optimisation VM | partiellement couvert par `pomeguac_host` |
| `setup-data-dirs.sh` | arborescence `/data/*` initiale | couvert par `pomeguac_host` ; conservé en récupération manuelle |
| `remove-ufw.sh` | désinstalle UFW | manuel |
| `axis-a-idempotence-check.sh` | test d'idempotence antérieur à la refonte Ansible | sans consommateur |
| `create-kvm-runner-vm.sh` | provisionne une VM KVM pour les runners CI | statut non documenté |

### Fichiers propres à `environments/prod/scripts/` hors sauvegarde

| Script | Fonction (en-tête) | Statut |
|---|---|---|
| `inventory-from-phpipam.sh` | énumère VM et adresses depuis phpIPAM (`PHPIPAM_PASS=… ./inventory-from-phpipam.sh`) | statut non documenté |

## Symlinks de compatibilité

Pour ne pas casser les consommateurs qui appellent les scripts par leur
ancien chemin, des symlinks sont conservés :

```
environments/prod/scripts/<script>.sh                   -> ../../../ansible/scripts/<cat>/<script>.sh
environments/prod/guacamole/scripts/<script>.sh         -> ../../../../ansible/scripts/guacamole/<script>.sh
environments/prod/headscale/scripts/headscale-admin.sh  -> ../../../../ansible/scripts/headscale/headscale-admin.sh
```

Ces symlinks pourront être supprimés une fois vérifié qu'aucun rôle ni cron
n'appelle plus les anciens chemins.

## Ajouter un nouveau script utilitaire

1. Le placer directement dans `ansible/scripts/<catégorie>/`
2. `chmod +x` (déjà fait via git)
3. Documenter ses variables d'env dans ce README (section Mapping)
4. Si une variable manque dans `.env`, l'ajouter au template `ansible/roles/pomeguac_config/templates/dot_env.j2`
5. Tester sur une VM : `cd /data/pomeguac/ansible/scripts/<catégorie> && set -a && source /data/pomeguac/environments/prod/.env && set +a && ./<script>.sh`

## Voir aussi

- `docs/02-deploiement/SOURCE-DE-VERITE-CONTROLEUR.md` — règle source unique
- `docs/09-archive/DEPLOY.md` — vue d'ensemble déploiement de l'ère `deploy.sh` (archivée, commit `d969b114`)
- `ansible/roles/pomeguac_config/templates/dot_env.j2` — template du `.env` rendu sur la VM
- `ansible/inventory/group_vars/all/secrets.yml` — secrets canoniques
