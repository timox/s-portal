> **Document de conception daté — liste d'endpoints compilée en juin 2026 pour l'agent de design (namespace `/api/agent/*`, `portal-api`).** Implémentation réelle au 24/09/2026 : `api-v2` expose `/api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/*`, `/api/logs` et le proxy `/api/applications/{id}/api/*` (pas `/api/agent/*`, `api-v2/api_v2.py:10-19`) ; `portal-api` a été absorbé par `credentials-api` (`routes/portal_apps.py`, `routes/__init__.py`). Ne pas lire comme l'état courant.

# Endpoints fournis — avec attendus (structure & données)

Liste compilée **uniquement** à partir de ce que TU as fourni (briefs `0`→`5`,
manifeste live, contrat proposal figé). **Je n'invente aucun endpoint.** Quand la
structure de réponse n'a pas été spécifiée, c'est écrit `⚠ structure non fournie` et
je liste ce que **l'UI consomme aujourd'hui** (vérifié dans le code) — à valider par
toi, ce n'est pas un arbitrage.

**Légende statut** (cat. issues du débrief connexions) :
`C` prêt · `B` existe mais signature différente · `A` n'existe pas / partiel · `v2` non câblé.

---

## 1. Politique / ACL — le cœur (briefs 1, 2§4, 3§2, 4§2, 5§2)

### `GET /api/policy/manifest` — **LIVE prod** (credentials-api, gate admin) · `C`
État consolidé généré serveur. Schéma = `policy-dataset.sample.json` (déjà intégré
à `data.js`). *« Tu n'as PAS à coder ce moteur. »*
```
{
  arch: {
    nodes[]    : { id, label, sub, icon, tone, layer }   // x/y présents mais IGNORÉS (auto-layout) ; ids réservés client/kemp/haproxy/oauth2/keycloak
    edges[]    : { from, to, kind }                        // kind ∈ flow | auth
    services[] : { id, name, host, enforce, authz, authzGroups[], backend, bypass, viaKemp, dns, status }  // backend → un nodes[].id de layer:'Backends'
  },
  objects[]  : { id, name, type, value, note }              // type ∈ ip|subnet|fqdn|url|header|alias|lua
  policies[] : { type, title, cond, action, enabled }       // type ∈ redirect|ratelimit|auth|header|deny|lua|route ; id injecté à la lecture
  accessMatrix : { "<service>": { enforced, user_groups[], admin_groups[] } }   // <service> ∈ guacamole,vaultwarden,linshare,openbao,grafana,mss,vpn,syncin (cf. proposal)
}
```
> Note : `accessMatrix` + liste des groupes ne sont **pas** dans `policy-dataset.sample.json`
> (le fichier le dit) — ils arrivent via le manifeste/`/api/groups`. La forme d'`accessMatrix`
> ci-dessus est celle figée par le contrat proposal (point suivant). `backends` = les
> `arch.nodes` de `layer:'Backends'`.

### `POST /api/policy/proposal` — admin · **n'applique rien** · `C` (contrat figé, brief 5§2)
```
// requête
{ "accessMatrix": { "<service>": { "enforced": true, "user_groups": ["example-user-x"], "admin_groups": ["example-admin-x","example-admin-portail"] } } }
// réponse 200 (lecture seule — à afficher : diff + inventoryYaml copiable)
{ "proposal": true, "applied": false, "changeCount": 2,
  "changes": [ { "service":"guacamole", "type":"changed", "from":{…}, "to":{…} } ],
  "inventoryYaml": "sportal_access_matrix:\n  guacamole: { … }\n",
  "current": {…}, "proposed": {…} }
```
> v1 = matrice de groupes par service. L'édition de la *chaîne de règles* = plus tard.

---

## 2. Applications (brief 2§1, écrans existants)

| Statut | Méthode · chemin | Attendu |
|---|---|---|
| C | `GET /api/applications` | ⚠ structure non fournie · UI consomme `[{ name, desc, icon }]` (`tone` dérivé front) |
| C | `GET /api/categories` | ⚠ structure non fournie |
| B | `POST /api/launch/{id}?source=` | id en **path** + `?source=` ; renvoie un jeton/URL de lancement |

---

## 3. Connexions distantes (brief 2§1-2, 3§3-4)

