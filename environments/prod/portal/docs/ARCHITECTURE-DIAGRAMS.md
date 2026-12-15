# Architecture du portail — diagrammes

Ce document décrit, par des schémas construits depuis le code, les composants du portail
(`portal-web`, `credentials-api`, `api-v2`, agents), le flux d'authentification, le
lancement d'une connexion distante, le lancement d'un navigateur confiné en libre-service
et le cycle de vie d'une session. État du dépôt au 24/09/2026. Seuls les services
déployés selon l'inventaire sont représentés : LinShare, Sync-in et Headscale ont
`pomeguac_deploy_<service>: false` et n'apparaissent pas.

Ce que le dépôt ne dit pas — l'état réel des conteneurs, les valeurs saisies dans
l'interface d'administration — est signalé « non vérifié depuis le dépôt ».

## 1. Composants du portail sur le cœur et leurs liens

Le cœur `portal-core.example.lan` (10.0.1.85) porte l'entrée, l'authentification, le
front, les deux API et l'agent local. Les satellites ne sont joints que par HAProxy (backends
IP) ou par les agents (port 9099).

```mermaid
flowchart TB
    nav["Navigateur"]
    kemp["Kemp LoadMaster (hors dépôt)"]
    subgraph core["Cœur .85 — réseau Docker pomeguac-net"]
        hap["haproxy :443<br/>ft_https, ACL par hôte et chemin"]
        o2p["oauth2-proxy :4180<br/>upstreams = static://202"]
        redis["oauth2-redis<br/>session_store_type redis"]
        web["portal-web :80<br/>nginx, front JSX précompilé"]
        ca["credentials-api :5000<br/>Flask, 20 blueprints"]
        v2["api-v2 :9100<br/>/api/vms, /api/logs, proxy /api/applications/id/api"]
        ag["agent :9099<br/>capability haproxy"]
        pg["pomeguac-postgres<br/>pomeguac_settings, affectations bastion"]
    end
    kc["Keycloak kc.example.com<br/>realm portal (hors dépôt)"]
    bao["OpenBao .84:8200<br/>KV secret/users, secret/apps"]
    guac["guacamole-web .86:8081<br/>guacamole-postgres .86:5432"]
    ga["guac-agent .86:9098<br/>drives"]
    agN["agent 9099 sur chaque satellite<br/>.84 .86 .87 .88 .89 .90"]
    bg["bastion-guac-web .90:8080<br/>contexte /ephnav, sans base"]
    nav -->|"HTTPS"| kemp --> hap
    hap -->|"lua.auth-request /oauth2/auth"| o2p
    o2p --- redis
    o2p -->|"OIDC"| kc
    hap -->|"default_backend"| web
    hap -->|"pomeguac_api_routes → credentials_api"| ca
    hap -->|"pomeguac_api_routes → api_v2 (/api/vms, /api/logs)"| v2
    hap -->|"/api/applications/haproxy/api/"| ag
    hap -->|"/api/user"| o2p
    hap -->|"host guacamole.example.com"| guac
    hap -->|"portail.example.com/ephnav"| bg
    ca --> pg
    ca -->|"AppRole"| bao
    ca -->|"SQL + POST /guacamole/api/tokens"| guac
    ca -->|"GUAC_AGENT_URL"| ga
    ca -->|"BASTION_BROKER_URL = agent .90"| agN
    ca -->|"state : GET /api/vms"| v2
    v2 -->|"AGENTS = pomeguac_api_v2_agents, liste blanche IP"| agN
    v2 -->|"AppRole, secret/apps/id"| bao
```

