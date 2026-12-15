# pomeguac_guacamole

Déploie le bastion Apache Guacamole (RDP/SSH/VNC) avec authentification OIDC
native via Keycloak. Génère `guacamole.properties` depuis un template Jinja2
et démarre la stack via `docker_compose_v2`.

**Mode réseau guacd** : `network_mode: host`. Nécessaire pour que guacd
établisse des connexions RDP/SSH/VNC vers le LAN. La sécurité reste assurée
par le firewall (segmentation VLAN), pas par l'isolation Docker.

## Variables principales

| Variable | Défaut | Description |
|----------|--------|-------------|
| `pomeguac_deploy_guacamole` | — (non défini par le rôle ; inventaire : `true`) | Active le déploiement (doit être `true`) |
| `pomeguac_guacamole_version` | `1.6.0` | Version de l'image Guacamole |
| `pomeguac_postgres_version` | `15.10-alpine` (inventaire : `15.17-alpine`) | Version PostgreSQL |
| `pomeguac_guacamole_oidc_client_id` | `guacamole` | Client public Keycloak (PKCE, sans secret) |
| `pomeguac_guacamole_hostname` | `""` (inventaire : `guacamole.example.com`) | Hostname pour l'URI de redirection OIDC |
| `pomeguac_guacamole_allowed_group` | `""` | Groupe Keycloak requis (vide = aucune restriction) |
| `pomeguac_guacamole_json_secret_key` | `""` | Clé partagée avec credentials-api (vide = désactivé) |
| `pomeguac_guacamole_db_host` | `10.0.1.86` | Host DB Guacamole (lu par credentials-api) |
| `pomeguac_guacamole_db_bind` | `0.0.0.0` | Bind PostgreSQL (cross-VM) |
| `pomeguac_guacamole_data_base` | `/data/guacamole` | Répertoire de données sur l'hôte |
| `pomeguac_guacamole_recording_host_path` | `/data/guacamole/record` | Stockage des `.guac` (recording) côté hôte |
| `pomeguac_guacamole_recording_container_path` | `/record` | Mount côté container (lu par `history-recording-storage`) |
| `pomeguac_postgres_data_uid` | `70` | UID attendu par l'image postgres:alpine |
| `pomeguac_postgres_data_gid` | `70` | GID attendu par l'image postgres:alpine |
| `pomeguac_guacamole_project_dir` | `{{ pomeguac_project_dir }}` | Chemin du projet sur la cible |
| `pomeguac_guacamole_recording_purge_enabled` | `true` | Cron de purge des enregistrements |
| `pomeguac_guacamole_recording_retention_days` | `10` | Rétention des `.guac` (jours) |
| `pomeguac_guacamole_recording_purge_schedule` | `15 4 * * *` | Horaire du cron de purge |

Variables transverses dans
[`inventory/group_vars/all/main.yml`](../../inventory/group_vars/all/main.yml).

## Tags

| Tag | Description |
|-----|-------------|
| `guacamole` | Toutes les tâches du rôle |
| `guac_svc_admin` | Compte de service `svc-admin` (lecture des connexions actives) |
| `guac_admin_password` | Rotation du mot de passe `guacadmin` |
| `recording_purge` | Cron de purge des enregistrements |

## Extensions

