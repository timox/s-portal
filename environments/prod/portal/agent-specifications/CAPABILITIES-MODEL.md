> **Document de conception daté — conception de juin 2026 (modèle capabilities déclaré/observé commun agent et cœur).** Implémentation réelle au 24/09/2026 : `api-v2` expose `/api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/*`, `/api/logs` et le proxy `/api/applications/{id}/api/*` (pas `/api/agent/*`, `api-v2/api_v2.py:10-19`) ; `portal-api` a été absorbé par `credentials-api` (`routes/portal_apps.py`, `routes/__init__.py`). Ne pas lire comme l'état courant.

# Modèle « Capabilities » — descripteur d'applications + agents (modèle commun)

## 0. Principes
- **La maquette est la référence** (les écrans définissent les données attendues).
- **Modèle COMMUN** : même enveloppe / entités / auth / erreurs pour l'agent ET le cœur.
- **Déclaré vs observé** : Ansible/inventaire fournit le *déclaré* ; l'agent fournit
  l'*observé* (ce qu'il sait). Le cœur **rassemble et expose les deux** + un **verdict
  factuel** (`ok/drift/missing/unknown/orphan`) — **il ne tranche jamais** quelle valeur
  est « la bonne ».
- **L'agent répond ce qu'il sait, point.** Uniforme sur chaque VM, zéro logique par VM.
- **Aucun secret exposé.** **Pas de cache** (fraîcheur à chaque requête). **Agent
  injoignable = erreur remontée** (`agent_unreachable`), jamais masquée.

---

## 1. Données attendues (depuis la maquette — référence)

`user`, `apps[{name,desc,icon,tone}]`, `connections[{name,proto,status,cred,source,meta}]`,
`sources[{id,label}]`, `credentials[{label,login,ttl,state}]`,
`namedCredentials[{id,label,login,source}]`,
`bastion{maxSlots,slots[],mySessions[]}`, `scans[{date,user,file,dir,size,verdict,action,threat}]`,
`clamav{version,db,updated,sigs}`, `drives[{name,owner,usedGo,totalGo,files,updated}]`,
`services`, `config`, `aclGroups`, `dnsExposure`, `vmsSatellites`, `oidcClients`,
`arch{nodes,edges,services}`, `objects`, `policies`, `simUsers`, `endpoints`,
`headscale`, `aclMatrix`, `logLines`.

(Détail des formes : cf. `PORTAL-DATA-PLAN.md` §1.)

---

## 2. Enveloppe COMMUNE (agent ⟷ cœur)
Requête : `GET <path>`, en-tête `X-Pomeguac-Token: <token>`.
```json
{
  "schemaVersion": "1.0",
  "generatedAt":   "<iso8601>",
  "source": { "kind": "agent" | "core", "host": "<hostname>", "agentVersion": "<v|null>" },
  "data":   { /* §4 */ }
}
```
Erreur : HTTP status + `{ "error": "<lisible>", "code": "<machine>" }`.
Codes : `not_implemented` (501), `agent_unreachable`, `forbidden` (403), `bad_request`.

---

## 3. Entités

### Host (observé)
`{ hostname, ip, os, uptime, dockerVersion, disks:[{mount,size,used,avail,usePct}] }`

### Container (observé)
`{ name, image, digest, status, health, ports:[], mounts:[{source,dest}], restarts, createdAt }`

### Agent (objet first-class = renvoie les propriétés de SON satellite)
```json
{
  "host": "portal-sat1.example.lan",
  "endpoint": "http://10.0.1.86:9098",
  "version": "1.0", "expectedVersion": "1.0",
  "reachable": true, "status": "ok",          // ok | unreachable | version-skew
  "lastSeen": "<iso8601>",
  "properties": { "host": { /* Host */ }, "containers": [ /* Container */ ] }
}
```
L'agent **est** l'objet : `properties` = ce qu'il observe sur son satellite (Host +
Containers). Le cœur n'invente rien — il interroge l'objet agent et l'expose.