| Composant | Rôle Ansible | Source du code | Ce qu'il fait |
|---|---|---|---|
| `haproxy` | `pomeguac_haproxy` | `haproxy.cfg.j2` (rendu sur la cible) | Terminaison TLS, sous-requête d'authentification Lua vers oauth2-proxy, routage `/api/*` par `pomeguac_api_routes`, refus 403 par groupe depuis `pomeguac_access_matrix`, limitation de débit (`st_rate_auth` 30/min sur `/oauth2/sign_in`, `st_rate_api` 120/min) |
| `oauth2-proxy` + `oauth2-redis` | `pomeguac_oauth2_proxy` | `oauth2-proxy.cfg.j2` | Provider `oidc`, scope `openid email profile groups`, `set_xauthrequest = true`, `upstreams = ["static://202"]` : il ne proxifie rien, il répond aux sous-requêtes et sert `/oauth2/*` |
| `portal-web` | `pomeguac_haproxy` (compose rendu) | `portal/www/*.jsx`, `index.html`, `build-front.js`, `Dockerfile.web`, `nginx.conf` | Front statique. Les `.jsx` sont des scripts globaux (`window.X`) chargés dans l'ordre d'`index.html` ; `build-front.js` les transpile au build de l'image (`node:20-alpine`) et nginx sert `dist/`. Servi aussi : `/logout` (`logout.html`), `/openapi.yaml` (copie d'`api-preparation/openapi-global.yaml`) |
| `credentials-api` | `pomeguac_credentials_api` | `credentials-api/app.py`, `routes/*.py` | API métier : 19 blueprints via `routes/__init__.py` + `rdweb_sync_bp` (`app.py:70`). Lit l'identité dans `X-Forwarded-Preferred-Username` / `X-Forwarded-User` / `X-Forwarded-Groups` (`auth.py:28-36`). Secrets utilisateurs dans OpenBao (`credential_store.py` → `openbao_store.py`) |
| `api-v2` | `pomeguac_api_v2` | `api-v2/api_v2.py` | API d'exploitation : `GET /api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/capabilities`, `/api/logs` (rsyslog du cœur, `SYSLOG_DIR`), proxy `/api/applications/{id}/api/*` vers l'agent qui déclare l'app (`APP_PROXY`), identifiants lus dans `secret/apps/<id>` |
| `agent` | `pomeguac_agent` | `agent/agent.py` | Un par nœud, même image. Autorisation = `AGENT_ALLOWLIST` (vide sur le cœur, `pomeguac_core_ip` sur les satellites — `main.yml:56`). Capabilities : état du nœud, `haproxy` (socket admin, cœur), `bastion` (`.90`), `acme`, `app:<id>` (`APP_PROXY`) |
| `pomeguac-postgres` | `pomeguac_portal_db` | `credentials-api/db.py` | Base du portail : `pomeguac_settings` (textes, pages d'aide, politique de session), affectations de navigateur confiné, comptes credential (le secret lui-même est dans OpenBao) |

Les routes `/api/*` sont découpées par l'inventaire (`group_vars/all/main.yml`,
`pomeguac_api_routes`) et rendues dans `haproxy.cfg.j2` par la macro `_api_routes.j2` :
`credentials_api` pour `/api/users/*`, `/api/applications/*` (sauf `<id>/api/`), `/api/sessions`,
`/api/policy*`, `/api/catalogue`, `/api/links`, `/api/certs/` ; `api_v2` pour `/api/vms`,
`/api/logs`, `/api/applications/<id>/api/` ; `agent` pour `/api/applications/haproxy/api/` ;
`oauth2_userinfo` pour `/api/user`.

## 2. Flux d'authentification

```mermaid
sequenceDiagram
    participant N as Navigateur
    participant H as haproxy
    participant O as oauth2-proxy
    participant R as oauth2-redis
    participant K as Keycloak
    participant B as backend (portal-web, credentials-api…)
    N->>H: GET https://portail.example.com/
    H->>O: lua.auth-request GET /oauth2/auth (cookie _oauth2_proxy)
    O->>R: lecture de la session
    alt session absente ou expirée
        O-->>H: 401
        H-->>N: 302 /oauth2/sign_in?rd=…
        N->>O: /oauth2/start
        O-->>N: 302 vers Keycloak (authorization code)
        N->>K: authentification (mot de passe, second facteur selon le realm — non vérifié depuis le dépôt)
        K-->>N: 302 /oauth2/callback?code=…
        N->>O: /oauth2/callback
        O->>K: échange du code, id_token + groups
        O->>R: écriture de la session
        O-->>N: Set-Cookie _oauth2_proxy (cookie_expire 125m, cookie_refresh 5m, samesite lax)
    else session valide
        O-->>H: 202 + X-Auth-Request-User / -Email / -Groups
        H->>H: ACL de groupe (pomeguac_access_matrix → {app}_authorized), sinon 403
        H->>B: requête + X-Forwarded-User / -Email / -Groups / -Preferred-Username
        B-->>N: réponse
    end
```

