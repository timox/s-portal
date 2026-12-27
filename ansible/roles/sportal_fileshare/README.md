# sportal_fileshare — partage Samba du drive utilisateur

Un rôle, deux comportements selon la VM ciblée :

| Sur la VM… | Tâches | Ce que fait le rôle |
|---|---|---|
| qui porte le drive (`sportal_fileshare_host`, VM Guacamole `.86`) | `tasks/server.yml` | déploie le conteneur Samba `fileshare` qui exporte `/data/guacamole/drive` en SMB |
| consommatrice (groupe `sportal_bastion_guac`, VM `.90`) | `tasks/mount.yml` | monte chaque `//<host>/<partage>` en CIFS au chemin `path` via une unité systemd `.mount` |

Le dispatch de `tasks/main.yml` compare `ansible_host` / `inventory_hostname` à
`sportal_fileshare_host` : la VM qui exporte le drive ne le monte jamais sur
elle-même (elle y accède en local).

```mermaid
flowchart LR
    subgraph guac[VM Guacamole .86 — sportal_fileshare_host]
        guacd[guacd] -->|écrit en local| drive[/data/guacamole/drive]
        clam[scanner ClamAV] --> drive
        drive -->|bind /shares/drive| smb[conteneur fileshare<br/>Samba, TCP 445]
    end
    subgraph bastion[VM bastion-guac .90 — consommatrice]
        mount[unité systemd .mount<br/>CIFS vers //.86/drive] --> mp[/data/guacamole/drive]
        kiosk[navigateur confiné] --> mp
    end
    smb -->|SMB 3.1.1, compte de service svcdrive<br/>flux 64 de MATRICE-FLUX| mount
```

## Modèle de sécurité (« Modèle A », décidé le 10/07/2026)

- **Un seul compte de service** `svcdrive`, pas d'authentification par
  utilisateur, pas de jonction AD. L'utilisateur est déjà identifié par Keycloak ;
  l'isolation reste le dossier `<login>` écrit par les applications de confiance.
- `force user = svcdrive` dont l'uid est `sportal_guacamole_uid` (64200) : tout
  fichier déposé par SMB a le même propriétaire que ceux écrits par guacd et par le
  scanner antivirus. Masques `0660` / `2770`, cohérents avec le setgid du drive.
- Pas d'invité : `guest ok = no`.
- Côté client, option `noperm` : l'image Samba n'expose pas proprement les
  permissions POSIX, le contrôle d'accès est fait par le serveur.

## Variables

Les valeurs vivent dans l'inventaire (`group_vars/all/main.yml`), les defaults du
rôle ne sont qu'un filet.

| Variable | Valeur inventaire | Rôle |
|---|---|---|
| `sportal_fileshare_host` | `10.0.1.86` | VM qui exporte le drive (clé du dispatch) |
| `sportal_fileshare_shares` | `drive`, `staging`, `quarantine` (inventaire) | partages SMB : `name`, `path` (même chemin sur serveur et consommateurs), `ro` (montage lecture seule). Le serveur les déclare dans `environments/prod/fileshare/docker-compose.yml` |
| `sportal_fileshare_user` | `svcdrive` | compte de service Samba |
| `sportal_fileshare_uid` | `{{ sportal_guacamole_uid }}` (64200) | uid du compte de service = `force user` |
| `sportal_fileshare_password` | `secrets.yml` | **obligatoire** : le rôle échoue si vide, côté serveur comme côté client |
| `sportal_fileshare_digest` | `sha256:de2f1c14…` | empreinte de l'image `servercontainers/samba` (épinglée par digest, pas par tag — cf. commentaire de l'inventaire) |
| `sportal_fileshare_mount_uid` / `_gid` | `64200` | uid/gid d'affichage du montage CIFS |

## Fichiers produits sur les cibles

| Cible | Fichier | Rendu par |
|---|---|---|
| `.86` | `environments/prod/fileshare/.env` (mode 0600 : `FILESHARE_IMAGE`, `FILESHARE_UID`, `FILESHARE_PASSWORD`) | `templates/fileshare.env.j2` |
| `.86` | `/data/fileshare/shares/drive` (bind de `/shares`, évite le volume anonyme déclaré par l'image) | `server.yml` |
| `.90` | `/etc/samba/drive.cred` (0600) | `mount.yml` |
| `.90` | `/etc/systemd/system/data-guacamole-drive.mount` (nom calculé par `systemd-escape`) | `mount.yml` |

Le compose est `environments/prod/fileshare/docker-compose.yml`, projet `fileshare`,
conteneur `fileshare`, port `445` publié. Un changement du `.env` force un
`recreate` pour que Samba reprenne le compte de service.

## Déploiement

```bash
ansible-playbook ansible/deploy-fileshare.yml          # serveur sur sportal_guacamole, montage sur sportal_bastion_guac
ansible-playbook ansible/deploy-fileshare.yml --tags fileshare
```

Prérequis : `deploy-guacamole.yml` et `deploy-bastion-guac.yml` déjà passés (le
drive doit exister sur `.86`), `sportal_fileshare_password` renseigné.

Vérifications faites par le rôle : conteneur `fileshare` en cours d'exécution
(`docker_container_info` + assert) côté serveur ; `findmnt --types cifs` sur le
point de montage côté client.

## Flux réseau

Autoriser le trafic TCP sur le port 445 depuis les clients du groupe
`sportal_bastion_guac` vers le serveur `sportal_fileshare_host`.

## Pièges

- Le `.env` dédié est distinct du `.env` global rendu par `sportal_config` ; il
  n'est pas versionné.
- Ne pas remplacer l'empreinte de l'image par un tag : le 23/08/2026, `latest` et
  le tag versionné publiés le même jour pointaient deux manifestes différents.
- L'unité `.mount` est `nofail` + `_netdev` : une VM `.90` qui démarre avant `.86`
  ne bloque pas, mais le drive est absent jusqu'au `systemctl start` de l'unité.
