> **Document de conception daté — conception du 18/06/2026 (namespace cible `/api/agent/*`, 3 tiers).** Implémentation réelle au 24/09/2026 : `api-v2` expose `/api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/*`, `/api/logs` et le proxy `/api/applications/{id}/api/*` (pas `/api/agent/*`, `api-v2/api_v2.py:10-19`) ; `portal-api` a été absorbé par `credentials-api` (`routes/portal_apps.py`, `routes/__init__.py`). Ne pas lire comme l'état courant.

# Design cible — API `/api/agent/*` (livrable api-builder Phase 2)

Réf. : `AGENT-SPEC.md` (S*), `CAPABILITIES-MODEL.md` (§), `API-METHODE.md`, `openapi-global.yaml`.
Ce document **acte les décisions** prises et le **design cible** ; il prime sur les zones
floues des specs antérieures. Style : assertions factuelles, la maquette reste la référence.

## 0. Décisions actées (2026-06-18)

- **D1 — Trois tiers.** L'API de traitement des demandes est une **instance dédiée `api-v2`**,
  **distincte des agents**. Architecture :
  `front → HAProxy (gate oauth2 + groupe) → api-v2 (traite/agrège) → agents (observé par VM)`.
  `api-v2` n'est NI portal-api (Node, gelé) NI credentials-api : c'est un nouveau service.
- **D2 — Pas de token.** Auth agent = **allowlist IP** (inventaire) uniquement. Le token de
  `pomeguac_guac_agent` devient legacy, à retirer. (Confirme S2/S14.)
