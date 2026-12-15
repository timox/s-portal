# pomeguac_haproxy

Reverse proxy principal du Portail Securise. Deploie HAProxy en conteneur Docker avec :

- Routage par hostname (ACLs dynamiques)
- Authentification OAuth2 via script Lua `auth-request` vers oauth2-proxy
- Bypass OIDC natif pour les services qui gerent eux-memes l'authentification (Guacamole, LinShare, Headscale, etc.)
- Rate limiting sur les endpoints d'authentification et d'API
- Support WebSocket/SSE/VPN avec timeouts longs (24h)
- Backends distants avec TLS optionnel (`haproxy_extra_backends`)
- Routes déclarées par des données (`pomeguac_haproxy_routes`), cible de la refonte du gabarit

## Variables principales

| Variable | Defaut | Description |
|----------|--------|-------------|
| `haproxy_state` | `present` | `present` ou `absent` |
| `haproxy_version` | `2.8-alpine` | Version de l'image Docker HAProxy |
| `haproxy_http_port` | `80` | Port HTTP (redirect HTTPS) |
| `haproxy_https_port` | `443` | Port HTTPS |
| `haproxy_rate_limit_auth` | `30` | req/min max sur `/oauth2/sign_in` par IP |
| `haproxy_rate_limit_api` | `120` | req/min max sur les API credentials/connexions par IP |
| `haproxy_timeout_connect` | `10s` | Timeout connexion backend |
| `haproxy_timeout_client` | `60s` | Timeout requete client |
| `haproxy_timeout_server` | `60s` | Timeout reponse backend |
| `haproxy_timeout_tunnel` | `86400s` | Timeout WebSocket/SSE/VPN (24h) |
| `haproxy_ssl_ciphers` | `ECDHE+AESGCM:DHE+AESGCM` | Ciphers TLS |
| `haproxy_ssl_min_version` | `TLSv1.2` | Version TLS minimum |
| `haproxy_config_dir` | `{{ pomeguac_project_dir }}/environments/prod/haproxy` | Repertoire de configuration |
| `haproxy_pem_file` | `/data/certs/haproxy.pem` | Certificat PEM (cert + key) |
| `haproxy_ca_bundle` | `/data/certs/ca-bundle.crt` | Bundle CA |
| `haproxy_extra_backends` | `[]` | Backends supplementaires (services distants) |
| `pomeguac_haproxy_routes_custom` | `[]` | Routes propres au site, au format ci-dessous ; s'ajoutent à `pomeguac_haproxy_routes_auto` |
| `haproxy_networks` | `[pomeguac-net]` | Reseaux Docker du container |

Les variables transverses (domaine, hostnames, feature flags, OIDC) sont documentees dans le [README central](../../README.md).

## Tags

| Tag | Description |
|-----|-------------|
| `haproxy` | Toutes les taches du role |
| `haproxy-config` | Generation de la configuration uniquement |
| `haproxy-deploy` | Deploiement Docker uniquement |
| `haproxy-health` | Verification de sante |
| `haproxy-catalog-check` | Controle en lecture seule du catalogue `pomeguac_api_routes` (`tasks/catalog_check.yml`), jamais inclus dans `haproxy` |

## Scripts Lua

- `auth-request.lua` : subrequest oauth2-proxy (remplace `auth_request` de nginx)
- `haproxy-lua-http.lua` / `http.lua` : bibliotheque HTTP pour Lua
- `json.lua` : stub JSON minimal

## Fichiers generes

```
{{ haproxy_config_dir }}/
  haproxy.cfg
  docker-compose.yml
  lua/
    auth-request.lua
    haproxy-lua-http.lua
    http.lua
    json.lua
```

## Points d'attention

- Certificat wildcard requis pour couvrir tous les hostnames
- DNS Docker (`127.0.0.11:53`) pour la resolution dynamique des containers
- Endpoints publics sans authentification : `/healthz`, `/ping`, `/health`
- Les backends distants sont configurables via `haproxy_extra_backends` (voir `defaults/main.yml` pour le format)
- Les groupes sont comparés comme des éléments complets de la liste séparée par
  des virgules. Ne pas remplacer la macro `exact_group_acls` par `-m sub`, qui
  autoriserait aussi les groupes partageant un préfixe ou un suffixe.

