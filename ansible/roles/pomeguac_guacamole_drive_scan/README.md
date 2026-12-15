# pomeguac_guacamole_drive_scan

Sas antivirus **temps réel** du drive Guacamole, sur la VM satellite Guacamole (10.0.1.86).

## Quoi

Deux conteneurs (`environments/prod/guacamole/docker-compose.drive-scan.yml`) :

- **`guacamole-clamav`** — démon `clamd` (image `clamav/clamav`), signatures persistées dans `/data/guacamole/clamav`.
- **`guacamole-drive-scanner`** — image légère (alpine + `clamdscan` + `inotify-tools`, construite par la CI depuis `Dockerfile.drive-scanner` et tirée de `ghcr.io/.../guacamole-drive-scanner`) exécutant `scripts/scan-airlock.sh`.

## Comment ça marche (le « sas »)

```
INGRESS  PC ──(extension filetransfer, Phase 2)──▶ /staging/<user>/ ──scan──▶ propre? ──▶ /drive/<user>/ ──SMB──▶ Windows
                                                                          └─ infecté ──▶ /quarantine/<user>/
EGRESS   Windows ──(SMB)──▶ /drive/<user>/ ──scan──▶ infecté ──▶ /quarantine ; propre ──▶ téléchargeable
```

- **Le fichier n'apparaît dans Windows (`/drive`) qu'APRÈS un scan propre** (ingress).
- **Phase 1** (ce rôle, déployable seul) protège déjà l'**egress** (tout fichier écrit par Windows dans le drive est scanné). L'**ingress** scanné devient effectif avec l'extension `filetransfer` (Phase 2), qui écrit dans `/staging`.
- **Audit** : une ligne par fichier sur stdout → log-driver Docker → rsyslog central.

## Backend de scan enfichable

`scan-airlock.sh` encapsule le moteur dans `scan_file() → CLEAN|INFECTED|ERROR` :

| `pomeguac_guacamole_scan_backend` | Moteur |
|---|---|
| `clamd` (défaut) | `clamdscan --stream` vers `guacamole-clamav` |
| `icap` | **réservé** — ESET ESSL / c-icap (`icap://host:1344/av_scan`), non implémenté |

→ Migration vers un ICAP central (ESET) plus tard = changer le backend, **sans réécrire le sas**. Permettrait de retirer les ClamAV par-service (pingvin, linshare) au profit d'un AV central.

## Variables (defaults)

| Variable | Défaut |
|---|---|
| `pomeguac_deploy_guacamole_drive_scan` | `false` (global) / `true` (groupe `pomeguac_guacamole`) |
| `pomeguac_guacamole_clamav_version` | `1.4` |
| `pomeguac_guacamole_scan_backend` | `clamd` |
| `pomeguac_guacamole_{staging,quarantine,clamav}_dir` | `/data/guacamole/{staging,quarantine,clamav}` |

## Déploiement

```bash
ansible-playbook ansible/deploy-guacamole-drive-scan.yml
# ou : ansible-playbook ansible/satellite.yml --limit pomeguac_guacamole --tags drive-scan
```

## Couper le transfert natif (forcer le sas) — Phase 2

Sur les connexions, via `manage-connections.sh` (sur la VM) :

```bash
./guacamole/scripts/manage-connections.sh set-param <id> disable-upload true
./guacamole/scripts/manage-connections.sh set-param <id> disable-download true
```

→ le panneau « Transfert sécurisé » (extension `filetransfer`) devient le seul chemin contrôlé.

## Test (EICAR)

Déposer un fichier EICAR dans `/data/guacamole/drive/<user>/` sur la VM → il doit
partir en `/data/guacamole/quarantine/<user>/` en quelques secondes, avec une
ligne d'audit `verdict=INFECTED action=quarantined` dans `docker logs guacamole-drive-scanner`.

## Troisième chemin : le navigateur confiné (.90) — zone egress

Le navigateur confiné écrit ses téléchargements **directement dans `/drive`**, il ne
traverse pas `/staging` :

```
NAVIGATEUR CONFINE (.90)  telechargement ──▶ /home/kiosk/Drive (bind-mount du broker)
                                                │
                                                └─ = //10.0.1.86/drive/<user> (CIFS)
                                                   = /drive/<user> vu par le scanner  ──▶ zone EGRESS
```

Preuves : `environments/prod/bastion-kiosk-chromium/entrypoint.sh:44`
(`"DownloadDirectory": "/home/kiosk/Drive"`), `bastion-agent.sh:55-70` sur .90
(`-v "$drive:/home/kiosk/Drive"` avec `drive=/data/guacamole/drive/$user`), et le
montage CIFS `//10.0.1.86/drive` posé par `deploy-fileshare.yml`.

Conséquence — ce chemin a la garantie **egress**, pas la garantie **ingress** :

| | ingress (`/staging`) | egress (`/drive`) |
|---|---|---|
| Fichier livré | seulement si CLEAN | déjà présent, retiré après coup si INFECTED |
| Fenêtre d'exposition | aucune | `SETTLE` + `POLL_INTERVAL` ≈ 3 à 13 s |
| Scanner arrêté | fail-closed (rien ne sort de staging) | fail-open (fichier disponible, non scanné) |

**Pourquoi c'est accepté en l'état** : le kiosk est en `URLBlocklist: ["*"]` +
`URLAllowlist` limitée aux domaines déclarés (`pomeguac_bastion_selfservice_allowed_domains`)
— il ne sort pas sur Internet, les fichiers téléchargés viennent des serveurs
internes. Le risque est celui d'un partage interne, pas d'un téléchargement web.

**À revoir si** le navigateur confiné est un jour autorisé à sortir sur Internet
ou vers une source non maîtrisée : l'asymétrie ci-dessus devient alors un vrai
trou. L'alignement se fait en pointant `DownloadDirectory` vers un staging
**hors du drive exposé par guacd** (donc un second partage SMB `staging`, monté
sur .90) : `handle_ingress()` fait déjà le scan-puis-déplacement, le scanner n'est
pas à modifier.

**Ce qui ne pourra jamais être aligné** : le chemin session Windows → drive.
guacd écrit en place dans `/drive/<user>` pendant la session RDP ; aucun sas ne
peut s'intercaler. Cette zone reste egress par construction.
