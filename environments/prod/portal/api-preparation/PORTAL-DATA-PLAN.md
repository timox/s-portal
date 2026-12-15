> **Document de conception daté — plan données/API de juin 2026 (maquette en référence, `applications.json`, `/api/config`).** Implémentation réelle au 24/09/2026 : `api-v2` expose `/api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/*`, `/api/logs` et le proxy `/api/applications/{id}/api/*` (pas `/api/agent/*`, `api-v2/api_v2.py:10-19`) ; `portal-api` a été absorbé par `credentials-api` (`routes/portal_apps.py`, `routes/__init__.py`). Ne pas lire comme l'état courant.

# Portail — Plan données / API (à relire avant implémentation)

**Principe** : la **maquette est la référence** (son `data.js` / `window.PORTAL`
définit la forme exacte que chaque écran consomme). On **adapte le code/l'API à
la maquette**, jamais l'inverse. Le **store = inventaire Ansible** (rendu en
`.env` / manifeste). **Aucun bypass d'API**, **aucun secret exposé**, chaque
appli déclare **son** endpoint Keycloak.

Modèle formel détaillé : voir [`CAPABILITIES-MODEL.md`](../agent-specifications/CAPABILITIES-MODEL.md).

---

## 1. Propriétés nécessaires (identifiées depuis la référence = maquette)

| Clé (écran) | Forme exacte attendue |
|---|---|
| `user` (Profil) | `name, email, initial` |
| `apps` (Applications) | `[{ name, desc, icon, tone }]` |
| `connections` (RDP) | `[{ name, proto, status, cred, source, meta }]` |
| `sources` (annuaires) | `[{ id, label }]` |
| `credentials` | `[{ label, login, ttl, state }]` |
| `namedCredentials` | `[{ id, label, login, source }]` |
| `bastion` | `{ maxSlots, slots:[{id,user,app,status,port}], mySessions:[{app,container,port}] }` |
| `scans` (Transfert) | `[{ date, user, file, dir, size, verdict, action, threat }]` |
| `clamav` | `{ version, db, updated, sigs }` |
| `drives` | `[{ name, owner, usedGo, totalGo, files, updated }]` |
| `services` (Config) | `[{ name, url, haproxy, dns, groups, status }]` |
| `config` (Config) | `[{ title, rows:[[clé,valeur]] }]` |
| `aclGroups` | `[[ nom, groupe, description ]]` |
| `dnsExposure` | `[[ hostname, libellé ]]` |
| `vmsSatellites` | `[[ service, vm, ip ]]` |
| `oidcClients` | `[[ clientId, type, description ]]` |
| `arch` (PolicyEngine) | `nodes:[{id,x,y,w,h,label,sub,icon,tone,layer}], edges:[{from,to,kind}], services:[{id,name,host,enforce,authz,authzGroups,backend,dns,status,bypass,viaKemp}]` |
| `objects` | `[{ id, name, type, value, note }]` |
| `policies` | `[{ type, title, cond, action, enabled, groups? }]` |
| `simUsers` | `[{ id, name, email, groups, authed }]` |
| `endpoints` (API ref) | `[{ g, m, p, b, a, d }]` |
| `headscale` (VPN) | `nodes/routes/keys` (cf. data.js) |
| `aclMatrix` | `{ services:[…], rows:[{ group, access:[bool…] }] }` |
| `logLines` | `[string]` (flux SSE en réel) |

## 2. Méthodes d'obtention (endpoint + mécanisme + source)

| Propriété | Méthode |
|---|---|
| `user` | `GET /api/user` → `bk_oauth2_userinfo` → oauth2-proxy `/oauth2/userinfo` |
| `apps` | `GET /api/applications` (portal-api, `applications.json`) + mapping `category→icône lucide`, `color→tone` |
| `connections` | `GET /api/connections` (credentials-api) : SQL `guacamole_connection` + binding, par source |
| `sources` | credentials-api `get_all_db_sources()` (`local` + `GUACAMOLE_EXTRA_DBS`) → NEW `GET /api/sources` |
| `credentials`/`namedCredentials` | `GET /api/credential-accounts` : SQL `pomeguac_credential_account` ; `ttl/state` calculés |
| `bastion` | `GET /api/bastion/mine` (SQL) + `GET /api/bastion/sessions` (broker hôte guac) |
| `scans` | `GET /api/admin/filetransfer/scan-log` : SQL `filetransfer_scan_log` ; `dir` = `zone` (ingress→in/egress→out) |
| `clamav` | NEW `GET /api/admin/filetransfer/engine` → agent guac interroge **clamd** (TCP 3310, `VERSION`) |
| `drives` | `GET /api/admin/filetransfer/drives` → agent guac (`/data/guacamole/drive/*`) ; `totalGo` = `df` |
| `services` | manifeste `arch.services` (Ansible ← svc + `pomeguac_access_matrix` + `force_portal`) → projection |
| `config` | manifeste/inventaire : cookie_expire, TLS, rate-limit, observabilité |
| `aclGroups` | manifeste (Jinja) : groupes de `access_matrix` ; description dérivée |
| `dnsExposure` | manifeste (Jinja) : `arch.services` → `[host, name]` |
| `vmsSatellites` | manifeste (Jinja) : `groups['pomeguac_<svc>']` + `hostvars[...].ansible_host` |
| `oidcClients` | manifeste (Jinja) : `*_oidc_client_id` + `DEPLOY_*` + type (convention) |
| `arch`/`objects`/`policies`/`simUsers` | manifeste (FAIT + vérifié : coords + simUsers) |
| `aclMatrix` | manifeste (Jinja) : services × groupes (∈ user+admin groups) |
| `endpoints` | parse `openapi.yaml` |
| `headscale` | portal-api `/api/headscale/*` → **501 lisible** « API non finie » (décidé) |
| `logLines` | SSE `/api/docker/logs/<c>` (local) + `/api/syslog/hosts/<h>/<c>?follow=1` (satellites) |

