# pomeguac_docs

Docs, l'éditeur collaboratif de La Suite numérique
([suitenumerique/docs](https://github.com/suitenumerique/docs)), déployé en
Docker Compose réduit sur une VM satellite. Version épinglée :
`pomeguac_docs_version` (`v6.0.4`).

## Ce qui tourne

| Conteneur | Image | Rôle |
|---|---|---|
| `docs-frontend` | `lasuite/impress-frontend` | Seul port publié (`pomeguac_docs_port`, 8083). Sert l'éditeur, répartit `/api`, `/collaboration` (websocket), `/media` |
| `docs-backend` | `lasuite/impress-backend` | API Django, OIDC |
| `docs-yhub` | `lasuite/impress-yhub` | Serveur de collaboration : détient le contenu des documents |
| `docs-convert` | `lasuite/impress-y-provider` | Conversion markdown, html, pdf, docx |
| `docs-db` | `postgres:16` | Deux bases : `docs` (Django) et `yhub` |
| `docs-redis` | `valkey/valkey:8-alpine` | Index 0 : état vivant de la collaboration (append-only) ; index 1 : cache et sessions |
| `docs-s3` | `rustfs/rustfs` | S3 interne non publié : pièces jointes, historique des versions (bucket versionné) |

Tous sur `pomeguac-net`, données dans `pomeguac_docs_data_dir` (`/data/docs`).

## Écarts avec l'exemple Compose amont

| Amont | Ici | Pourquoi |
|---|---|---|
| Deux Redis/Valkey | Un seul, index séparés, append-only, sans éviction | Une VM, quelques centaines d'utilisateurs |
| S3 externe, en https | RustFS dans la pile, en http interne | Le S3 ne sert qu'à Docs et n'est jamais exposé |
| Appels entre services par l'adresse publique | Par `http://docs-frontend:8083` | L'adresse publique traverserait le Kemp et l'auth-request du portail, qui bloque les appels sans session |
| Images `latest` | Étiquette épinglée | Pas de montée de version subie |

Conséquences dans les gabarits : `DJANGO_ALLOWED_HOSTS` accepte `docs-frontend` ;
le frontal pose `X-Forwarded-Proto: https` vers le backend (le trafic public
arrive toujours en TLS) ; `/media/` lit `http://docs-s3:9000`.

## Clés

Deux paires RSA dans `keys/` (`backend.pem`, `yhub.pem`), générées au premier
déploiement et jamais remplacées. Le backend et le serveur de collaboration
s'appellent dans les deux sens ; chacun signe ses appels avec sa clé, l'autre
vérifie par la clé publique publiée (`/api/v1.0/jwks`, `/collaboration/jwks/v1`).
Une clé commune permettrait à l'un de se faire passer pour l'autre : l'amont
l'interdit.

## Variables

| Variable | Où | Rôle |
|---|---|---|
| `pomeguac_deploy_docs` | `group_vars/all/main.yml` | Seul flag : déploiement sur la VM **et** route HAProxy du cœur |
| `pomeguac_docs_hostname` | idem | `docs.<domaine>`, à déclarer côté Kemp |
| `pomeguac_docs_backend_host` | idem | Dérivée du groupe `pomeguac_docs` de `hosts.yml`, jamais recopiée |
| `pomeguac_docs_version`, `pomeguac_docs_port` | idem | Étiquette des quatre images `lasuite/impress-*` ; port publié du frontal (`pomeguac_docs_backend_port` en dérive) |
| `pomeguac_docs_homepage_enabled` | idem (`false`) | Page d'accueil publique affichée sans session Docs ; `false` = connexion directe |
| `pomeguac_docs_silent_login_enabled` | idem (`true`) | Connexion silencieuse (`prompt=none`) sur la session Keycloak |
| `pomeguac_access_matrix.docs.admin_groups` | `group_vars/all/main.yml` | Groupes dont les membres sont administrateurs Django (`is_staff`, `is_superuser`), recalculés à chaque connexion Keycloak (claim `groups`) par `environments/prod/lasuite/pomeguac_lasuite_auth.py`, monté dans le backend ; un compte local (`createsuperuser`) reste possible |
| `pomeguac_docs_oidc_scopes`, `_oidc_fullname_fields`, `_oidc_shortname_field` | idem | Scopes et claims lus pour le nom (`given_name`, `family_name`) |
| `pomeguac_docs_oidc_client_secret` | `secrets.yml` | Écrit par `configure-keycloak.yml` (client `docs`) |
| `pomeguac_docs_django_secret_key`, `_db_password`, `_y_provider_api_key`, `_s3_secret_key` | OpenBao `secret/apps/docs`, lus par `group_vars/all/main.yml` | À générer une fois : `openssl rand -hex 32` chacun |

Le rôle échoue explicitement si l'une de ces valeurs manque.

## Accès

Route déclarée `pomeguac_haproxy_route_docs` (rôle `pomeguac_haproxy`) :
auth-request du portail, refus 403 hors `pomeguac_access_matrix.docs`, puis
OIDC natif de Docs contre le realm `portal` (session Keycloak déjà ouverte :
connexion transparente). Flux 88 à 90 de `MATRICE-FLUX.md`.

Deux envois sont exemptés de l'auth-request (attribut `self_auth` de la
route) : l'import d'un document (POST `/api/v1.0/documents/`) et les pièces
jointes (`/attachment-upload/`). L'auth-request met tout le corps en tampon et
rejette en 500 tout envoi de plus de ~13 Ko ; ces deux requêtes restent
authentifiées par la session de Docs (cookie `docs_sessionid` exigé).

## Déploiement

```bash
cd ansible
ansible-playbook configure-keycloak.yml -e pomeguac_keycloak_admin_password=…   # client "docs"
# reporter les 4 secrets dans secrets.yml, passer pomeguac_deploy_docs: true
ansible-playbook deploy-docs.yml --check --diff
ansible-playbook deploy-docs.yml
ansible-playbook deploy-core.yml --tags haproxy
```

Chaque déploiement rejoue, de façon idempotente : création du bucket et
versionnement, schéma du serveur de collaboration (`yarn init-db`), migrations
Django. Une montée de version se fait en changeant `pomeguac_docs_version`
puis en relançant le playbook (lire `UPGRADE.md` de l'amont avant).

## Vérifié

Rôle exécuté contre un Docker local (03/11/2026, v6.0.4) : 7 conteneurs sains ;
redirection OIDC vers `/api/v1.0/callback/` ; création et lecture d'un
document ; pièce jointe déposée dans le S3 puis relue par la signature de
`/media-auth` ; conversion markdown aller-retour ; troisième passage sans
aucun changement. Non vérifié : connexion réelle par Keycloak, websocket dans
un navigateur derrière HAProxy.
