# pomeguac_guacamole_logout_redirect_ext — extension « Déconnexion → portail »

Dépose sur la VM Guacamole (`portal-sat1.example.lan`, `10.0.1.86`) le JAR de l'extension
Guacamole *Logout Redirect* (JavaScript pur : le bouton « Déconnexion » renvoie vers
le portail au lieu de ne tuer que la session locale), puis redémarre `guacamole-web`.
Le JAR est téléchargé depuis la release GitHub roulante
`guacamole-logout-redirect-ext-latest` du dépôt `<owner>/s-portal`. État au
24/09/2026, établi depuis le rôle et `deploy-guacamole-logout-redirect-ext.yml`.

Source de l'extension : `contributions/guacamole-logout-redirect/` ; build :
`.github/workflows/build-logout-redirect-extension.yml` (simple `jar cf`, pas de Maven).

## Ce que fait le rôle (`tasks/main.yml`)

| Ordre | Tâche | Détail |
|---|---|---|
| 1 | `file` | crée `pomeguac_guacamole_logout_redirect_ext_dest_dir` (`/data/guacamole/extensions`, root `0755`) |
| 2 | `uri` sur `https://api.github.com/repos/<repo>/releases/tags/<tag>` | `Authorization: token {{ pomeguac_github_token }}` (dépôt privé : l'URL `releases/download/...` ne fonctionne pas avec un jeton), `no_log` |
| 3 | `set_fact` | URL API de l'asset nommé `pomeguac_guacamole_logout_redirect_ext_dest_name` |
| 4 | `get_url` | `Accept: application/octet-stream` (GitHub redirige vers S3), `force: {{ ..._rebuild }}` → le JAR n'est retéléchargé que si absent ou si `_rebuild=true` |
| 5 | `docker_container_info guacamole-web` | présence du conteneur |
| 6 | `docker_container` `restart: true` | seulement si `_restart` est vrai, que le téléchargement a changé (ou `_rebuild`) et que `guacamole-web` existe |

Le dossier `/data/guacamole/extensions` est monté par `guacamole-web` en
`/opt/guacamole/extensions-extra:ro` (`environments/prod/guacamole/docker-compose.yml:106`).

## Variables (`defaults/main.yml`)

| Variable | Défaut | Rôle |
|---|---|---|
| `pomeguac_guacamole_logout_redirect_ext_repo` | `<owner>/s-portal` | dépôt GitHub |
| `pomeguac_guacamole_logout_redirect_ext_release_tag` | `guacamole-logout-redirect-ext-latest` | release roulante |
| `pomeguac_guacamole_logout_redirect_ext_dest_dir` | `/data/guacamole/extensions` | destination |
| `pomeguac_guacamole_logout_redirect_ext_dest_name` | `guacamole-logout-redirect.jar` | nom du JAR (et de l'asset) |
| `pomeguac_guacamole_logout_redirect_ext_rebuild` | `false` | forcer le re-téléchargement |
| `pomeguac_guacamole_logout_redirect_ext_restart` | `true` | redémarrer `guacamole-web` après changement |
| `pomeguac_github_token` | — | **requis**, `group_vars/all/secrets.yml` (chargé par `vars_files` du playbook) |

Aucune de ces variables n'est surchargée dans l'inventaire.

## Playbook appelant

`deploy-guacamole-logout-redirect-ext.yml` : `hosts: pomeguac:pomeguac_guacamole`,
`become: true`, `vars_files: inventory/group_vars/all/secrets.yml`, tag
`logout-redirect-ext`. Aucun autre playbook n'inclut ce rôle (`satellite.yml` non plus).

```bash
cd ansible
ansible-playbook deploy-guacamole-logout-redirect-ext.yml --limit portal-sat1.example.lan
# après régénération de la release (workflow_dispatch) :
ansible-playbook deploy-guacamole-logout-redirect-ext.yml --limit portal-sat1.example.lan \
  -e pomeguac_guacamole_logout_redirect_ext_rebuild=true
```

## Pièges

| Constat | Preuve |
|---|---|
| Sans `--limit`, le play vise aussi le **cœur** (`pomeguac`) : le JAR y est téléchargé dans `/data/guacamole/extensions` sans aucun consommateur (pas de `guacamole-web` sur `.85`, donc pas de redémarrage) | `deploy-guacamole-logout-redirect-ext.yml:20` |
| Une nouvelle version de l'extension n'est prise en compte qu'après **régénération de la release** puis `-e ..._rebuild=true` : `get_url` avec `force: false` ne compare pas les contenus | `tasks/main.yml` (`force`) ; `defaults/main.yml` (commentaire) |
| Le rôle ne contrôle pas l'ordre de chargement des extensions (`guacamole.properties` du rôle `pomeguac_guacamole`) ; il ne fait que déposer le JAR | `pomeguac_guacamole/templates/guacamole.properties.j2` |

## Sources

- `ansible/roles/pomeguac_guacamole_logout_redirect_ext/{defaults/main.yml,meta/main.yml,tasks/main.yml}`
- `ansible/deploy-guacamole-logout-redirect-ext.yml`
- `environments/prod/guacamole/docker-compose.yml:106`
- `contributions/guacamole-logout-redirect/`, `.github/workflows/build-logout-redirect-extension.yml`
- `ansible/inventory/group_vars/all/secrets.yml` (clé `pomeguac_github_token`, l. 15)
