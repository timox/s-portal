> **Document de conception daté — conception de juin 2026 (page Surveillance consommant `/api/agent/*`).** Implémentation réelle au 24/09/2026 : `api-v2` expose `/api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/*`, `/api/logs` et le proxy `/api/applications/{id}/api/*` (pas `/api/agent/*`, `api-v2/api_v2.py:10-19`) ; `portal-api` a été absorbé par `credentials-api` (`routes/portal_apps.py`, `routes/__init__.py`). Ne pas lire comme l'état courant.

# Spec — Page « Surveillance » du portail (sur l'API `/api/agent/*`)

Réf. : `AGENT-API-DESIGN.md` (tiers, namespace, invariants), `ARCHITECTURE-CIBLE.mmd.md`,
`openapi-global.yaml` (endpoints existants), évaluation charge « 250 sessions Guacamole
simultanées ». **Spec fonctionnelle** : décrit ce que la page consomme ; le code de l'API
est du ressort de l'agent api-builder. Aucune implémentation ici.

## 0. Principes (imposés par l'archi)
- **Lecture seule + faits.** La page affiche **observé** (agents) + **déclaré** (inventaire)
  + **verdict factuel** (`ok|drift|missing|unknown`, calculé par **api-v2**, jamais par le front).
  Le front ne tranche pas, n'agrège pas, ne corrèle pas : il **rend** ce que l'API renvoie.
- **Rafraîchissement = POLLING** (intervalle réglable, ex. 5–15 s). **PAS de SSE** dans
  `/api/agent` (API-METHODE §5 / D3). Un suivi live éventuel = canal dédié hors namespace.
- **Admin-gated** : gate oauth2-proxy + groupe `example-admin-portail` au niveau HAProxy.
- **Secrets (S9)** : aucun indicateur n'expose `Env`/secret. Les métriques à secret
  (PostgreSQL, Keycloak) passent par **api-v2** (détient le secret), jamais par l'agent.
- **Enveloppe S3** sur le natif : `{schemaVersion, generatedAt, source, data}`.
- **Erreurs non masquées** : `agent_unreachable`, `haproxy_unreachable`, `upstream_unreachable`,
  `501 not_implemented` → la tuile affiche l'erreur, **jamais** un faux « OK » ni un fallback.

## 1. Sections de la page → indicateurs → endpoint → état

Légende état : **[OK]** existe · **[CODER]** contrat écrit, à implémenter (AGENT-API-DESIGN) ·
**[AJOUTER]** non couvert aujourd'hui · **[EXT]** hors API (Grafana/externe).

### A. Santé de la flotte (vue d'ensemble VM + agents)
- Indicateurs : agent up/down par VM, version, capabilities présentes, verdict déclaré↔observé.
- Endpoint : `GET /api/agent/agents` + `GET /api/agent/capabilities` — **[CODER]** (api-v2, S13b).

### B. HAProxy runtime — **cœur du scénario charge**
- Indicateurs : par backend/serveur → `status` (UP/DOWN), `scur`/`smax` (sessions courantes/max),
  `qcur` (file d'attente), `check_status`, `lastchg` ; par frontend → `scur`, taux ; `info` (uptime,
  process). **Saturation backend guacamole-web** + **file** visibles ici.
- Endpoint : `GET /api/agent/haproxy/runtime` (S16, `show info|stat|servers state`) — **[CODER]**
  (routage HAProxy prod + agent cœur absents ; généraliser le `stats socket` hors flag test).
- ⚠ **Rate-limit / denied** : `show stat` expose `dreq` (req refusées), mais l'anti-brute-force
  `/oauth2/sign_in` (30/min/IP) se lit en **stick-table** (`show table st_rate_auth`). Risque
  **faux positif si IP source partagée (NAT)** → indicateur à exposer. → **[AJOUTER]** : étendre
  `/api/agent/haproxy/runtime` avec un bloc `tables` (ou `GET /api/agent/haproxy/tables`).

### C. Conteneurs par VM (état du plan Docker)
- Indicateurs : `status`, `health` (peut être `null`), `restarts`, image/digest, ports.
- Endpoint **[OK]** transitoire : `GET /api/agent/portail/docker/containers`,
  `GET /api/agent/credential/admin/infra/{host}/containers`. Cible **[CODER]** : `GET /api/agent/host`
  (`/properties` S6-S8) par VM via l'agent.

### D. Ressources hôte (par VM)
- Indicateurs **[OK partiel]** : disques (`mount/used/avail/usePct`), uptime, version Docker →
  `/properties` S7 (cible **[CODER]**).
- Indicateurs **[AJOUTER]** : **CPU / load average / mémoire / réseau (débit)** — **absents de S7**
  (S7 = disques seulement). → étendre `/api/agent/host` avec `data.host.cpu|load|mem|net`, ou
  `GET /api/agent/host/metrics`.

### E. Sessions Guacamole — **le KPI utilisateur (scénario 250)**
- Indicateurs : nb de sessions actives, **taux d'échec d'ouverture**, **temps d'ouverture**
  (clic → affichage RDP), répartition par cible.
