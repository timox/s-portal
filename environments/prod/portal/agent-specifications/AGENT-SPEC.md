> **Document de conception daté — conception de juin 2026 (spécifications S1-S19 de l'agent, maquette `data.js` en référence).** Implémentation réelle au 24/09/2026 : `api-v2` expose `/api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/*`, `/api/logs` et le proxy `/api/applications/{id}/api/*` (pas `/api/agent/*`, `api-v2/api_v2.py:10-19`) ; `portal-api` a été absorbé par `credentials-api` (`routes/portal_apps.py`, `routes/__init__.py`). Ne pas lire comme l'état courant.

# Spécification `pomeguac_agent` v1 (testable)

Réf. modèle : `CAPABILITIES-MODEL.md`. Réf. données : la **maquette** (`data.js`).
Chaque spec `S*` est une **assertion vérifiable** par le test (avant généralisation).

## Enveloppe & auth (communes)
- **S1** `GET /healthz` (sans auth) → `200 {"status":"ok"}`.
- **S2 (auth = allowlist IP, PAS de token — choix assumé)** L'agent n'utilise **aucun token**.
  Contrôle d'accès = **IP source ∈ allowlist** (IPs des VM, dérivées de l'inventaire, cf S14) ;
  hors allowlist → `403 {error,code:"forbidden"}`. Rien à stocker/rotaer côté agent. Le gate
  **utilisateur** (oauth2-proxy + groupe admin) est fait **en amont** (HAProxy/cœur) ; l'agent
  ne vérifie QUE l'IP source (+ défense en profondeur sur le groupe pour les actions, cf SAm1).
- **S3** Toute réponse 2xx respecte l'enveloppe :
  `{schemaVersion:"1.0", generatedAt:<iso8601>, source:{kind:"agent",host,agentVersion}, data:{…}}`.
- **S4** Erreur → HTTP status + `{error:<lisible>, code:<machine>}` ; non-implémenté → `501 not_implemented`.

## Capabilities
- **S5** `GET /capabilities` (auth) → `data:{ agentVersion:string, checks:[string] }`,
  `checks` contient `"connectivity"`.

## Propriétés (observé)
- **S6** `GET /properties` (auth) → `data:{ host:Host, containers:[Container] }`.
- **S7** `Host` = `{hostname, ip, os, uptime, dockerVersion, disks:[{mount,size,used,avail,usePct}]}` (tous présents).
- **S8** Chaque `Container` = `{name, image, digest, status, health, ports, mounts:[{source,dest}], restarts, createdAt}`.
  `health` peut être `null` (pas de healthcheck).
- **S9 (INVARIANT SÉCURITÉ)** la réponse `/properties` ne contient **aucune** clé `Env`/`Config.Env`
  et **aucune** valeur matchant `/(SECRET|PASSWORD|TOKEN)/i` ni clé `*_KEY|*_PASS`.
  *(Test : parcourir tout le JSON, asserter 0 occurrence.)*

## Diagnostic (check, éphémère)
- **S10** `POST /check/connectivity` (auth) body `{host, port, scheme?:"http|https", path?, timeoutMs?}` →
  `data: CheckResult{check:"connectivity", fromHost, target, reachable, httpCode?, latencyMs, error?, ranAt}`.
- **S11** Entrée invalide (host vide, port hors 1..65535) → `400 bad_request`. **Pas de persistance** (aucune écriture).
- **S12** `check-connectivity` = GET HTTP(S), timeout borné (défaut 5s, max 15s). **Cibles libres**
  (réseau interne, extrémités déterminées) — pas de restriction de cibles.

