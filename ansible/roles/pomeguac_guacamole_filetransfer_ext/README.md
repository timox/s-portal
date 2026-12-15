# pomeguac_guacamole_filetransfer_ext

Deploie l'extension Guacamole **Secure File Transfer**
(`contributions/guacamole-filetransfer-extension/`) sur la VM qui heberge
`guacamole-web`.

L'extension permet a l'utilisateur Guacamole de deposer des fichiers dans un
**staging** local, scanne par un antivirus externe ; une fois "clean", le
fichier apparait dans le **drive** et devient telechargeable. Aucune API
externe, aucune authentification OIDC autonome (auth implicite via la session
Guacamole, token passe en `?token=`).

## Ce que fait le role

1. Cree `/data/guacamole/extensions/` sur la cible.
2. Fetch le JAR :
   - **priorite** : build local sur le controleur
     (`{{ pomeguac_project_dir }}/dist/guacamole-filetransfer.jar`) ;
   - **fallback** : GitHub release rolling `guacamole-filetransfer-ext-latest`
     (build par `.github/workflows/build-filetransfer-extension.yml`).
3. Copie le JAR vers
   `/data/guacamole/extensions/guacamole-filetransfer.jar`.
4. Redemarre `guacamole-web` si le JAR a change (ou si `*_rebuild=true`).

## Variables

| Variable | Defaut | Role |
|---|---|---|
| `pomeguac_guacamole_filetransfer_ext_download_url` | release rolling | URL du JAR (fallback) |
| `pomeguac_guacamole_filetransfer_ext_dest_dir` | `/data/guacamole/extensions` | repertoire des extensions |
| `pomeguac_guacamole_filetransfer_ext_dest_name` | `guacamole-filetransfer.jar` | nom du JAR |
| `pomeguac_guacamole_filetransfer_ext_container` | `guacamole-web` | conteneur redemarre quand le JAR change (`bastion-guac-web` sur .90) |
| `pomeguac_guacamole_filetransfer_ext_rebuild` | `false` | force re-download + restart |
| `pomeguac_guacamole_filetransfer_ext_restart` | `true` | restart guacamole-web si change |

## Tags

| Tag | Description |
|---|---|
| `filetransfer-ext` | Toutes les taches du role |
| `build` | Recuperation du JAR (`tasks/build.yml`) |
| `deploy` | Copie du JAR + restart guacamole-web (`tasks/deploy.yml`) |

## Prerequis

- `guacamole-web` deploye sur la cible (pomeguac_guacamole ou pomeguac).
- `guacamole.properties.j2` rendu avec la section `filetransfer-*` et
  `filetransfer` dans `extension-priority` (fait par `pomeguac_guacamole`).
- Volumes `/staging` (rw), `/drive` (ro), `/quarantine` (ro) montes dans
  `guacamole-web` (voir `environments/prod/guacamole/docker-compose.yml`).

## Usage

```bash
ansible-playbook ansible/deploy-guacamole-filetransfer-ext.yml \
  -i ansible/inventory/hosts.yml --limit portal-sat1.example.lan

# Forcer un re-download apres rebuild GitHub Actions :
ansible-playbook ansible/deploy-guacamole-filetransfer-ext.yml \
  -i ansible/inventory/hosts.yml --limit portal-sat1.example.lan \
  -e pomeguac_guacamole_filetransfer_ext_rebuild=true
```
