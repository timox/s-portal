# Scripts d'administration Guacamole

Outils bash pour opérer la stack Guacamole (connexions, drive, certificats RDS,
admins). Tous conçus pour l'architecture **containers séparés** de ce projet
(`guacamole-web`, `guacamole-daemon`, `guacamole-postgres`). La variante
`flcontainers/guacamole` monolithique n'est pas supportée.

## Où les lancer ?

- **Sur la VM hébergeant `guacamole-postgres`** (ex: `10.0.1.86`) — par défaut.
- **Depuis une autre VM du `sportal-net`** pour `manage-connections.sh`,
  à condition que le port 5432 de `guacamole-postgres` soit exposé
  (`sportal_guacamole_db_bind: "0.0.0.0"` dans l'inventaire) et que le
  firewall autorise la source.

## Inventaire

| Script | Objet | Host d'exécution |
|---|---|---|
| `manage-connections.sh` | CRUD connexions/users Guacamole via SQL | VM Guacamole, ou n'importe quelle VM avec `GUAC_DB_HOST` set |
| `purge-drive.sh` | Vide les dossiers utilisateur `/data/guacamole/drive/<user>/` | VM Guacamole (accès au volume) |
| `sync-guacamole-admins.sh` | Import/sync des admins depuis liste ou Keycloak API | VM Guacamole |
| `diagnose-guacamole.sh` | Diagnostic complet (containers, extensions, OIDC, DB) | VM Guacamole |
| `diagnose-rds-certificates.sh` | Analyse la chaîne de certif d'une gateway RDS | VM Guacamole (ou n'importe où avec accès à la gateway) |
| `install-rds-certs.sh` | Installe les CA extraits dans `guacamole-daemon` | VM Guacamole |
| `setup-rdp-gateway-cert.sh` | Extraction + install CA RDS (all-in-one) | VM Guacamole |
| `install-usertrust-ca.sh` | Installe le CA USERTrust (Sectigo) sur hôte + containers | VM Guacamole |
| `purge-recordings.sh` | Purge par âge des enregistrements de session (`/data/guacamole/record`, `RETENTION_DAYS`) — cron posé par `sportal_guacamole` (`tasks/purge.yml`) | VM Guacamole |
| `scan-airlock.sh` | Sas antivirus du drive (staging → drive, quarantaine) — exécuté dans le conteneur du rôle `sportal_guacamole_drive_scan` | conteneur `guacamole-drive-scanner` |

---

## manage-connections.sh

Gestion SQL des connexions Guacamole (ajout, modif, suppression, permissions).
L'API REST de Guacamole est restreinte en OIDC-only, donc on passe par la DB.

### Mode local (default)

Sur la VM Guacamole, utilise `docker exec guacamole-postgres` :

```bash
./manage-connections.sh list
./manage-connections.sh show 5
./manage-connections.sh create-rdp "PC-Bureau" "10.10.1.100" user pass
./manage-connections.sh enable-drive 5
./manage-connections.sh set-param 5 drive-name "Documents"
./manage-connections.sh grant 5 jdupont
./manage-connections.sh delete 5
./manage-connections.sh users
```

### Mode remote (cross-VM)

Depuis une autre machine (ex: VM portail 1.85), en TCP via le port 5432 exposé :

```bash
export GUAC_DB_HOST=10.0.1.86
export GUAC_DB_PASS="$(grep GUACAMOLE_DB_PASSWORD /data/sportal/environments/prod/.env | cut -d= -f2)"
./manage-connections.sh list
```

Variables prises en charge (toutes optionnelles — defaults OK pour le setup standard) :

| Variable | Défaut | Usage |
|---|---|---|
| `GUAC_DB_HOST` | *(vide → mode local)* | IP/hostname de `guacamole-postgres` accessible en TCP |
| `GUAC_DB_PORT` | `5432` | Port PostgreSQL |
| `GUAC_DB_USER` | `guacamole_user` | |
| `GUAC_DB_NAME` | `guacamole_db` | |
| `GUAC_DB_PASS` | `$GUACAMOLE_DB_PASSWORD` | Requis en mode remote |
| `GUAC_DB_CONTAINER` | `guacamole-postgres` | Utilisé en mode local uniquement |

---

## purge-drive.sh

