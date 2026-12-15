> **Document de conception daté — écart maquette / backend au 16/06/2026, sur « `portal-api` Node + `credentials-api` Flask ».** Implémentation réelle au 24/09/2026 : `api-v2` expose `/api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/*`, `/api/logs` et le proxy `/api/applications/{id}/api/*` (pas `/api/agent/*`, `api-v2/api_v2.py:10-19`) ; `portal-api` a été absorbé par `credentials-api` (`routes/portal_apps.py`, `routes/__init__.py`). Ne pas lire comme l'état courant.

# Inventaire des appels API manquants — nouveau `front/` vs backend réel

> Comparaison du contrat `front/Portal Admin Design System/ui_kits/portal/openapi.yaml`
> (interface maquettée dans Claude Design) face aux **53 endpoints réels**
> (`portal-api` Node + `credentials-api` Flask). Maj : 2026-06-16.
>
> 3 catégories : **A = à créer** (rien côté backend), **B = existe mais à adapter**
> (renommage / forme différente), **C = déjà OK**.

## Synthèse

| Catégorie | Nb | Effort |
|---|---|---|
| **A — vraiment manquants** | ~30 | Backend neuf |
| **B — existent, à adapter** | ~12 | Renommage / mapping |
| **C — déjà OK** | ~11 | Rien |

Le gros du manque (16 endpoints) = **un seul écran neuf : `PolicyEngine`** (éditeur ACL HAProxy).
Hors PolicyEngine, le reste du portail est à ~80 % déjà couvert (souvent juste à renommer/remapper).

---

## A — VRAIMENT MANQUANTS (à créer côté backend)

### A1. PolicyEngine + RequestInspector — écran ACL HAProxy (NOUVELLE FONCTION, sensible)

| Méthode | Chemin | Rôle | ⚠ |
|---|---|---|---|
| GET | `/api/authz/rules` | Liste ordonnée des règles HAProxy | |
| POST | `/api/authz/rules` | Ajoute une règle | |
| PUT | `/api/authz/rules` | Réordonne / remplace toute la chaîne | |
| DELETE | `/api/authz/rules/{id}` | Supprime une règle | |
| GET | `/api/authz/objects` | Catalogue d'objets ACL (ip/fqdn/header…) | |
| POST | `/api/authz/objects` | Ajoute un objet | |
| PUT | `/api/authz/objects/{id}` | Modifie un objet | |
| DELETE | `/api/authz/objects/{id}` | Supprime un objet | |
| GET | `/api/authz/architecture` | Nœuds + liens du canvas d'archi | |
| PUT | `/api/authz/architecture` | Sauve la disposition | |
| GET | `/api/authz/backends` | Backends HAProxy | |
| POST | `/api/authz/simulate` | Simule une requête dans le pipeline (RequestInspector) | |
| POST | `/api/authz/export` | **Génère haproxy.cfg** depuis règles+objets | 🔴 |
| POST | `/api/authz/validate` | `haproxy -c -f` sur la config générée | 🔴 |
| POST | `/api/authz/import` | Importe une config JSON | 🔴 |
| POST | `/api/authz/apply` | **Recharge HAProxy** (refus si validate ≠ ok) | 🔴 |

🔴 **Alerte sécurité/archi.** Aujourd'hui `haproxy.cfg` est rendu par un **template
Jinja2 Ansible** (source de vérité unique, versionnée). Un endpoint web qui
**génère + applique** une config HAProxy contourne ce modèle : surface d'attaque
critique (un admin portail réécrit le reverse-proxy qui le protège lui-même),
risque de drift code↔runtime, et casse le principe « l'inventaire Ansible = source
de vérité ». **À ne PAS implémenter tel quel sans décision d'archi explicite.**
Options : (a) lecture seule (visualiser les ACL, pas les écrire), (b) générer une
PR/MR Ansible au lieu d'appliquer en live, (c) abandonner cet écran côté prod.

### A2. Transfert sécurisé — moteur AV + drives

| Méthode | Chemin | Rôle | Note |
|---|---|---|---|
| GET | `/api/admin/filetransfer/engine` | Version ClamAV + date des signatures | Donnée dispo côté conteneur, pas exposée |
| POST | `/api/admin/filetransfer/engine/update` | Déclenche `freshclam` | Script existe, pas d'API |
| GET | `/api/admin/filetransfer/drives` | Drives + taux de remplissage | `purge-drive.sh` existe, pas d'API de listing |
| POST | `/api/admin/filetransfer/drives/{name}/purge` | Purge un drive | Logique dans `purge-drive.sh` (cron) |
| POST | `/api/admin/filetransfer/drives/purge` | Purge en masse | idem |

### A3. Configuration — endpoints éclatés

| Méthode | Chemin | Rôle | Note |
|---|---|---|---|
| GET | `/api/admin/config/session` | Paramètres session / SSO | Donnée partielle dans `/api/config` + `/api/admin/info` |
| GET | `/api/admin/config/services` | Matrice de sécurité des services | Aujourd'hui construite côté client depuis `/api/config` |
| GET | `/api/admin/config/dns` | Exposition DNS des sous-domaines | idem (vue client) |
| GET | `/api/admin/config/satellites` | VMs satellites (inventaire Ansible) | **Nouveau** — pas de source côté API |

### A4. Divers