## Uniformité & accès
- **S13 (uniforme + proximité)** Même code/binaire et **mêmes fonctionnalités** sur **chaque** VM
  (zéro logique par VM ; seule la conf — port, allowlist, chemins de socket — vient d'Ansible).
  **L'agent le plus proche du composant fait le job** : chaque agent agit sur les composants de
  SA VM. Une capability est donc **active là où son composant est présent localement** (HAProxy →
  agent du cœur ; Guacamole → agent de la VM guac) — c'est de la **conf observée**, pas du code par VM.
- **S13b (découverte de capability entre pairs)** Un agent (ou le cœur) **ne sait pas a priori**
  quel pair détient une capability donnée. La localisation se **découvre** en interrogeant le
  `/capabilities` des pairs (registre des pairs = inventaire, S14). Un agent qui reçoit une requête
  pour une capability **non locale doit pouvoir demander aux autres** (router/relayer vers le pair
  qui la détient). Aucun « qui fait quoi » codé en dur. Si aucun pair ne la déclare → capability
  absente / `501 not_implemented`. Le cœur garde le rôle d'agrégateur, mais la résolution
  « capability → agent » passe **toujours** par la découverte, jamais par une table figée.
- **S14 (accès)** L'agent n'accepte que les requêtes dont l'**IP source ∈ allowlist** = **les IPs des VM**,
  **dérivée de l'inventaire** (non figée : suit les déplacements cœur/satellites). **Pas de token** (S2).
  Hors allowlist → `403`. Service **non exposé** (VLAN interne).
- **S14b (chaîne front → agent)** Un appel `/api/agent/<svc>/*` venant du navigateur est gaté par
  **oauth2-proxy + deny de groupe admin AU NIVEAU HAProxy** (auth-request), puis relayé vers l'agent.
  L'agent voit l'IP du cœur (∈ allowlist) + les headers `X-Forwarded-User/Groups` propagés ; il
  applique la défense en profondeur (SAm1). **Rien à porter par le navigateur** (pas de token).

## Actions mutantes (modèle commun — au-delà de l'observé)
Le socle est lecture seule (observé) ; certaines capabilities exposent des **actions**
(ex: pilotage serveur HAProxy S17). Règles communes :
- **SAm1** Une action est **explicite** (POST), **admin-gated** (groupe vérifié en amont par
  HAProxy/cœur ET défense en profondeur dans l'agent), **jamais** déclenchée par un GET.
- **SAm2** Effet **runtime éphémère assumé** : une action Runtime (drain/maint/weight) n'est PAS
  persistée dans la conf déclarée (Ansible) → **perdue au prochain deploy/reload**. Le cœur
  l'expose comme un **drift runtime↔déclaré** (fait, pas erreur), jamais comme l'état cible.
- **SAm3** Toute action est **journalisée** (qui/quoi/quand/résultat), auditable. Réponse =
  enveloppe S3 `data:{applied, command, result}` (succès) ou `4xx {error,code}` (échec) —
  jamais de succès silencieux ni d'échec Runtime masqué.
- **SAm4** L'agent ne **persiste rien** (cohérent « pas de cache ») : il passe l'action au
  composant cible et ne garde aucun état.

## HAProxy Runtime API (capability conditionnelle)
HAProxy ne tourne que sur le cœur ; cette capability n'existe donc QUE là où le
socket Runtime (`stats socket`) est joignable. Code agent uniforme (S13) : la
présence est **observée** (chemin du socket = conf Ansible), pas codée par VM.
NOUVEL appel natif sous `/api/agent/haproxy/*` (PAS un relais vers portal-api).
- **S15** La capability `"haproxy"` apparaît dans `/capabilities.checks` **uniquement**
  si le socket Runtime est joignable (cœur). Absente ailleurs (l'agent ne déclare
  que ce qu'il sait faire).
- **S16** `GET /haproxy/runtime` (auth) → enveloppe S3, `data:{ info:{version,uptime,
  processNum,...}, frontends:[{name,status}], backends:[{name,status,servers:[{server,
  status,weight,scur,smax,qcur,check_status,lastchg}]}] }`. Source : `show info` +
  `show stat` + `show servers state`. **Observé** pur (l'agent ne juge pas ; le verdict
  déclaré↔observé — backends attendus vs UP — est calculé par le cœur, §5 du modèle).
- **S17 (ACTION mutante — hors « observé »)** `POST /haproxy/servers/<backend>/<server>`
  (auth) body `{action:"ready"|"drain"|"maint"|"enable"|"disable"}` ou `{action:"weight",
  weight:int}` → applique via `set server …`/`enable server`/`disable server`. Succès →
  `data:{applied:true, command, result:""}`. Échec Runtime (serveur inconnu…) →
  `400 bad_request` + message brut. **Pilotage = admin** : gate de groupe posée AVANT
  l'agent (HAProxy/cœur) ; l'agent fait défense en profondeur (refus si pas de groupe admin).
- **S18** Socket absent/injoignable sur un `/haproxy/*` → `503 {code:"haproxy_unreachable"}`,
  **jamais masqué** (cohérent avec `agent_unreachable`). Pas de cache (fraîcheur par requête).
- **S19** L'agent n'expose QUE `show info|stat|servers state` (lecture) + `set/enable/disable
  server` (S17). Il **ne lit ni n'expose** `haproxy.cfg` ni aucun secret (les stats sont
  des métriques — invariant secrets S9 respecté).

---

## Problèmes relevés (avant test)

- **P1 — TRANCHÉ** : `host.ip` = l'**IP déclarée dans l'inventaire** (`ansible_host`). L'IP d'un
  satellite figure dans l'inventaire (et réciproquement) — pas de débat multi-interfaces, pas de
  devinette côté agent.
- **P2 — TRANCHÉ** : `/properties` ne calcule **pas** les tailles de volumes (`du` lent sur gros
  volumes) → réponse rapide. Taille = endpoint dédié à la demande si un écran en a besoin.
- **P3 — `health` nul** sans healthcheck : les consommateurs doivent gérer `null` (non bloquant).
- **P4 — hors-Docker invisible** : rsyslog, l'agent lui-même, éventuel tailscaled ne sont pas
  des conteneurs → non vus. L'objectif « toutes les propriétés » est tenu **pour le périmètre Docker**. Limite assumée.
- **P5 — TRANCHÉ** : pas de sursécurisation. Service HTTP **interne, non exposé**, extrémités
  déterminées → **cibles libres** pour `check-connectivity`. Protection = **allowlist d'IPs (les VM,
  depuis l'inventaire, non figée)** + token (cf. S14).
- **P6 — TRANCHÉ** : **token partagé** (simple) + allowlist d'IPs. Pas de token par agent (sursécu).
- **P7 — agent = service hôte root** (accès Docker) : assumé (comme le broker bastion), token-gated.

## Plan de test (vérifie S1–S13, AVANT généralisation)
Cible = **un seul agent** (la VM guac 1.86, déjà en place). On déploie la nouvelle
version de l'agent **sur cette VM uniquement**, puis un script de conformité asserte
chaque `S*` (dont **S9** : zéro secret ; **S6–S8** : champs présents ; **S10–S12** :
check-connectivity OK + 400 sur entrée invalide). Vert → on généralise aux 6 VM.