Points tirés du code :

| Fait | Source |
|---|---|
| Hôtes qui contournent la sous-requête (`is_oidc_native`) : aujourd'hui seulement les `haproxy_extra_backends` avec `oidc_native: true` (`pingvin`, `etherpad`). Guacamole et OIDCWarden passent par oauth2-proxy (`pomeguac_haproxy_force_portal_*` non désactivé, défaut `true`) puis par leur OIDC natif | `haproxy.cfg.j2:313-330`, `main.yml:1289`, `:1589-1599` |
| Chemins sans authentification (`no_auth_path`) : `/oauth2/`, `/logout`, `/favicon.ico`, `/robots.txt`, `/api/user`, `/ephnav`, `/api/applications/guacamole-web/drives/upload` (ticket), les chemins d'extension Guacamole | `haproxy.cfg.j2:348-414` |
| Test de groupe : une ACL par groupe, motif exact `(^|,)<groupe>(,|$)` sur `x_auth_request_groups` ; refus `403` si `txn.auth_response_successful` et aucun groupe de la matrice | `haproxy.cfg.j2:21-24`, `:557-614` |
| `/api/user` est servi par oauth2-proxy (userinfo), pas par une API du projet | `pomeguac_api_routes` id `api_user` |
| Déconnexion : `logout.html` tue d'abord la session Guacamole (iframe `?slo=1`, extension logout-redirect), puis `/oauth2/sign_out` qui efface le cookie et appelle `backend_logout_url` (Keycloak `end_session`, `id_token_hint`) | `portal/www/logout.html:14-41`, `oauth2-proxy.cfg.j2:131` |

## 3. Lancement d'une connexion distante — `POST /api/sessions`

Le front (`AppsHome.jsx:121`, `RemoteConnections.jsx`) envoie `{connection_id, source?,
credential_account_id?}`. La route est `routes/launch.py:32`.

```mermaid
sequenceDiagram
    participant N as Navigateur
    participant H as haproxy
    participant C as credentials-api
    participant P as guacamole-postgres .86:5432
    participant V as OpenBao .84:8200
    participant G as guacamole-web .86:8081
    N->>H: POST /api/sessions {connection_id}
    H->>C: (auth-request OK, st_rate_api 120/min)
    C->>P: SELECT connection (nom, protocole, dossier)
    alt la connexion est sous TEMPLATES/
        C->>P: clone dans le dossier personnel de l'utilisateur (_perform_clone), ownership
    end
    C->>P: user_can_read_connection ? sinon 403
    C->>V: resolve_for_launch : secret du compte (explicite, lié à la connexion, ou par défaut)
    alt aucun secret dans le coffre
        C-->>N: 409 credential_no_password (must_reset)
    end
    C->>P: SELECT paramètres de la connexion
    C->>C: build_launch_payload (login = celui STOCKÉ dans la connexion), expires 5 min, jeton JSON auth (JSON_SECRET_KEY)
    C->>G: POST http://10.0.1.86:8081/guacamole/api/tokens (data=jeton)
    G-->>C: authToken
    C-->>N: 200 {url: https://guacamole.example.com/guacamole/#/client/{b64}?token=…}
    N->>H: ouvre l'URL (host guacamole.example.com → bk_guacamole)
    H->>G: WebSocket tunnel
    G->>G: guacd (network_mode host) → RDP/SSH/VNC vers la cible
```

| Fait | Source |
|---|---|
| Un template n'est jamais lancé directement : copie personnelle idempotente puis lancement de la copie | `launch.py:81-115` |
| Le login RDP est celui stocké dans la connexion, jamais l'identité du credential (anti-usurpation) ; le credential ne fournit que le secret | `launch.py:174-186` |
| Plus de chiffrement applicatif : le secret vient d'OpenBao, coffre indisponible = erreur 500 explicite, secret absent = 409 | `launch.py:126-164`, `credential_store.py` |
| URL interne Guacamole `pomeguac_guacamole_internal_url` = `http://10.0.1.86:8081` ; URL publique `GUACAMOLE_INSTANCE_URLS` (`local:https://guacamole.example.com`) | `main.yml:446-447, 1554`, `dot_env.j2:128, 143` |
| Le jeton JSON expire après 5 minutes | `launch.py:199` |

