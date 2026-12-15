# pomeguac_drive

Fichiers (Drive), le partage de fichiers de La Suite numérique
([suitenumerique/drive](https://github.com/suitenumerique/drive)), déployé en
Docker Compose réduit sur une VM satellite. Version épinglée :
`pomeguac_drive_version` (`v0.25.3` : l'application est encore en version 0).

L'amont ne documente que Kubernetes. La configuration de production est
reconstituée à partir de `docs/examples/helm/drive.values.yaml`, de
`docker/files/production/etc/nginx/conf.d/default.conf` et du code
(`drive/settings.py`, `core/api/utils.py`).

## Ce qui tourne

| Conteneur | Image | Rôle |
|---|---|---|
| `drive-frontend` | `lasuite/drive-frontend` | Seul port publié (`pomeguac_drive_port`, 8085). Interface, et routage `/api`, `/media`, dépôts vers le S3 |
| `drive-backend` | `lasuite/drive-backend` | API Django, OIDC |
| `drive-worker` | `lasuite/drive-backend` | Celery : renommage, copie, purge, avec planificateur intégré (`--beat`). Obligatoire en production |
| `drive-collabora` | `collabora/code` | Édition en ligne (WOPI), si `pomeguac_drive_collabora_enabled` (vrai par défaut) |
| `drive-db` | `postgres:16` | Base |
| `drive-redis` | `valkey/valkey:8-alpine` | Cache et sessions (index 1), file Celery (index 2), append-only |
| `drive-s3` | `rustfs/rustfs` | S3 interne, bucket versionné |

Environ 1,3 Go de RAM au repos avec Collabora (570 Mo pour lui seul), 580 Mo
sans ; chaque document ouvert ajoute de la mémoire à Collabora (mesuré le
03/11/2026).

## Édition en ligne : Collabora

| Élément | Réglage |
|---|---|
| Nom public | Aucun de plus : Collabora est servi sous `fichiers.<domaine>`, chemins `/browser`, `/cool` (websocket compris), `/hosting/capabilities`, relayés par le frontal. `/hosting/discovery` n'est pas publié, la console d'administration est fermée (`/cool/adminws` refusé) |
| Adresses annoncées | `server_name` = nom public, `ssl.termination=true` : le discovery annonce `https://<nom public>/browser/…` |
| Lecture et enregistrement | Serveur à serveur, en interne : `WOPI_SRC_BASE_URL=http://drive-frontend:8083`, autorisé par `aliasgroup1`. `/api/v1.0/wopi/` accepte des corps jusqu'à `pomeguac_drive_max_upload_size` (les autres routes `/api` restent à 10 Mo) |
| Configuration WOPI de Drive | Lue dans le discovery par une tâche Celery, gardée 24 h en cache : rafraîchie par le planificateur du worker (`--beat`), et déclenchée à chaque déploiement (`trigger_wopi_configuration`) |
| Options | Sur la ligne de commande (`--o:…`) : l'image ne lit plus `extra_params`. `net.proto=IPv4` |
| Version | `pomeguac_drive_collabora_image` (`collabora/code:26.04.2.2.1`, celle du compose amont de Drive) |

## Le point propre à Drive : les dépôts vont directement au S3

Le navigateur n'envoie pas le fichier au backend : il le dépose par **PUT sur
une URL signée** (valable 60 s, taille signée), puis prévient le backend
(`upload-ended`). Pour garder le S3 interne et un seul nom public :

| Élément | Réglage |
|---|---|
| URL signée | pour le nom public : `AWS_S3_DOMAIN_REPLACE=https://<pomeguac_drive_hostname>` |
| Frontal | relaie `/<bucket>/` vers `drive-s3:9000` en conservant le `Host` (la signature en dépend) ; **PUT seulement**, toute autre méthode refusée |
| HAProxy | route avec `self_auth` : ce PUT est exempté de l'auth-request du portail, qui met le corps en tampon et rejette tout envoi de plus de ~13 Ko. Le S3 vérifie lui-même la signature |
| Lectures | jamais par ce chemin : `/media/`, autorisé par le backend (`/media-auth`) puis lu dans le S3 interne |

## Antivirus : ICAP et ClamAV

| Élément | Fait |
|---|---|
| Analyse | après le dépôt, par le worker (`ICAPBackend` de `django-lasuite`, service `avscan`) ; un fichier infecté est marqué et son téléchargement refusé |
| `drive-icap` | c-icap Debian (`environments/prod/drive-icap`, image construite par la CI, tag de release) |
| `drive-clamav` | `clamav/clamav` officiel ; `freshclam` dans le même conteneur (flux 65) |
| Liaison | socket Unix partagé (`/data/drive/clamav/run`) : en TCP, `clamd_mod` n'accepte qu'une adresse IP. `clamd` lit le fichier par son chemin dans `/data/drive/clamav/scan`, partagé, d'où l'uid:gid 100:101 des deux conteneurs |
| Taille | `pomeguac_drive_max_upload_size` partout (client, c-icap, `MaxFileSize`/`StreamMaxLength` de clamd) ; au-delà, le fichier est **refusé** (l'amont le laisserait télécharger) ; `AlertExceedsMax` : une archive dont le contenu dépasse le double est signalée |
| Verdict | `files/pomeguac_scan_callback.py`, monté dans `drive-backend` et `drive-worker` : règle de refus ci-dessus, puis une ligne dans `filetransfer_scan_log` de la base Guacamole (zone `fichiers`), avec les autres scanners : vue « Transfert sécurisé ». Vocabulaire de `scan-airlock.sh` : `CLEAN available`, `INFECTED quarantined`, `ERROR refused` ou `held` |
| Mémoire | le worker lit tout le fichier avant l'envoi ; clamd occupe ~1 Go avec ses signatures |
| Vérifié (04/11/2026, `.91`) | par le client de Fichiers, sur de vrais éléments : sain `ready` et `CLEAN`, EICAR `suspicious` et `INFECTED` (`Eicar-Test-Signature`), trop gros `suspicious` et `ERROR refused` ; lignes de test retirées du journal. 150 Mo analysés en 8 s |

Activation : `pomeguac_drive_antivirus_enabled: true`, une fois l'image `drive-icap`
publiée pour `pomeguac_release_version`.

## Volontairement absent

| Fonction | Pourquoi | Pour l'ajouter |
|---|---|---|
| Recherche indexée | Demande le service Find (OpenSearch) | `FEATURES_INDEXED_SEARCH=true` et Find |

## Variables

| Variable | Où | Rôle |
|---|---|---|
| `pomeguac_deploy_drive` | `group_vars/all/main.yml` | Seul flag : VM **et** route HAProxy |
| `pomeguac_drive_hostname` | idem | `fichiers.<domaine>`, à déclarer côté Kemp |
| `pomeguac_drive_backend_host` | idem | Dérivée du groupe `pomeguac_drive` de `hosts.yml` |
| `pomeguac_drive_version`, `pomeguac_drive_port` | idem | Étiquette des images `lasuite/drive-*` ; port publié du frontal (`pomeguac_drive_backend_port` en dérive) |
| `pomeguac_drive_collabora_image` | idem | Image Collabora Online (CODE) |
| `pomeguac_drive_max_upload_size` | idem (200m) | Taille maximale d'un fichier déposé, enregistré par Collabora ou analysé |
| `pomeguac_drive_antivirus_enabled` | idem (`true`) | Antivirus ICAP + ClamAV |
| `pomeguac_drive_collabora_enabled` | idem (`true`) | Édition en ligne |
| `pomeguac_drive_external_api_enabled`, `_external_api_audiences` | idem | API externe (serveur de ressources) et clients dont les jetons sont acceptés |
| `pomeguac_drive_silent_login_enabled` | idem (`true`) | Connexion silencieuse (`prompt=none`) sur la session Keycloak |
| `pomeguac_access_matrix.drive.admin_groups` | `group_vars/all/main.yml` | Groupes dont les membres sont administrateurs Django (`is_staff`, `is_superuser`), recalculés à chaque connexion Keycloak (claim `groups`) par `environments/prod/lasuite/pomeguac_lasuite_auth.py`, monté dans le backend ; un compte local (`createsuperuser`) reste possible |
| `pomeguac_drive_oidc_scopes`, `_oidc_fullname_fields`, `_oidc_shortname_field` | idem | Scopes et claims lus pour le nom |
| `pomeguac_drive_hide_gaufre`, `pomeguac_drive_indexed_search_enabled` | idem (`true`, `false`) | Menu « La Suite » masqué ; recherche indexée (service Find non déployé) |
| `pomeguac_drive_oidc_client_secret` | `secrets.yml` | Écrit par `configure-keycloak.yml` (client `drive`) |
| `pomeguac_drive_django_secret_key`, `_db_password`, `_s3_secret_key` | OpenBao `secret/apps/drive`, lus par `group_vars/all/main.yml` | `openssl rand -hex 32` chacun |

## Déploiement

```bash
cd ansible
ansible-playbook configure-keycloak.yml -e pomeguac_keycloak_admin_password=…   # client "drive"
# reporter les 3 secrets dans secrets.yml, passer pomeguac_deploy_drive: true
ansible-playbook deploy-drive.yml --check --diff
ansible-playbook deploy-drive.yml
ansible-playbook deploy-core.yml --tags haproxy
```

Chaque passage rejoue, de façon idempotente : bucket et versionnement,
migrations Django.

## Vérifié

Rôle exécuté contre un Docker local (03/11/2026, v0.25.3) : 6 conteneurs
sains ; redirection OIDC vers `/api/v1.0/callback/` ; lecture directe du
bucket refusée (403) ; **dépôt de bout en bout** (réservation, PUT sur l'URL
signée à travers le frontal, `upload-ended`, fichier `ready`, relecture
signée identique) ; tâche Celery de renommage exécutée par le worker ; rôle
idempotent. `haproxy -c` (2.8) valide la configuration rendue avec la route
et son exemption. Collabora : discovery sous le nom public, 38 extensions
éditables enregistrées par Drive, éditeur servi par le frontal, discovery et
console non publiés ; séquence WOPI rejouée sur le chemin interne
(CheckFileInfo, GetFile, LOCK, PutFile, relecture, UNLOCK) ; rendu sans
Collabora vérifié. Non vérifié : connexion par Keycloak, dépôt et édition dans un
navigateur derrière HAProxy et le Kemp (taille maximale des requêtes et
websocket `/cool/…/ws` à vérifier sur la VS Kemp).
