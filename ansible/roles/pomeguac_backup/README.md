# pomeguac_backup

Configure les cron jobs de sauvegarde sur le core et sur les satellites (un
play par `pomeguac_backup_scope` dans `backup.yml` : core, guacamole, linshare,
oidcwarden, headscale, openbao) et copie les scripts
`backup-*.sh` dans `/usr/local/bin/`. **La source de vérité des scripts**
reste `environments/prod/scripts/` — le rôle ne fait que les déployer +
poser les crons.

> Si `/save` n'est pas montée sur la VM cible, toutes les tâches sont
> ignorées avec un warning. Pas de fallback local par design (les backups
> doivent être sur un volume externe).

## Variables principales

| Variable | Défaut | Description |
|----------|--------|-------------|
| `pomeguac_backup_dir` | `/save/backups` | Répertoire racine des sauvegardes |
| `pomeguac_backup_retention_days` | `30` | Rétention (jours) |
| `pomeguac_backup_log_dir` | `/var/log/pomeguac-backups` | Logs cron |
| `pomeguac_backup_cron_user` | `root` | Utilisateur cron |
| `pomeguac_backup_scripts_src` | (`environments/prod/scripts/`) | Source des scripts à copier |
| `pomeguac_backup_scripts_dest` | `/usr/local/bin` | Destination sur la VM |

### Crons par service

Décalés pour éviter la contention I/O. Horaires dans
`inventory/group_vars/all/main.yml` (`pomeguac_backup_<service>_cron`),
activation par `pomeguac_backup_<service>_enabled` (`defaults/main.yml`).

| Service | Scope (VM) | Cron (inventaire) | Activation |
|---------|------------|-------------------|------------|
| Portail (base `pomeguac-postgres`) | core | `0 1 * * *` | toujours |
| Configs | core | `0 2 * * *` | toujours |
| MSS | core | `30 2 * * *` | `pomeguac_deploy_mss` |
| Guacamole | guacamole | `0 2 * * *` | toujours sur le scope (`pomeguac_backup_guacamole_enabled: true`) |
| OIDCWarden | oidcwarden | `30 2 * * *` | toujours sur le scope (`pomeguac_backup_oidcwarden_enabled: true`) |
| Headscale | headscale | `0 3 * * *` | `pomeguac_deploy_headscale` |
| Akvorado | headscale | `45 4 * * *` | `pomeguac_deploy_akvorado` |
| LinShare | linshare | `0 4 * * *` | `pomeguac_deploy_linshare` |
| Pingvin | linshare | `20 4 * * *` | `pomeguac_deploy_pingvin` |
| Etherpad | linshare | `50 4 * * *` | `pomeguac_deploy_etherpad` |
| OpenBao | openbao | `15 3 * * *` | `pomeguac_deploy_openbao` |
| Keycloak | core | `30 3 * * *` | **désactivé** (`pomeguac_backup_keycloak_enabled: false`, Keycloak externe ; le cron est retiré) |

## Tags

| Tag | Description |
|-----|-------------|
| `backup` | Crée les répertoires, copie les scripts et installe les crons |
| `run_backup` | Exécute immédiatement les sauvegardes activées (`tag: never` par défaut) |

---

## Scripts colocalisés

Les scripts `backup-*.sh` vivent dans `environments/prod/scripts/`. Le rôle
les copie dans `/usr/local/bin/` pour que cron ait un chemin stable
indépendant du checkout git.

| Script | Service | Variables d'environnement |
|--------|---------|---------------------------|
| `backup-guacamole.sh` | Guacamole | `GUAC_BACKUP_DIR`, `GUAC_RETENTION_DAYS` |
| `backup-oidcwarden.sh` | OIDCWarden | `VW_BACKUP_DIR`, `VW_RETENTION_DAYS` |
| `backup-headscale.sh` | Headscale | `HS_BACKUP_DIR`, `HS_RETENTION_DAYS` |
| `backup-keycloak.sh` | Keycloak | `KC_SAVE_DIR`, `PG_DUMP_DIR` (+ `backup-keycloak.conf`) |
| `backup-mss.sh` | MSS | `MSS_BACKUP_DIR` |
| `backup-syncin.sh` | Sync-in | `SYNCIN_BACKUP_DIR` |
| `backup-configs.sh` | Configs | `CONFIG_BACKUP_DIR` |
| `backup-portal-db.sh` | Base portail | `PORTAL_DB_BACKUP_DIR`, `PORTAL_DB_RETENTION_DAYS` |
| `backup-akvorado.sh` | Akvorado | `AKVORADO_BACKUP_DIR`, `AKVORADO_RETENTION_DAYS` |
| `backup-pingvin.sh` | Pingvin | `PINGVIN_BACKUP_DIR`, `PINGVIN_RETENTION_DAYS` |
| `backup-etherpad.sh` | Etherpad | `ETHERPAD_BACKUP_DIR`, `ETHERPAD_RETENTION_DAYS` |
| `backup-openbao.sh` | OpenBao | `OPENBAO_BACKUP_DIR`, `OPENBAO_RETENTION_DAYS` |
| `backup-linshare.sh` (dans `linshare/`) | LinShare | géré séparément (volumes Docker) |

### Exécution manuelle

```bash
ssh root@<vm-guacamole>   # le cron Guacamole tourne sur le satellite, plus sur le core
GUAC_BACKUP_DIR=/save/backups/guacamole /usr/local/bin/backup-guacamole.sh

# Lister les backups existants
GUAC_BACKUP_DIR=/save/backups/guacamole /usr/local/bin/backup-guacamole.sh --list

# Forcer un cleanup spécifique
GUAC_BACKUP_DIR=/save/backups/guacamole /usr/local/bin/backup-guacamole.sh --cleanup 30
```

### Via Ansible

```bash
# Installer/mettre à jour les crons
ansible-playbook ansible/backup.yml

# Lancer immédiatement toutes les backups activées
ansible-playbook ansible/backup.yml --tags run_backup
```

---

## Restauration

Les scripts de **restauration** (`restore-*.sh`) ne sont pas dans le scope
de ce rôle. Ils restent shell et interactifs, lancés manuellement en SSH
depuis `/data/pomeguac/environments/prod/scripts/`. Voir
[`../pomeguac_keycloak/README.md`](../pomeguac_keycloak/README.md#restore-keycloaksh)
pour la procédure Keycloak (la plus structurée à ce jour).

Pas de cron de restore : c'est par nature interactif, lancé pendant un
incident ou un test trimestriel de DR.

---

## Commandes CLI

Voir [`../../PLAYBOOKS.md`](../../PLAYBOOKS.md#backupyml).