## 3. Difficultés identifiées

**A. Données absentes de la source → champ dérivé/lossy (≠ maquette à l'identique)**
- `apps.icon` (lucide) + `tone` : la source ne donne qu'emoji + color.
- `aclGroups.description` : `access_matrix` n'a pas de description (dérivée « Accès \<services\> »).
- `oidcClients.type` (public/confidential) : pas une variable → convention codée.
- `config` (cookie_expire/TLS/rate-limit) : valeurs éparpillées, certaines en dur dans les templates.

**B. Sémantique ambiguë (À TRANCHER)**
- `sources` : maquette = **annuaires (AD)** ; source technique = **bases DB Guacamole**. Pas la même chose.

**C. Source incomplète**
- `endpoints` : `openapi.yaml` ne couvre **que credentials-api**, pas portal-api → catalogue partiel.

**D. Dépendance externe à vérifier**
- `clamav engine` : suppose clamd (sas AV) joignable depuis l'agent guac (TCP 3310) sur 1.86. À confirmer.

**E. Cadence de build (contrainte)**
- credentials-api / portal-api = images bakées → 1 build CI chacun. On **batche** par service.

## 4. Décisions ouvertes (à trancher par toi)
1. **`sources`** = bases DB Guacamole, ou annuaires AD ? (sémantique)
2. **Champs lossy (A)** : on **dérive/convention maintenant**, ou on **enrichit la source**
   (config apps avec icône lucide/tone ; descriptions de groupes ; type OIDC) pour que ce soit exact ?

## 5. « Build » = quoi
Reconstruction de l'**image Docker** d'un service via CI (`release.yml`, tag `v*`)
puis push ghcr.io (~8 min). Nécessaire **uniquement** pour les images **bakées**
(credentials-api, portal-api : code copié dans l'image). **Pas de build** pour ce
qu'Ansible rend/rsync au déploiement : **manifeste**, **agent guac**, **`.env`**,
`portal.js`/statiques. Itération rapide = tester la logique en **local** (node/python)
puis **une** release par service.

## 6. Plan d'implémentation (ordre)
1. **Manifeste** (Ansible, **0 build**) : `services`(projection), `aclGroups`,
   `dnsExposure`, `vmsSatellites`, `oidcClients`, `aclMatrix`. Vérif par rendu.
2. **Agent guac** (Ansible, **0 build**) : `drives.totalGo` (df) + `engine` (clamd).
3. **credentials-api** (1 build) : `scans.dir`, proxy `engine`, `GET /api/sources`.
4. **portal-api** (1 build) : `apps.icon/tone`, `headscale/* → 501`, (`/api/capabilities` déjà fait).
5. **endpoints** : parser `openapi.yaml`.
6. Re-câbler la **maquette** sur ces données (sans toucher au design).

## 7. Agent de VM (`pomeguac_agent`) — résout la synchronisation

**Un agent par VM** (cœur + chaque satellite). Généralisation de `pomeguac_guac_agent`.

- **C'est une propriété de déploiement à déclarer** : chaque VM expose
  `agent: { endpoint, version, capabilities:[…] }` (où il est, sa version, ce
  qu'il sait vérifier).
- **Il vérifie TOUTES les propriétés de SA VM** (pas un sous-ensemble) : images +
  **versions réellement en cours**, état conteneurs, drives, clamd/sigs,
  healthcheck, ports… L'agent est la **source live complète** pour sa VM.
- **Déclaré (Ansible) vs observé (agent)** : au déploiement Ansible **(re)définit**
  les propriétés attendues + **déploie/met à jour l'agent et ses capacités** ;
  entre deux déploiements l'agent rapporte l'**observé** live → le cœur agrège et
  peut **comparer** (détection de désync) **sans relancer Ansible par requête**.
- **Cycle de vie = Ansible** : rôle `pomeguac_agent` déployé sur chaque VM ; Ansible
  le versionne et étend ses capacités.
- **Interface** (token-auth) : `GET /healthz`, `GET /capabilities` (version + liste),
  `GET /properties` (objet complet des propriétés de la VM), + actions (ex `/drives`).
- **Agrégation** : le cœur interroge l'agent de chaque VM → `/api/capabilities`
  global. Le live **par-utilisateur** (user, connections, credentials, scans) reste
  une requête directe du cœur (DB + oauth2), **hors agent** (pas des propriétés de VM).

## État déjà fait + vérifié
- Manifeste : `arch.nodes` positionnés (x/y/w/h) + `simUsers`.
- Drives : `GUAC_AGENT_URL/TOKEN` passés au conteneur → `/api/admin/filetransfer/drives` 200 réel.
- `/api/capabilities` (portal-api) : descripteur dynamique dérivé du `.env`, ancré `DEPLOY_*`,
  secrets exclus (build v3.5.2 prêt, **non déployé** — modèle d'abord).