## 4. Navigateur confiné en libre-service — `POST /api/applications/bastion/self-launch`

Le libre-service est actif dans l'inventaire (`pomeguac_bastion_selfservice_enabled: true`,
`main.yml:472`). Les tuiles `category: bastion` du catalogue (Intranet, Webfor2, QlikSense,
applications internes — `main.yml:1518-1534`) portent l'URL cible ; le clic appelle `self-launch`
(`AppsHome.jsx:129`), pas `launch` (réservé aux affectations posées par un administrateur).

```mermaid
sequenceDiagram
    participant N as Navigateur
    participant C as credentials-api
    participant GA as guac-agent .86:9098
    participant A as agent .90:9099 (capability bastion)
    participant BG as bastion-guac-web .90:8080 (/ephnav)
    N->>C: POST /api/applications/bastion/self-launch {url}
    C->>C: BASTION_SELFSERVICE_ENABLED ? cible dans pomeguac_bastion_selfservice_allowed_domains ? groupe requis ?
    alt un navigateur « self » de cet utilisateur est déjà vivant
        C->>A: POST /api/vms/self/agent/bastion/sessions/{cname}/navigate {url} (si cible différente)
    else
        C->>GA: provision_drive(username) — le partage /data/guacamole/drive/{user} doit exister
        C->>A: POST /api/vms/self/agent/bastion/sessions {user, url, name, variant, allowedDomains, bookmarks}
        A->>A: script bastion : démarre le conteneur kiosque, renvoie cname + port RDP
        C->>C: bastion_assignment_upsert (mode self) dans pomeguac-postgres
    end
    C->>C: jeton JSON auth : RDP 127.0.0.1:{port}, kiosk/kiosk, drive /drive/{user}, expires 5 min
    C->>BG: POST http://10.0.1.90:8080/ephnav/api/tokens
    BG-->>C: authToken
    C-->>N: 200 {url: https://portail.example.com/ephnav/#/client/{b64}?token=…}
    N->>BG: via haproxy (host_portal is_ephnav → bk_bastion_guac, sans auth-request)
```

| Fait | Source |
|---|---|
| Un seul navigateur par utilisateur ; relance ou navigation si déjà vivant | `bastion.py:617-646` |
| Le broker est l'agent de `.90` : `BASTION_BROKER_URL = http://10.0.1.90:9099`, chemin `/api/vms/self/agent/bastion/*`, autorisation par liste blanche IP, `X-Forwarded-Groups` retransmis | `bastion.py:66-84`, `main.yml:456` |
| Le partage est créé par `guac-agent` (`.86:9098`) avant le démarrage ; échec explicite `drive_unavailable` sinon | `bastion.py:653-661`, `guac_agent.py:29` |
| Le Guacamole de `.90` n'a pas de base : la connexion RDP est construite dans le jeton | `bastion.py:548-591` |
| Capacité atteinte : `code: cap` ou 429 de l'agent → 503 `full: true` | `bastion.py:680-693` |
| Le navigateur est détruit à la déconnexion (`close_self_bastion`) et par le ménage `BASTION_SELFSERVICE_TTL_MINUTES` (30) | `bastion.py:706-737`, `main.yml:486` |
| Vue utilisateur « Navigateur confiné » (`Bastion.jsx`) : `mine`, `self-stats`, `self-launch`, `self-close` ; vue administrateur : `sessions`, `assign`, `launch`, `targets` | `Bastion.jsx:157-257` |

## 5. Cycle de vie d'une session

Trois horloges indépendantes, tirées de trois sources différentes :

