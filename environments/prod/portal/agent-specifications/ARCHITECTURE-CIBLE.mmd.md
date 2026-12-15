> **Document de conception daté — conception du 18/06/2026 (schéma cible 3 tiers sur `/api/agent/*`).** Implémentation réelle au 24/09/2026 : `api-v2` expose `/api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/*`, `/api/logs` et le proxy `/api/applications/{id}/api/*` (pas `/api/agent/*`, `api-v2/api_v2.py:10-19`) ; `portal-api` a été absorbé par `credentials-api` (`routes/portal_apps.py`, `routes/__init__.py`). Ne pas lire comme l'état courant.

# Architecture cible — API `/api/agent/*` (3 tiers)

Schéma de l'architecture cible d'après `AGENT-API-DESIGN.md` (18/06, qui prime sur
les specs antérieures) + `AGENT-SPEC.md` (S1–S19).

Points actés :
- **3 tiers** : `front → HAProxy (gate oauth2 + deny groupe) → api-v2 (agrège, ne tranche pas) → agents (1/VM) → composants`.
- **api-v2** = NOUVEAU service du cœur, sert tout `/api/agent/*`, agrège **déclaré (inventaire)** + **observé (agents)**, calcule le verdict factuel — **ne tranche jamais**. Ni portal-api ni credentials-api.
- **agents** uniformes par VM (S13), **allowlist IP sans token** (D2/S2/S14), découverte de capability entre pairs (S13b).
- **Logs** (D3) : rsyslog **agrège sur le cœur** ; api-v2 lit `/data/syslog/logs`. **Pas** de docker-logs distant, **pas** de SSE dans `/api/agent` (API-METHODE §5).
- Sous-namespaces **natifs** (`haproxy`, `host`, `logs`, `capabilities`, `agents`) vs **relais transitoires** (`credential` → credentials-api vivant ; `portail` → portal-api **gelé**, ne plus rien y ajouter).

```mermaid
flowchart TD
    U["Navigateur (front / maquette)"]
    K["Kemp — TLS + WAF"]

    subgraph CORE["Cœur"]
        O2["oauth2-proxy (OIDC)"]
        HA["HAProxy — gate oauth2 + deny groupe admin (auth-request)"]
        V2["api-v2 (NOUVEAU service)<br/>sert tout /api/agent/*<br/>agrège déclaré (inventaire) + observé (agents)<br/>calcule le verdict factuel — NE TRANCHE JAMAIS"]
        CRED["credentials-api (Flask, vivant)"]
        PORT["portal-api (Node, GELÉ)"]
        RS["rsyslog — agrège logs satellites + conteneurs<br/>/data/syslog/logs"]
        AC["agent cœur<br/>capability haproxy (socket Runtime)"]
    end

    subgraph SAT["Satellites — 1 agent UNIFORME par VM (allowlist IP, pas de token)"]
        AG["agent guac 1.86<br/>/properties, /capabilities, /check, drives"]
        AL["agent linshare 1.87"]
        AO["agent oidcwarden 1.88"]
        AH["agent headscale 1.89"]
    end

    INV[("Inventaire Ansible<br/>source de vérité — allowlist IP + registre des pairs")]
    GRAF["Grafana / Loki (observabilité)"]

    U --> K --> HA
    HA -. "auth-request (user + groupe)" .-> O2
    HA --> V2

    V2 -->|"/api/agent/credential/* — relais transitoire"| CRED
    V2 -->|"/api/agent/portail/* — relais transitoire (ne plus rien ajouter)"| PORT
    V2 -->|"/api/agent/haproxy/* — NATIF"| AC
    V2 -->|"/api/agent/host,capabilities,agents/* — NATIF (découverte S13b)"| SAT
    V2 -->|"/api/agent/logs/* — NATIF (lu sur le cœur, D3)"| RS

    AC -. "socket Runtime : show stat/info, set server (S15-S19)" .-> HA
    INV -.->|"conf + allowlist"| V2
    INV -.->|"conf (port, allowlist, sockets)"| SAT
    RS --> GRAF

    classDef neuf fill:#dff0d8,stroke:#3c763d;
    classDef gel fill:#f2dede,stroke:#a94442;
    classDef relais fill:#fcf8e3,stroke:#8a6d3b;
    class V2,AC,AG,AL,AO,AH neuf;
    class PORT gel;
    class CRED relais;
```

**Légende couleurs** : vert = neuf à construire (api-v2 + agents) · rouge = `portal-api` gelé · jaune = `credentials-api` en relais transitoire.