| Extension | Rôle |
|-----------|------|
| `guacamole-auth-sso-openid` | OIDC natif (inclus dans l'image) |
| `guacamole-auth-jdbc-postgresql` | Backend PostgreSQL (inclus) |
| `guacamole-json` | Auth via JSON signé (credentials-api) |
| `guacamole-filetransfer` | Transfert de fichiers sécurisé (sas scanné) → [`../pomeguac_guacamole_filetransfer_ext/README.md`](../pomeguac_guacamole_filetransfer_ext/README.md) |
| `guacamole-linshare` | Transfert fichiers vers LinShare — **désactivée** (JAR retiré d'`extension-priority`, remplacée par filetransfer) → [`../pomeguac_guacamole_linshare_ext/README.md`](../pomeguac_guacamole_linshare_ext/README.md) |
| `guacamole-logout-redirect` | Redirige le logout vers le portail → [`../pomeguac_guacamole_logout_redirect_ext/`](../pomeguac_guacamole_logout_redirect_ext/) |

Ordre fixé dans `templates/guacamole.properties.j2` :
`extension-priority: jdbc, openid, json, filetransfer` (pas de variable).

---

## Scripts colocalisés

Tous les scripts sont sous `environments/prod/guacamole/scripts/` et présents
sur la VM Guacamole via la synchronisation du projet par `pomeguac_config`.
Seul `purge-recordings.sh` a un cron géré par Ansible (`tasks/purge.yml`, cf.
« Enregistrement des sessions »). **Aucun rôle ne pose de cron pour
`purge-drive.sh`** (`grep -rn purge-drive ansible/roles ansible/*.yml` : ce README
seulement) — contraire à la règle de correction de `CLAUDE.md` ; à ajouter au rôle
ou à retirer de l'exploitation. Scripts présents non décrits ici : `purge-recordings.sh`,
`scan-airlock.sh`.

### `manage-connections.sh` — gestion des connexions via PostgreSQL

L'API Guacamole REST nécessite un cookie de session, qui n'est pas pratique
avec OIDC. Ce script contourne en agissant directement sur la base.

```bash
ssh root@portal-sat1.example.lan
cd /data/pomeguac/environments/prod/guacamole/scripts

# Lister les connexions
./manage-connections.sh list

# Détails d'une connexion
./manage-connections.sh show 1

# Créer une connexion RDP avec drive utilisateur
./manage-connections.sh create-rdp "PC-Bureau" "10.10.1.100" "user" "password"

# Activer l'isolation drive sur une connexion existante
./manage-connections.sh enable-drive 1

# Modifier un paramètre arbitraire
./manage-connections.sh set-param 1 drive-name "Documents"

# Accorder l'accès à un utilisateur (ou groupe)
./manage-connections.sh grant 1 "admin-infra"
```

### `purge-drive.sh` — nettoyage drive utilisateurs

Purge des dossiers utilisateurs (`/data/guacamole/drive/<user>/`) pour libérer
l'espace. **Aucun cron n'est posé par Ansible** pour ce script (ni
`pomeguac_guacamole`, ni `pomeguac_backup`) : s'il tourne à 16 h sur `.86`, c'est un
cron posé à la main, non vérifiable depuis le dépôt et perdu au prochain
reprovisionnement.

```bash
# Test sans suppression
./purge-drive.sh --dry-run

# Exécution manuelle
./purge-drive.sh --yes
```

Logs dans `/var/log/guacamole-purge.log`.

### `diagnose-guacamole.sh`

Diagnostic complet de la stack (containers, ports, connectivité OIDC,
healthchecks). À lancer en cas d'incident.

```bash
./diagnose-guacamole.sh
```

### `diagnose-rds-certificates.sh` / `install-rds-certs.sh` / `setup-rdp-gateway-cert.sh`

Outillage pour la passerelle RDS (Remote Desktop Services Microsoft) :
diagnostic des certificats et installation des CA nécessaires côté
guacd pour les connexions RDP gateway.

```bash
# Diagnostic des certificats RDS
./diagnose-rds-certificates.sh

# Installation des certs RDS dans le truststore guacd
./install-rds-certs.sh
```

### `install-usertrust-ca.sh`

Installation du CA USERTrust (chaîne commune Sectigo) dans le truststore
système de la VM Guacamole. Nécessaire si Guacamole se connecte à des
ressources avec des certs Sectigo non auto-installés.

### `sync-guacamole-admins.sh`

Synchronise les administrateurs Guacamole depuis un groupe Keycloak vers
la table `guacamole_user` de la DB. Utile pour aligner les droits admin
après un changement dans Keycloak.

```bash
./sync-guacamole-admins.sh
```

### Initialisation manuelle de la DB

Si la DB PostgreSQL Guacamole est vide après un premier démarrage
(scripts d'init non rejoués), voir
[`../../../environments/prod/docs/04-modules/guacamole/GUACAMOLE-DB-INIT.md`](../../../environments/prod/docs/04-modules/guacamole/GUACAMOLE-DB-INIT.md).

---

## ⚠ Enregistrement des sessions (recording) — à la demande

L'**infrastructure** est en place mais l'**activation par connexion**
n'est pas automatisée et reste à enrichir.

### Ce qui est en place

- ✅ Volume hôte `/data/guacamole/record` mounté en **RW** dans `guacd`
  (écrit les `.guac`) et en **RO** dans `guacamole-web` (lit pour relire).
- ✅ Property `recording-search-path: /record` + `create-recording-path: true`
  dans `guacamole.properties` — `guacamole-web` peut lister/rejouer toute
  session enregistrée présente dans `/record`.
- ✅ Cron de purge par `mtime` (`tasks/purge.yml`, cron
  `pomeguac-guacamole-purge-recordings`), rétention
  `pomeguac_guacamole_recording_retention_days` (10 jours,
  `group_vars/pomeguac_guacamole.yml`).

### Ce qui manque (gap fonctionnel)

1. **Activation per-connection** : par défaut, les connexions RDP/SSH/VNC
   créées via `manage-connections.sh` **n'ont pas** les paramètres
   recording activés. Il faut explicitement les ajouter par connexion :

   | Paramètre | Valeur typique | Description |
   |-----------|----------------|-------------|
   | `recording-path` | `/record` | Doit matcher `recording-search-path` |
   | `recording-name` | `${HISTORY_UUID}` | Nom de fichier (UUID lisible par `history-recording-storage`) |
   | `recording-exclude-output` | `false` | Enregistre l'écran |
   | `recording-exclude-mouse` | `false` | Enregistre les mouvements souris |
   | `recording-include-keys` | `false` | **⚠ ATTENTION** : à `true` enregistre toutes les frappes clavier — risque RGPD / mots de passe |

2. **Activation à la demande** (UI ou script) :
   le `manage-connections.sh` actuel n'a pas de sous-commande
   `enable-recording <id>`. À ajouter :

   ```bash
   ./manage-connections.sh enable-recording 42       # activer sur connexion 42
   ./manage-connections.sh enable-recording 42 --keys # avec frappes clavier
   ./manage-connections.sh disable-recording 42      # désactiver
   ```

   Équivalent SQL en attendant l'ajout au script :

   ```sql
   INSERT INTO guacamole_connection_parameter (connection_id, parameter_name, parameter_value)
   VALUES
     (42, 'recording-path', '/record'),
     (42, 'recording-name', '${HISTORY_UUID}'),
     (42, 'recording-exclude-output', 'false'),
     (42, 'recording-exclude-mouse', 'false'),
     (42, 'recording-include-keys', 'false')
   ON CONFLICT (connection_id, parameter_name)
     DO UPDATE SET parameter_value = EXCLUDED.parameter_value;
   ```

3. **Rétention** : un cron de purge existe (10 jours, cf. ci-dessus) ; la durée
   reste à caler sur la politique de conformité :
   - Conservation minimale : 7 jours (debug)
   - Conformité ANSSI bastion : généralement 6 mois à 1 an
   - À implémenter dans `pomeguac_backup` ou un nouveau cron sur l'hôte
     pour archiver/purger `/data/guacamole/record/*.guac` plus anciens
     que N jours.

4. **Visualisation / export** :
   - Lecture en ligne : `guacamole-web` propose le replay via
     `History → Active Connections / Past Sessions` (nécessite que la
     session soit listée dans `guacamole_connection_history`)
   - Export `.mp4` : utiliser `guacenc` (binaire fourni par
     `guacamole-server`) sur l'hôte :
     ```bash
     ssh root@portal-sat1.example.lan
     docker exec guacamole-daemon guacenc /record/<filename>.guac
     # produit /record/<filename>.guac.m4v
     ```

### Considérations sécurité

- `recording-include-keys=true` enregistre les **mots de passe tapés
  dans la session** (RDP/SSH). À n'activer que pour des cas précis
  (audit, investigation post-incident) et **avec accord juridique**
  (RGPD : information préalable de l'utilisateur enregistré).
- Les enregistrements `.guac` sont des fichiers texte hexa
  (protocole Guacamole). Les chiffrer au repos si la VM Guacamole n'est
  pas dans une zone à accès restreint.
- L'UID propriétaire des fichiers est celui de `guacd` dans le container
  (souvent root). Vérifier les permissions `/data/guacamole/record`
  (`chmod 0750`) pour éviter une lecture par d'autres services hôte.

### Suivi

Le cron de purge des enregistrements existe (`tasks/purge.yml`, rétention
`pomeguac_guacamole_recording_retention_days`). L'activation ciblée par
groupe d'utilisateurs sensibles n'est pas implémentée. Le cadre de sécurité du
bastion est décrit dans `docs/05-securite/` (`STRATEGIE-MFA-WEBAUTHN-VS-RADIUS.md`,
`MECANISMES-SECURITE.md`) — la section « Bastion d'administration » de `CLAUDE.md`
citée auparavant n'existe pas.

---

## Configuration lecteurs réseau (drive)

Permet le partage de fichiers host ↔ session RDP avec isolation par utilisateur.

**Structure sur l'hôte** :

```
/data/guacamole/drive/
├── ${GUAC_USERNAME}/   ← isolé par utilisateur (variable OIDC)
└── shared/             ← optionnel
```

**Paramètres connexion RDP** (via `manage-connections.sh set-param` ou
interface admin) :

| Paramètre | Valeur | Description |
|-----------|--------|-------------|
| `enable-drive` | `true` | Active le lecteur |
| `drive-path` | `/drive/${GUAC_USERNAME}` | Isolation par utilisateur |
| `drive-name` | `Partage` | Nom affiché côté Windows |
| `create-drive-path` | `true` | Création auto du dossier |

`${GUAC_USERNAME}` est remplacé par le `preferred_username` OIDC à la
connexion.

---

## Commandes CLI

```bash
ansible-playbook ansible/deploy-guacamole.yml
ansible-playbook ansible/manage.yml --tags "restart,guacamole"
ansible-playbook ansible/manage.yml --tags "logs,guacamole"
```

Voir [`../../PLAYBOOKS.md`](../../PLAYBOOKS.md) pour les options.

## JMX de guacamole-web (`tasks/jmx.yml`)

Port 9090, TLS sur le registre RMI et sur la connexion, mot de passe obligatoire.

| Fichier dans `pomeguac_guacamole_jmx_dir` (`/data/guacamole/jmx`, monté en `/jmx`) | Posé par |
|---|---|
| `jmx.crt`, `jmx.key`, `jmx.p12` | `pomeguac_acme_client` (`group_vars/pomeguac_guacamole.yml`), au premier passage puis à chaque renouvellement |
| `ssl.properties`, `jmxremote.password`, `jmxremote.access` (0600) | ce rôle ; compte lu dans OpenBao (`apps/guacamole-jmx`, clés `user` et `password`) |

Ordre : `deploy-acme-client.yml --limit portal-sat1.example.lan` avant
`deploy-guacamole.yml`. Sans `jmx.p12`, le rôle échoue (assert) : la JVM, elle,
refuserait de démarrer. Un changement de ces fichiers redémarre `guacamole-web`.

Client : `service:jmx:rmi:///jndi/rmi://guacamole-jmx.example.lan:9090/jmxrmi`, avec
`-Djavax.net.ssl.trustStore` contenant `root.crt` et `-Dcom.sun.management.jmxremote.registry.ssl=true`.