Pour les commandes CLI, voir la section [Index des playbooks](../../README.md#index-des-playbooks) du README central.

## Routes déclarées (`pomeguac_haproxy_routes`)

Cible de la refonte du gabarit : un service se décrit par des données, et
`haproxy.cfg.j2` le rend par une boucle, sans bloc propre au service. Une route
produit à elle seule l'ACL `host_<id>`, le passage de `/oauth2/*` vers
oauth2-proxy, le refus 403 hors groupes (si `access.enforced`), le `use_backend`
et le backend `bk_<id>`.

```yaml
- id: openbao
  match:   { host: openbao.example.com }
  backend: { host: 10.0.0.84, port: 8200, tls: { enabled: true, verify: false } }
  access:  "{{ pomeguac_access_matrix.openbao }}"   # enforced, user_groups, admin_groups
```

| Liste | Contenu | Où |
|---|---|---|
| `pomeguac_haproxy_routes_auto` | services du dépôt, ajoutés selon leur flag `pomeguac_deploy_<service>` | `defaults/main.yml` |
| `pomeguac_haproxy_routes_custom` | routes propres au site | inventaire |

Par défaut, une route passe par l'auth-request du portail (`portal: false` :
OIDC natif seul). Attributs facultatifs : `backend.timeout_server`, `paths`
(sous-routes du même hôte, par exemple un websocket sur son propre backend),
`self_auth` (envois de fichiers exemptés), `admin_paths` (préfixes refusés en 403
hors `access.admin_groups`, même authentifié : console `/admin` de Docs et Fichiers). Les attributs se limitent à ce qu'un
service migré consomme. Migrés : Guacamole, OIDCWarden (`vaultwarden`), OpenBao,
Docs, Fichiers. Restent en blocs dédiés : LinShare, Keycloak, Grafana, Sync-in,
Headscale (tous désactivés), le portail, PharmSap, CRPlus, l'intranet ;
`haproxy_extra_backends` et `haproxy_path_backends` restent en place jusqu'à
leur reprise dans ce format.

Aucune valeur par défaut propre au site dans une route : une variable absente
de l'inventaire fait échouer le rendu.

## Non-régression du rendu

Avant tout changement du gabarit, des defaults, des noms de groupes ou de
l'inventaire touchant l'accès :

| Commande | Ce qu'elle fait |
|---|---|
| `ansible/tests/compare-render.sh [ref]` | Rend, pour `ref` (défaut `HEAD`) et pour l'arbre de travail, chacun avec son inventaire : `haproxy.cfg`, `oauth2-proxy.cfg`, `config.json` du portail, `policy-manifest.json`, `settings.json` d'Etherpad, groupes Keycloak et variables d'accès résolues. Compare hors commentaires et espaces (JSON : clés triées ; `haproxy.cfg` : sections `backend` triées par nom, leur ordre étant sans effet, frontends comparés dans l'ordre). Code retour 1 si un rendu change |
| `cd ansible && ansible-playbook tests/render-snapshot.yml -e snapshot_dir=/tmp/snap` | Instantané seul, sur le contrôleur, sans contacter de VM ; secrets masqués |

Prérequis : `ansible-core` sur le poste. Le script ne valide pas la syntaxe
(`haproxy -c`) : un rendu équivalent à la production hérite de sa validité ;
une différence voulue reste validée par `deploy-core.yml --check --diff`.

## Tests des ACL de groupes

| Commande | Portée |
|---|---|
| `python3 ansible/tests/test-haproxy-group-acls.py` | Sémantique, cas négatifs et invariant du template |
| `bash ansible/tests/test-haproxy-group-acls-integration.sh` | Parseur et comportement HTTP de HAProxy ; nécessite `haproxy` et `curl` |

## Certificats par nom d'hôte (PKI interne)

`haproxy_sni_certs` (liste de `{ host }`, vide par défaut, déclarée dans
`host_vars/portal-core.example.lan.yml`) : pour chaque hôte, `tasks/sni_certs.yml`
écrit `/data/certs/haproxy-sni/<host>.pem` (certificat + chaîne + clé) et le `bind`
HTTPS reçoit `crt /certs/haproxy-sni/`. HAProxy préfère le nom exact au wildcard : les
autres hôtes gardent `haproxy.pem`. Un hôte retiré de la liste voit son PEM supprimé.

| Étape | Fait |
|---|---|
| Choix du certificat | le plus récent de `secret/pki-meta/*` pour le nom, non révoqué (`pki/cert/<serial>`) |
| Émission | si aucun ne reste valide au-delà de `haproxy_sni_renew_days` (30 j) : `pki/issue/internal`, AppRole `pki-issuer`, puis écriture dans `secret/pki-meta/<serial>` comme la page Certificats du portail |
| Rechargement | `tasks/reload.yml` (`USR2`) si un PEM change, sans recréer le conteneur |
| Tâche quotidienne | `ansible/renew-haproxy-certs.yml` pose sur le contrôleur le cron `pomeguac-renew-haproxy-certs` (06:17, journal `logger -t pomeguac-renew-haproxy-certs`) et rejoue les deux fichiers de tâches |

Forcer une réémission : `ansible-playbook renew-haproxy-certs.yml -e haproxy_sni_renew_days=40`.