| Méthode | Chemin | Rôle | Note |
|---|---|---|---|
| POST | `/api/credential-accounts/default/renew` | Renouvelle le mot de passe AD du compte défaut | Peut sans doute être couvert par `POST /api/credentials/default` |
| POST | `/api/connections` | Crée une connexion ex-nihilo | Aujourd'hui création **uniquement par clone** d'un template |
| PUT | `/api/connections/{id}` | Met à jour les params de session (résolution, drive…) | Existe en morceaux : `/api/admin/connections/{id}/drive` + `/recording` |
| GET | `/api/connections/{id}` | Détail d'une connexion | Aujourd'hui dérivé côté client depuis la liste |
| GET | `/mss/api/{path}` | Proxy API « Mes Services Sécurisés » (ANSSI) | **Nouveau backend `bk_anssi_api` + route HAProxy** requis |

---

## B — EXISTENT mais à ADAPTER (renommage / forme différente)

| Le front appelle | Le backend a | Adaptation |
|---|---|---|
| `POST /api/launch` (body `{connectionId}`) | `POST /api/launch/{id}?source=` | id en path + `source` |
| `POST /api/connections/{id}/clone` | `POST /api/connections/clone` (id en body) | forme du chemin |
| `GET/POST/PUT/DELETE /api/credential-accounts[/ {id}]` | routes **v3** `/credential-accounts` (présentes, **non branchées**) | activer + préfixe `/api` |
| `GET /api/admin/settings/ttl` | `GET/PUT /api/admin/settings/credential-ttl` | renommage |
| `GET /api/admin/filetransfer/scans?verdict=` | `GET /api/admin/filetransfer/scan-log` | renommage + filtre `verdict` (auj. côté client) |
| `GET /api/authz/groups` | `GET /api/groups` | renommage |
| `GET /api/docker/logs?host&container` (SSE) | `GET /api/docker/logs/{container}?tail` (SSE) | `host` + container en query |
| `GET /api/syslog/stream` (SSE) | `GET /api/syslog/hosts/{host}/{container}?follow=1` (SSE) | forme du chemin |
| `GET /api/tailscale/keys` | `GET /api/headscale/preauthkeys/{user}` | renommage + `user` |

---

## C — DÉJÀ OK (existent tels quels, à brancher)

`GET /api/applications` · `GET /api/categories` · `GET /api/connections` ·
`DELETE /api/connections/{id}` · `POST /api/rdweb/sync` · `GET /api/admin/connections` ·
`GET /api/user` · `GET /api/headscale/nodes` · `GET /api/headscale/routes` ·
`GET /api/keycloak/clients` · `GET /api/docker/containers`

---

## ⚠ Régressions possibles — le nouveau contrat est PLUS ÉTROIT que l'existant

Le contrat reconstruit **ne couvre pas** des fonctions présentes aujourd'hui dans
`portal.js`. Si on bascule sur la nouvelle UI telle quelle, on **perd** (à recâbler
ou assumer) :

- **Bastion éphémère** : `/api/bastion/{mine,assign,sessions,targets,launch}` (5 routes) — aucun équivalent dans le nouveau contrat.
- **Credentials nommés** : `/api/credentials/named[...]` (3 routes).
- **Headscale actions** : expire/delete node, enable/disable/delete route, create preauthkey (le nouveau contrat n'a que les GET de liste).
- **ACL matrix live** : `/api/admin/haproxy-acl` (remplacée par le PolicyEngine, beaucoup plus ambitieux).
- **Credentials par connexion** : `/api/credentials/{id}` GET/POST/DELETE `?source=` (cœur du flux actuel de mot de passe par connexion).

---

## Par où commencer (décision 2026-06-16)

**On ne commence PAS par le bloc A.** PolicyEngine/RequestInspector (A1),
drives/AV (A2), config satellites (A3), proxy MSS (A4) = **à faire plus tard**,
comme projets backend distincts. Le `apply` HAProxy (🔴) reste suspendu à une
décision d'archi.

**On commence par** : rendre la nouvelle interface réelle sur les écrans **déjà
adossés à une API** — catégorie **C** (existe tel quel) + catégorie **B** (simple
renommage/remapping). C'est ~80 % du portail, à risque faible, sans nouveau moteur.

Ordre proposé :
1. Choisir la **stratégie d'intégration** du nouveau front (cf. question en cours).
2. Brancher les écrans **cat. C** (applications, connexions, user, headscale list, logs…).
3. Traiter les **renommages cat. B** (launch, clone, ttl, scans, credential-accounts v3…).
4. **Plus tard** : bloc A, écran par écran, avec décision d'archi pour A1.

## Lecture pour décider « design graphique vs backend »

- **Pur design graphique (Claude Design)** : l'apparence des écrans existants
  (AppsHome, RemoteConnections, Credentials, SecureTransfer journal, LogsViewer,
  ConfigConsole, Sidebar, UserInfo). Leurs données viennent d'endpoints **déjà
  présents** (cat. C) ou **juste à renommer** (cat. B).
- **Backend neuf, pas du design** : tout le bloc **A1 PolicyEngine/RequestInspector**
  (16 routes, dont 4 critiques), **A2 drives/AV**, **A3 config satellites**,
  **A4 MSS proxy**. Ces écrans sont « beaux » dans la maquette mais **n'ont pas de
  moteur** derrière — les afficher en prod = projet backend à part entière.