| Statut | Méthode · chemin | Attendu |
|---|---|---|
| C | `GET /api/connections` | UI consomme `[{ id, name, proto(RDP/SSH/VNC), status(ready/expired), cred, source, meta? }]` |
| A | `GET /api/connections/{id}` | **n'existe pas** (détail dérivé client-side de la liste) |
| A | `POST /api/connections` | **n'existe pas** (création uniquement par clone de template) |
| A | `PUT /api/connections/{id}` | **partiel** : existe en morceaux `/api/admin/connections/{id}/drive` + `/recording` |
| C | `DELETE /api/connections/{id}` | — |
| B | `POST /api/connections/clone` | id du modèle dans le **corps** |
| C | `POST /api/rdweb/sync` | resync RDWeb |
| C | `GET /api/admin/connections` | toutes les connexions (admin) |
| C | `GET/POST/DELETE /api/credentials/{id}?source=` | **mot de passe par connexion** (multi-source) — cœur du flux ; secret masqué `********` |

> ⚠ Les 3 routes `A` (GET/POST/PUT connexions) sont une **question ouverte** (brief 3§6) :
> à coordonner avec toi avant toute création, pas à trancher ici.

---

## 4. Identifiants (brief 2§1, 3§4, 4§3)

| Statut | Méthode · chemin | Attendu |
|---|---|---|
| C | routes `credential-accounts` (CRUD) **ou** `/api/credentials/named[…]` (3 routes) | ⚠ **deux libellés fournis** (brief 2 vs 3) → lequel est le vrai ? · UI consomme `[{ id, label, login, source }]` |
| C | `GET|PUT /api/admin/settings/credential-ttl` | politique TTL des secrets |

---

## 5. Transfert sécurisé (brief 2§1, 2§5)

| Statut | Méthode · chemin | Attendu |
|---|---|---|
| C | `GET /api/admin/filetransfer/scan-log` | **réel** ; filtre verdict côté client · UI consomme `[{ date, user, file, dir(in/out), size, verdict(sain/infected/error), action, threat? }]` |
| v2 | moteur antivirus (version/màj signatures), drives (remplissage/purge) | non câblé |

---

## 6. Configuration (brief 1B, 2§6)

| Statut | Méthode · chemin | Attendu |
|---|---|---|
| C | `GET /api/groups` | groupes ACL · ⚠ structure non fournie · UI consomme `[role, groupeKeycloak, description]` |
| C | `GET /api/keycloak/clients` | clients OIDC (écran existant) · ⚠ structure non fournie |
| ? | `GET /api/config` | cité comme principe (« tout passe par l'API ») · ⚠ structure non fournie |
| v2 | services / DNS / **satellites** | satellites = données inexistantes |

---

## 7. Identité (brief 2§1)

| Statut | Méthode · chemin | Attendu |
|---|---|---|
| C | `GET /api/user` | userinfo OIDC : claims + `groups[]` (écran existant) |

---

## 8. Logs & observabilité (brief 2§1, 5§1)

| Statut | Méthode · chemin | Attendu |
|---|---|---|
| C | `GET /api/docker/containers` | liste conteneurs (écran existant) |
| C | `GET /api/docker/logs/{container}` | **SSE** (flux) |
| C | `GET /api/syslog/hosts/{host}/{container}?follow=1` | **SSE** (flux) |

---

## 9. Bastion éphémère (brief 3§4 — design only, « on s'en occupe ensemble »)

| Statut | Méthode · chemin | Attendu |
|---|---|---|
| C | `/api/bastion/{mine, assign, sessions, targets, launch}` | ⚠ structure non fournie · UI consomme : slots `{ id, user, app, status, port }`, mes sessions `{ app, container, port }` |

---

## 10. VPN Headscale (brief 2§2, 3§4, 4§4 — stand-by / v2)

| Statut | Méthode · chemin | Attendu |
|---|---|---|
| C | `GET /api/headscale/nodes` · `GET /api/headscale/routes` | lecture (listes) |
| C | `GET /api/headscale/preauthkeys/{user}` | clés pré-autorisées |
| A | expire/supprimer nœud, activer/désactiver/supprimer route, créer clé | **manquent** dans le nouveau contrat |
| v2 | écran VpnAdmin | bloqué sur la segmentation réseau |

---

## 11. MSS / ANSSI — `v2` non câblé (brief 2§5)
Proxy d'API externe, aucun moteur derrière aujourd'hui.

---

## Ce qu'il me manque de TOI (structure non fournie)
- Réponse de : `/api/applications`, `/api/categories`, `/api/groups`, `/api/keycloak/clients`, `/api/config`, `/api/bastion/*`.
- **Identifiants nommés** : `credential-accounts` ou `/api/credentials/named` ?
- Confirmation du sort des 3 routes connexions cat `A`.