- **D3 — Logs consultés sur le cœur.** rsyslog **agrège tous les logs (satellites + conteneurs)
  sur le cœur** avant Grafana. L'API décrit les **caractéristiques** des logs (quels logs,
  gérés par rsyslog) et les **lit sur le cœur** (`/data/syslog/logs`). **JAMAIS** de collecte
  par docker-logs sur les VM distantes. Les endpoints `/docker/logs/{c}` par satellite sont
  **abandonnés** (cohérent CLAUDE.md Observabilité).
  **SSE temps réel = faisable mais PAS via l'API** : l'API ne sert que caractéristiques +
  contenu (tail) lus sur le cœur ; un suivi live SSE passe par un **canal dédié, hors du
  namespace `/api/agent`** (conforme API-METHODE §5 : pas de flux dans l'API).

## 1. Les trois tiers

| Tier | Rôle | Auth | Hôte |
|---|---|---|---|
| **api-v2** | Traite les demandes front, agrège déclaré (inventaire) + observé (agents), calcule le verdict factuel, sert tout `/api/agent/*`. **Le cœur ne tranche jamais** (§5 du modèle). | en amont : oauth2-proxy + deny groupe (HAProxy) | cœur |
| **agents** | Uniformes par VM (S13), exposent l'**observé** local (`/properties` S6-S8, `/capabilities` S5, `/check/connectivity` S10) + capabilities locales (HAProxy socket sur le cœur, drives sur guac). Le plus proche du composant fait le job (S13). | **allowlist IP** (D2), pas de token | chaque VM |
| **composants** | HAProxy, Docker, rsyslog, Guacamole, Keycloak… | — | — |

`api-v2` parle aux agents par **découverte** (S13b) : il interroge `/capabilities` des pairs
(registre = inventaire), route la demande vers l'agent qui détient la capability ; aucun pair →
`501 not_implemented`. Aucune table « qui fait quoi » figée.

## 2. Namespace `/api/agent/*` (taxonomie cible)

`<domaine>` = capability **fonctionnelle**, jamais le nom du conteneur backend.

| Sous-namespace | Nature cible | État aujourd'hui |
|---|---|---|
| `/api/agent/haproxy/*` | **natif** — agent du cœur lit le socket Runtime (S15-S19) | contrat écrit ; **routage HAProxy + agent à coder** |
| `/api/agent/host/*` (ou `/properties`) | **natif** — observé VM (S6-S9) via agent | guac-agent partiel (drives) |
| `/api/agent/logs/*` | **natif** — `api-v2` lit l'agrégation rsyslog du cœur (D3) : liste des logs + caractéristiques + contenu | aujourd'hui `/api/agent/portail/syslog/*` (relais, à reprendre dans api-v2) |
| `/api/agent/capabilities`, `/api/agent/agents/*` | **natif** — `api-v2` agrège la flotte + verdict (§7 du modèle) | non implémenté |
| `/api/agent/credential/*` | **relais transitoire** → credentials-api (Flask, vivant) | relais HAProxy (strip), à terme natif |
| `/api/agent/portail/*` | **relais transitoire** → portal-api (Node, **gelé**) | relais ; migrer vers api-v2/agents, **ne plus rien ajouter** |

## 3. Invariants (inchangés, imposés partout)

- **Enveloppe S3** sur tout 2xx natif : `{schemaVersion, generatedAt, source, data}`. Les relais
  tolèrent la forme backend brute le temps de la transition ; le natif impose l'enveloppe.
- **Erreurs** fermées : `not_implemented` (501), `agent_unreachable`, `upstream_unreachable`,
  `forbidden` (403), `bad_request`, `haproxy_unreachable` (503). Jamais masquées, pas de fallback.
- **Secrets** : `Config.Env` jamais lu ; deny `SECRET|PASSWORD|TOKEN` + `*_KEY|*_PASS` (S9).
  Les proxys à secret (Keycloak Admin, Headscale API key) restent **cœur/api-v2**, jamais agent.
- **Pas de cache** (fraîcheur par requête). **Actions mutantes** = POST, admin-gated, runtime
  éphémère exposé comme drift, journalisées (SAm1-4).

## 4. Défauts à corriger (relevés Phase 1, indépendants de la cible)

1. **`/api/agent/credential/health` → 404** (`system.py:14` non préfixé `/api`). + `health/docs/
   openapi.yaml` documentés « publics » mais **gatés oauth2** (absents de `no_auth_path`).
2. **SSE cassé via le namespace agent** (le strip pré-empte `bk_portal_api_sse`) — devient sans
   objet avec D3 (logs lus sur le cœur, pas en SSE docker distant).
3. **`/api/agent/haproxy/*`** : contrat présent, **routage HAProxy prod absent + agent non codé**.
4. **`/admin/haproxy-acl` lit `haproxy.cfg`** → viole S19 ; remplacé par `/api/agent/haproxy/runtime`.

## 5. Roadmap (api-builder Phase 3+)

- **P1** — Implémenter l'**agent HAProxy** (socket Runtime, S15-S19) + router `/api/agent/haproxy/*`
  dans HAProxy (généraliser le `stats socket` hors flag test). Valider sur l'instance test.
- **P2** — Refondre `pomeguac_guac_agent` → **agent générique no-token** (allowlist IP) :
  `/capabilities`, `/properties` (S6-S9), `/check/connectivity`. Test S1-S13 sur 1.86 d'abord.
- **P3** — Créer **`api-v2`** : agrégateur (`/api/agent/capabilities`, `/api/agent/agents/*`),
  découverte S13b, lecture des **logs du cœur** (D3, `/api/agent/logs/*`).
- **P4** — Bascule progressive des relais `portail` (observé → agent ; métier → api-v2) ;
  retrait des SSE/docker-logs distants ; `headscale/*` → `501` (décision PORTAL-DATA-PLAN).
- **P5** — Convergence `credential` : credentials-api sous enveloppe S3, `/api/agent/credential/*`
  devient natif (fin du strip-relais).

## 6. À arbitrer (signalé, non tranché)

- Nommage `/api/agent/<svc>` (câblé) vs `/relay/*` (API-METHODE §6.4) — **proposé : garder
  `/api/agent`** (déjà en place, front câblé dessus).
- Redondance v2/v3 comptes nommés (`/credentials/named` vs `/credential-accounts`).
- Gouvernance ACL : `/policy/*` vs `/authz/*` vs `/admin/haproxy-acl`.
- `api-v2` : langage/techno (Python aligné credentials-api ? autre ?) — à décider avant P3.