- Endpoint **[OK ? à confirmer]** : `GET /api/agent/credential/admin/sessions-stats` (existe — vérifier
  ce qu'il renvoie réellement). Si « taux d'échec » et « temps d'ouverture » n'y sont pas →
  **[AJOUTER]** (dérivés de l'historique connexions Guacamole, côté credential/api-v2).

### F. Zones aveugles spécifiques à la charge — **[AJOUTER]** (les plus critiques)
1. **guacd** (VM guac) : nb de process enfants (1/session), **descripteurs (nofile)**,
   **`nf_conntrack_count` vs max**, **ports éphémères** utilisés. → capability agent dédiée,
   ex. `GET /api/agent/host/runtime` ou bloc `data.host.kernel{fds, conntrack, ephemeralPorts}`.
   *(Mesurable par l'agent local sans secret — il est sur la VM.)*
2. **guacamole-web (Tomcat/JVM)** : **threads actifs vs maxThreads**, **heap JVM + pauses GC**, OOM.
   Guacamole **n'expose pas Prometheus nativement** → nécessite un **JMX exporter** (sidecar) lu/relayé.
   → **[AJOUTER]** capability `guacamole` étendue (ou exporter scrappé par api-v2). **Zone aveugle la plus profonde.**
3. **PostgreSQL** (DB guac) : connexions actives vs `max_connections`, attente pool, locks, latence.
   Lecture = `pg_stat_activity` → **nécessite un secret** → **via api-v2** (jamais l'agent, S9).
   → **[AJOUTER]** `GET /api/agent/host/db` exposé par api-v2 (ou postgres_exporter **[EXT]**).

### G. Logs d'erreur (corrélation incident charge)
- Indicateurs : caractéristiques (quels logs, quel conteneur/VM) + **tail** (contenu récent) ;
  filtrage par niveau/erreur. **Lecture sur le cœur** (rsyslog agrégé, D3), pas de docker-logs distant.
- Endpoint cible **[CODER]** : `GET /api/agent/logs` (liste + caractéristiques) + `GET /api/agent/logs/{id}`
  (tail). Transitoire **[OK]** : `/api/agent/portail/syslog/hosts*`. Le live SSE reste **hors** `/api/agent`.

### H. Auth (rafale Keycloak) — **[EXT]**
- La rafale de 250 code-flows stresse Keycloak (**externe**) : latence `token`/`auth`. Surveillé
  côté **Grafana/Keycloak**, hors de cette page. Indicateur indirect possible côté nous : temps de
  redirection OIDC (dérivable des logs HAProxy). Signalé, non couvert par l'API agent.

## 2. Récapitulatif « endpoints à AJOUTER » (réponse directe)
| # | Endpoint proposé | Pourquoi | Tier |
|---|---|---|---|
| 1 | `GET /api/agent/haproxy/tables` (ou bloc `tables` dans `/haproxy/runtime`) | rate-limit / brute-force (`dreq` + stick-tables), faux positif NAT | agent cœur |
| 2 | extension `GET /api/agent/host` → `data.host.cpu/load/mem/net` | ressources hôte (absentes de S7) | agent |
| 3 | `GET /api/agent/host/runtime` → `kernel{fds, conntrack, ephemeralPorts}`, `guacd{procCount}` | **plafond réel guacd** sur la VM guac | agent guac |
| 4 | capability `guacamole` (JMX) → threads Tomcat, heap/GC JVM | saturation maxThreads / heap (pas de Prometheus natif) | agent guac + exporter |
| 5 | `GET /api/agent/host/db` (PostgreSQL `pg_stat`) | connexions/`max_connections`, locks — **secret → api-v2** | api-v2 |
| 6 | extension `admin/sessions-stats` → `failureRate`, `openLatencyMs` | KPI utilisateur (taux échec / temps d'ouverture) | credential/api-v2 |

## 3. Endpoints déjà disponibles à câbler tels quels
`/api/agent/portail/docker/containers`, `/api/agent/credential/admin/infra[/{host}/containers]`,
`/api/agent/credential/admin/sessions-stats`, `/api/agent/credential/health`,
`/api/agent/portail/syslog/hosts*`, `/api/agent/portail/admin/info`.
*(NB : `/api/agent/portail/admin/haproxy-acl` lit `haproxy.cfg` → viole S19 ; à remplacer par
`/api/agent/haproxy/runtime` pour la surveillance, pas l'ACL.)*

## 4. Comportement front (rappel)
- Polling par section (intervalle réglable), chaque tuile autonome : une section en erreur
  (`agent_unreachable`…) affiche l'erreur **sans** casser les autres (pas de fallback silencieux).
- Code couleur = **verdict renvoyé par l'API** (ok/drift/missing/unknown), jamais calculé au front.
- Aucune action mutante sur cette page (surveillance = lecture). Le pilotage HAProxy (S17
  drain/maint) relève d'une page admin séparée, admin-gated, POST explicite.