### CheckResult (diagnostic à la demande — ÉPHÉMÈRE, non persisté)
Distinct des propriétés/state (qui décrivent l'état) : un **check** est un test ponctuel
exécuté **depuis la VM de l'agent** (sa vue réseau). Le résultat n'est **pas stocké**.
```json
{
  "check": "connectivity",
  "fromHost": "portal-sat1.example.lan",
  "target": { "host": "10.0.0.50", "port": 8080, "scheme": "http", "path": "/" },
  "reachable": true, "httpCode": 200, "latencyMs": 12, "error": null,
  "ranAt": "<iso8601>"
}
```
L'agent déclare les checks qu'il sait faire dans `/capabilities.checks` (extensible :
`connectivity` d'abord, puis tcp, dns, tls-expiry, etc.).

### Application (déclaré + observé)
- **Déclaré** (cœur ← inventaire/manifeste) : `identity{name,description,category,icon}`,
  `status.deployed`, `placement.group`, `routing{hostname,backend,target,enforce,bypass,dns}`,
  `auth{issuer,discovery,clientId,type}`, `authz{enforced,userGroups,adminGroups}`,
  `deps[]`, `ops{backup,healthcheck,logs}`.
- **Observé** (agent) : `placement{host,ip}`, `images[{component,image,declared,observed,match}]`,
  `runtime{status,health,restarts}` (par conteneur).
- **État** : `state{status,divergences[],agent}` (§5).

---

## 4. `data` UNIQUE (identique agent et cœur)
```json
"data": {
  "domain": "...",
  "keycloakIssuer": "...",
  "agents": { "<host>": { "endpoint","version","reachable","status","lastSeen" } },
  "apps":   { "<id>": { /* Application */ } }
}
```
- **Agent** `/properties` : remplit l'**observé** de SA VM (`host` → `placement`, conteneurs
  → `images`/`runtime`). Ne remplit pas le déclaré. `agents` = lui-même.
- **Cœur** `/api/capabilities` : **rassemble** les agents + **complète** le déclaré +
  calcule `state` ; `agents` = toute la flotte.

---

## 5. État / divergences (verdict factuel — pas d'arbitrage)

| déclaré | observé | `status` |
|---|---|---|
| présent | = | `ok` |
| présent | ≠ | `drift` |
| présent | absent (pas running) | `missing` |
| présent | agent injoignable | `unknown` |
| absent | présent (running) | `orphan` |

- **Propriété** comparable : `{declared, observed, match}`.
- **App** : `state{ status (pire des propriétés), divergences:[{field,declared,observed}], agent }`.
- **Global** : déductible (`agents` + somme des `state`).
- Agent `unreachable` → apps de sa VM en `unknown` (cascade), erreur remontée.

---

## 6. Gestion des agents
- **Registre = déclaré** (inventaire : chaque VM → `endpoint`, `version` attendue).
- **Santé = observée** (par requête, sans cache) : `reachable`, `version` réelle →
  `status ∈ {ok, unreachable, version-skew}`.

---

## 7. Endpoints

### Agent (sur chaque VM, service hôte, token-auth)
| Méthode | Path | Réponse |
|---|---|---|
| GET | `/healthz` | `{status:"ok"}` (public) |
| GET | `/capabilities` | `data:{ agentVersion, checks:[...] }` |
| GET | `/properties` | `data:{ host, containers:[] }` (observé de SA VM) |
| POST | `/check/connectivity` | test HTTP `{host,port,scheme,path?,timeoutMs?}` **depuis ce satellite** → `data: CheckResult` (éphémère) |

### Cœur (portal-api, admin) — dont **gestion des agents**
| Méthode | Path | Rôle |
|---|---|---|
| GET | `/api/capabilities` | modèle commun agrégé (déclaré + observé + state + agents) |
| GET | `/api/capabilities/<id>` | une app |
| GET | `/api/agents` | **flotte** : liste des **objets Agent** (santé + `properties` de chaque satellite) |
| GET | `/api/agents/<host>` | un **objet Agent** complet (santé + propriétés du satellite, proxy live) |
| POST | `/api/agents/<host>/check` | **re-vérification** de l'agent (reachable + version) |
| POST | `/api/agents/<host>/check-connectivity` | **diagnostic** : teste un `host:port` HTTP **depuis ce satellite** (proxy) → `CheckResult` éphémère |

**Registre = déclaré par Ansible** (inventaire). Un agent **apparaît/disparaît au
(re)déploiement** — pas de création/suppression via l'API (Ansible possède le cycle
de vie). La « gestion » côté API = **lister / consulter / re-vérifier** les objets
Agent ; le déploiement/màj de l'agent lui-même reste **Ansible**.

---

## 8. Vérification : l'agent SAIT-IL produire l'observé ?
*(commande / champ `docker inspect` → faisabilité)*

| Champ observé | Source agent | OK ? |
|---|---|---|
| `host.hostname` | `hostname` | ✅ |
| `host.ip` | `hostname -I` (1ʳᵉ) | ✅ |
| `host.os` | `/etc/os-release` | ✅ |
| `host.uptime` | `uptime -p` | ✅ |
| `host.dockerVersion` | `docker version --format '{{.Server.Version}}'` | ✅ |
| `host.disks[]` | `df -PB1` | ✅ |
| `container.name` | `docker inspect .Name` | ✅ |
| `container.image` | `.Config.Image` | ✅ |
| `container.digest` | `.Image` (sha256 réel) | ✅ |
| `container.status` | `.State.Status` | ✅ |
| `container.health` | `.State.Health.Status` | ✅ (⚠ `null` si pas de healthcheck) |
| `container.ports` | `.NetworkSettings.Ports` | ✅ |
| `container.mounts` | `.Mounts[].Source/Destination` | ✅ (taille = `du` optionnel, lent sur gros volumes) |
| `container.restarts` | `.RestartCount` | ✅ |
| `container.createdAt` | `.Created` | ✅ |

**Conclusion** : l'agent produit **tout l'observé** via `docker inspect $(docker ps -aq)`
+ commandes système, **sans jamais lire `Config.Env`**. Le **mapping conteneur→app**
et tout le **déclaré** sont faits **par le cœur** (l'agent ne connaît pas le découpage
en apps). Limites assumées : `health` nul sans healthcheck ; services **hors Docker**
(rsyslog, l'agent) non vus ; taille de volume = `du` optionnel.

---

## 9. Règles invariantes
- **Secrets** : `Config.Env` jamais lu ; côté `.env`, deny `SECRET|PASSWORD|TOKEN` + `*_KEY|*_PASS`.
- **Pas de cache.** **Agent down = `agent_unreachable` remonté.** **Cœur ne tranche jamais.**