Vide le contenu de chaque sous-dossier de `/data/guacamole/drive/<user>/` en
conservant les dossiers vides. Utile pour rotation hebdomadaire / mensuelle des
fichiers téléversés pendant les sessions RDP.

```bash
./purge-drive.sh              # Confirme interactivement
./purge-drive.sh --dry-run    # Liste sans supprimer
./purge-drive.sh --yes        # Pas de prompt (cron)
```

**Cron recommandé** (tous les jours à 16h) :
```
0 16 * * * /data/sportal/environments/prod/guacamole/scripts/purge-drive.sh --yes >> /var/log/guacamole-purge.log 2>&1
```

---

## sync-guacamole-admins.sh

Accorde les permissions `ADMINISTER` + `READ ALL` à une liste d'utilisateurs
Guacamole (souvent pour donner l'admin à des users OIDC sans devoir passer par
la GUI).

```bash
# Par arguments
./sync-guacamole-admins.sh alice bob charlie

# Depuis un fichier (un login par ligne)
./sync-guacamole-admins.sh --file admins.txt

# Depuis Keycloak (interroge l'API pour les membres du groupe ADMIN_GROUP)
./sync-guacamole-admins.sh --keycloak
```

**Note** : le seed `environments/prod/guacamole/seed-admin-groups.sql`, appliqué par le rôle `sportal_guacamole` (`tasks/deploy.yml`), applique
déjà les permissions admin à tous les membres du groupe Keycloak
`example-admin-guacamole` / `example-admin-portail` via les user_groups Guacamole. Ce
script reste utile pour les exceptions hors OIDC.

---

## diagnose-guacamole.sh

Vérifications automatisées de la stack (containers up, extensions chargées,
connectivité DB, config OIDC, URLs, certs). Lit `.env` pour se configurer.

```bash
./diagnose-guacamole.sh
```

Utile quand on hérite d'une installation ou pour valider après un déploiement.

---

## diagnose-rds-certificates.sh

Connecte à une RDS Gateway en TLS et affiche la chaîne de certificats (racine,
intermédiaires, feuille, doublons). Sauvegarde les `.crt` extraits dans
`/tmp/rds-certs-<timestamp>/`.

```bash
./diagnose-rds-certificates.sh rds-gw.example.com
./diagnose-rds-certificates.sh rds-gw.example.com 443
./diagnose-rds-certificates.sh srv-rds.example.com 3389
```

Sortie : rapport texte + fichiers `.crt` par autorité (racine, intermédiaires).

---

## install-rds-certs.sh

Installe dans `guacamole-daemon` (volume `/data/guacamole/ca-certs`) les CA
extraits par `diagnose-rds-certificates.sh`. Après installation, guacd peut
valider les connexions RDP vers RDS Gateway sans `ignore-cert=true`.

```bash
./install-rds-certs.sh /tmp/rds-certs-20260420-143012/
./install-rds-certs.sh     # Auto-détecte le répertoire le plus récent
```

---

## setup-rdp-gateway-cert.sh

Combine `diagnose-rds-certificates.sh` + `install-rds-certs.sh` en une seule
commande. À privilégier pour un setup initial rapide.

```bash
./setup-rdp-gateway-cert.sh rds-gw.example.com
./setup-rdp-gateway-cert.sh rds-gw.example.com 443
./setup-rdp-gateway-cert.sh srv-rds.example.com 3389
```

---

## install-usertrust-ca.sh

Cas particulier : installe le CA root **USERTrust** (émetteur de Sectigo) dans
la base CA de l'hôte et des containers. Utile quand les serveurs RDS sont
signés par un cert Sectigo que guacd/nginx ne connaissent pas nativement.

```bash
./install-usertrust-ca.sh
```

---

## Convention de log

Tous les scripts suivent le pattern `log_info` / `log_success` / `log_warn` /
`log_error` avec couleurs ANSI (stdout). Compatible avec la redirection cron
sans perte d'information.

## Sécurité

- **Injection SQL** : `manage-connections.sh` applique `sql_escape` sur toutes
  les entrées utilisateur (double les apostrophes).
- **Validation ID** : les arguments `<connection_id>` sont validés avec une
  regex `^[0-9]+$`.
- **Secrets** : ne pas commit `.env` ni passer les mots de passe en clair en
  argument de ligne de commande (visible dans `ps`). Utiliser les env vars
  (`GUAC_DB_PASS`, `GUACAMOLE_DB_PASSWORD`) ou `.env`.