| Horloge | Valeur | Où | Effet |
|---|---|---|---|
| Cookie oauth2-proxy | `cookie_expire = 125m`, `cookie_refresh = 5m` | `oauth2-proxy.cfg.j2:62-63` | Le cookie survit 5 min de plus que la session Keycloak, pour que le sondage du portail constate `active: false` et déconnecte proprement plutôt qu'un 403 brut |
| Session Keycloak (realm `portal`) | `sso_session_idle_timeout: 1800` (30 min), `sso_session_max_lifespan: 7200` (2 h) | `pomeguac_keycloak/defaults/configure.yml:25-32`, appliqué par `tasks/realm.yml` | Autorité : `credentials-api` lit ces valeurs par l'API d'administration (`_realm_timeouts`) et n'en porte aucune copie |
| Inactivité portail | défaut `inactivity_lock_secs = 300`, `lock_countdown_secs = 120` ; bornes 60–3600 s et 15–600 s ; réglable par `PUT /api/policy/session` (stocké dans `pomeguac_settings`) | `session_lifecycle.py:113-118`, `:583-651` | Verrou de l'écran puis déconnexion forcée. La valeur en service est un réglage en base : non vérifiable depuis le dépôt (les commentaires de `haproxy.cfg.j2:424` et de `host_vars` citent 720 s, soit 12 min, comme valeur observée) |

```mermaid
stateDiagram-v2
    [*] --> Authentifie : callback OIDC, cookie posé
    Authentifie --> Actif : IdleWarning.jsx sonde GET /api/users/me/sessions toutes les 30 s
    Actif --> Actif : activité DOM, tunnel Guacamole actif, ou cookie pomeguac_activity frais (activity-beacon.js, rafraîchi par HAProxy pour /akvorado)
    Actif --> Verrouille : idle >= inactivity_lock_secs, ou remainingSecs <= lockCountdownSecs (max_lifespan)
    Verrouille --> Actif : interaction avant la fin du décompte (motif idle seulement)
    Verrouille --> Deconnecte : décompte écoulé → DELETE /api/users/me/sessions
    Actif --> Deconnecte : Keycloak a tué la session (idle 30 min / max 2 h) → active false au sondage
    Deconnecte --> [*] : kill des sessions Keycloak (users/{id}/logout), fermeture des tunnels guacd, fermeture du navigateur confiné self, puis /oauth2/sign_out
```

| Fait | Source |
|---|---|
| Sondage toutes les 30 s (`POLL_MS`), décompte local à partir de `inactivityLockSecs` / `lockCountdownSecs` renvoyés par l'API | `IdleWarning.jsx:41, 179-193, 206-241` |
| La déconnexion forcée tue toutes les sessions Keycloak de l'utilisateur (compte de service `portal-api`, `manage-users`), puis ferme les tunnels guacd (`close_user_tunnels`) et le navigateur confiné self | `session_lifecycle.py:336-388`, `:497-560` |
| Télémétrie client bornée : `POST /api/session-events`, liste blanche d'événements (`session_open`, `idle_warning`, `lock`, `unlock`, `forced_logout`…) | `session_lifecycle.py:54-57`, `:735` |
| Le cookie `pomeguac_activity` est posé sur le domaine parent par `activity-beacon.js` ; HAProxy le rafraîchit pour les chemins `activity_beacon: true` (`/akvorado`) | `activity-beacon.js`, `haproxy.cfg.j2:418-432`, `host_vars/portal-core.example.lan.yml:47` |

## Sources

- `ansible/inventory/group_vars/all/main.yml` (`pomeguac_api_routes`, `pomeguac_access_matrix`, `pomeguac_portal_apps`, `pomeguac_bastion_*`, `pomeguac_api_v2_agents`, `pomeguac_deploy_*`), `host_vars/portal-core.example.lan.yml`
- `ansible/roles/pomeguac_haproxy/templates/haproxy.cfg.j2`, `_api_routes.j2`
- `ansible/roles/pomeguac_oauth2_proxy/templates/oauth2-proxy.cfg.j2`
- `ansible/roles/pomeguac_keycloak/defaults/configure.yml`, `tasks/realm.yml`
- `ansible/roles/pomeguac_config/templates/dot_env.j2`
- `environments/prod/credentials-api/` : `app.py`, `auth.py`, `config.py`, `routes/__init__.py`, `routes/launch.py`, `routes/bastion.py`, `routes/session_lifecycle.py`, `routes/policy.py`, `guac_agent.py`
- `environments/prod/api-v2/api_v2.py`, `environments/prod/agent/agent.py`, `agent/docker-compose.yml`
- `environments/prod/portal/` : `www/index.html`, `www/AppsHome.jsx`, `www/Bastion.jsx`, `www/IdleWarning.jsx`, `www/activity-beacon.js`, `www/logout.html`, `www/data.js`, `build-front.js`, `Dockerfile.web`, `nginx.conf`
