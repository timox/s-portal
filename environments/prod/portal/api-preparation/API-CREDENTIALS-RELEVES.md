> **Document de conception daté — relevés de juin 2026 accompagnant `credentials-api/openapi.yaml` (fichier aujourd'hui désynchronisé du code, cf. `docs/03-architecture/API-MODELE-OBJETS.md`).** Implémentation réelle au 24/09/2026 : `api-v2` expose `/api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/*`, `/api/logs` et le proxy `/api/applications/{id}/api/*` (pas `/api/agent/*`, `api-v2/api_v2.py:10-19`) ; `portal-api` a été absorbé par `credentials-api` (`routes/portal_apps.py`, `routes/__init__.py`). Ne pas lire comme l'état courant.

# credentials-api — relevés & questions (à trancher)

Note d'accompagnement du contrat `environments/prod/credentials-api/openapi.yaml`
(refondu sur base fonctionnelle, méthode `API-METHODE.md`).

## 0. Principe — c'est une API GLOBALE, pas une API d'interface
L'API **sert** l'interface mais **ne s'y réduit pas** : elle peut servir d'autres
consommateurs (intégrations, automatisation, agent…). Conséquences :
- La **maquette = référence des FORMES de données** que l'UI consomme (choix
  co-décidés), **pas une borne du périmètre**. On aligne les réponses sur la maquette
  *pour les écrans concernés*, on ne supprime pas un endpoint au motif qu'aucun écran
  ne l'utilise.
- Un endpoint **sans écran UI** (ex. intégration interne) est **légitime**, pas un
  défaut de structuration. ⇒ mes ex-R3/R4 étaient mal cadrés (corrigés en §3 ci-dessous).

**Nommage (cible) — trois espaces de noms sous `/api/` :**
- `/api/credential/*` → credentials-api (existant).
- `/api/portail/*` → portal-api (existant).
- `/api/agent/*` → **tout NOUVEL appel** ne relevant ni de portal ni de credential
  (fonctions propres de l'agent : propriétés VM, checks, agrégation flotte… + relais éventuel
  `/api/agent/portail/*` + `/api/agent/credential/*`).

> Aujourd'hui les backends servent **sans préfixe** ; le **swagger global publié**
> (`http://10.0.1.80:5055/api/docs`, 85 opérations) décrit la **cible**. L'alignement
> (routage HAProxy de strip de préfixe, lien plutôt que copie) est une **tâche à part**.

---

## 1. Questions à trancher (réponses attendues de ta part)

> Réponds directement sous chaque question.

### Q1 — Identifiants nommés : surface v2 ou v3 ? (ex-R1)
**Contexte** : deux familles d'API coexistent pour les « comptes credential
réutilisables », **par conception** (cf. `routes/__init__.py`) :
- **v2** `/api/credentials/named` (GET/POST/DELETE, **admin-gated**) — surface
  historique consommée par `portal.js`.
- **v3** `/api/credential-accounts` (CRUD, **user**) — additive, « pour usage futur ».

Stockage **commun** (`pomeguac_credential_account`). Ce n'est donc pas un bug mais un
**état de transition** à converger. La maquette n'attend **qu'une** notion, forme
`{id, label, login, source}`.
- **Q1a** : on converge le front sur **v3** (et v2 déprécié), ou l'inverse ?
- **Q1b** : ni v2 ni v3 n'expose `source` aujourd'hui (v2 renvoie `name/ad_login`,
  v3 `label/login/type`). La maquette veut `source` → on l'ajoute ?
- **Réponse :**
  putain mais c'est vraiment des questions de merde, je comprends pas c'est quoi la v3 non utilisée ?
  tu m'emmerdes avec ta "source", ça n'apporte rien à la maquette c'est toi qui a dit ça à l'agent design. il n'y a pas besoin de "source". tu me vires ça
  
  

### Q2 — Gouvernance ACL : 3 endpoints, sont-ils bien distincts ? (ex-R2, recadré)
**Je m'étais trompé** en parlant de « triple redondance ». Ce sont **3 besoins distincts** :
- `/api/policy/manifest` + `/proposal` (credentials-api) = **déclaré** : manifeste
  consolidé généré serveur (arch + accessMatrix + chaîne de règles) → écran PolicyEngine.
  => on garde c'est pour l'interface 
- `/api/admin/haproxy-acl` (portal-api) = **observé** : parse **live** de `haproxy.cfg`
  → page Config (matrice ACL réelle).
    => on garde peux servir à construire un manifest
- `/api/authz/*` (portal-api) = **Keycloak** : permissions/resources fine-grained
  (sujet différent de l'ACL HAProxy).
  => on garde mais non implémenté

Donc **pas de doublon** : `authz` = autre sujet ; `policy/manifest` (déclaré) et
`haproxy-acl` (observé) sont **complémentaires**.
- **Q2** : laisse-t-on les deux lectures ACL séparées (déclaré vs observé), ou veut-on
  un jour les **confronter dans un même écran** (drift déclaré↔réel) ?
- **Réponse :** mauvaise question on n'a pas que ça à foutre de confronter on doit voir ce qui est vraiment en place. qui plus est qu'est ce qui garantio que les formats sont identiques ? juste un problème de format si tu m'assure quie les deux font la même chose, élimine /api/admin/haproxy-acl./ D'ailleurs, l'url a une forme bizarre : qui l'utilise ?

### Q3 — Routes connexions « cat A » : confirmées ?
La synthèse design les notait « absentes / question ouverte » ; **elles EXISTENT
désormais** (vérifié, documentées dans l'openapi) :
`GET /api/connections/{id}` (détail, secrets masqués), `POST /api/connections`
(création **admin**, = template), `PUT /api/connections/{id}` (proprio : cosmétique ;
admin : tout sauf secrets).
- **Q3** : on confirme qu'on **garde** ces routes et que le front les utilise (au lieu
  de dériver le détail côté client) ?
- **Réponse :** alors c'est à toi de vérifier siu c'est utilisé mon gars

### Q4 — Logs temps réel : SSE ou métadonnées ?
**Tension** : la maquette (écran LogsViewer) s'appuie sur **`/api/docker/logs/{c}` +
`/api/syslog/hosts/{h}/{c}?follow=1` en SSE** (portal-api les fournit déjà). Or
`API-METHODE.md` (ta consigne) dit **« pas de flux de logs / SSE dans l'API »**
(suivi temps réel = syslog centralisé).
- **Q4** : on **garde le SSE** portal-api (la maquette le suppose), ou on **refond**
  LogsViewer en « métadonnées seulement » (quel log/quel hôte) + suivi via Grafana/syslog ?
- **Réponse :** c'est n'importe quoi les fiuchiers logs de tous les satellites sont centralisés sur le coeuyr avant d'être transmis à grafana. arrête de m'emmmerder avec ce problème. Si il faut suivre des logs en sse tu fait ça hors api. L'api peut dire comment sont configurées les logs, où elles sont.
  Faux problème : les logs temps réel n'ont pas besoin de l'api pour fonctionner : en principe on peut avoir toutes les logs sur mla VM core, sinon : proiblème à corriger

### Q5 — Formes de réponse : on aligne sur la maquette ?
L'openapi décrit les formes **du code** ; la maquette attend d'autres formes (référence).
Écarts principaux à réconcilier (renommages + mapping d'enums) :

| Écran | Forme attendue (maquette) | Forme code actuelle | Écart |
|---|---|---|---|
| Connexions | `{id, name, proto, status(ready/expired), cred, source, meta}` | `{connection_id, connection_name, protocol, login_state, password_state, has_credential, bound_credential, source}` | renommages + `status(ready/expired)` **dérivé** de `bound_credential.is_valid` |
| Scans (transfert) | `{date, user, file, dir(in/out), size, verdict(sain/infected/error), action, threat}` | `{scanned_at, username, file_name, zone(ingress/egress), size_bytes, verdict(CLEAN/INFECTED/ERROR), …}` | renommages + **mapping d'enums** (zone→dir, CLEAN→sain) |
| Identifiants nommés | `{id, label, login, source}` | v3 `{id,label,login,type,…}` / v2 `{id,name,ad_login,…}` | + `source` manquant (cf. Q1) |

- **Q5** : on documente/implémente le **mapping vers les formes maquette** (côté API,
  pour ces écrans), sachant que l'API reste globale (les autres consommateurs gardent
  la forme brute si besoin) ?
- **Réponse :** ben t'as mal bossé c'était à toi de faire en sorte d'aligner maintenant je peux plus faire modifier la maquette donc dsémerde toi , bien joué t'as plus qu'à doublker les apels api pour la maquette

---

## 2. Écarts données maquette ↔ code (à créer — décision + implémentation)
La maquette attend des données que le **code ne fournit pas encore** :

| Donnée maquette | Endpoint attendu | État |
|---|---|---|
| `clamav{version,db,updated,sigs}` (Transfert sécurisé) | `GET /api/admin/filetransfer/engine` | **Absent** — à créer (proxy agent → `clamd VERSION`). Marqué v2 par le design. |
| `sources[{id,label}]` (annuaires) | `GET /api/sources` | **Absent** — à créer. Sémantique non tranchée : bases DB Guacamole **ou** annuaires AD ? |

source = nerreur sémantique. il s'agit du typoe de compte windows kerberos, windows ntlm , windows local, ssh, vnc

> NB : `/api/admin/filetransfer/drives` (listing drives) **existe déjà** (proxy agent),
> alors que le design le classait « v2 ». Seul l'AV-engine manque côté transfert.

A créer la page estrécente et sera refaite avec l'ui inutile de tergiverser => alignement à la maquette

## 3. Endpoints hors-UI — légitimes (API globale), PAS des défauts
*(ex-R3/R4, requalifiés : « sans écran maquette » ≠ problème)*
- `/api/internal/rdp-import` : intégration intranet-proxy (auth **secret partagé**).
  Consommateur non-UI **légitime**. On le garde, on ne le « réduit » pas.
- `/api/rdweb/apps`, `/api/rdweb/cache` : support du flux `rdweb/sync`. Légitimes.

  => non, ces points sont mal plkacés dans le pathprefixer pâr api/rdp
  api/rdp/rdp-import
  api/rdp/rdweb/apps
  api/rdp/rdweb/cache
  api/rdp/rdweb/sync

## 4. Hétérogénéité du format d'erreur (dette, à arbitrer un jour)
Le code n'est pas homogène (le contrat documente l'existant tel quel) :
- Format dominant `{error:<FR>}` + champs contextuels (`requires_clone`, `must_reset`, `min/max`…).
- Codes « machine » : `requires_clone` (409), `credential_expired_hard` (410), `invalid_ttl` (422).
- Réponses « soft » : `200 {has_credentials:false}` / `{has_default:false}` / `{access_denied:true}`
  au lieu d'un 4xx. Non-RESTful — homogénéiser impacterait le front (à arbitrer, pas urgent).

  format à privilégier : code erreur + text
  Attention on parle de code retour =  résultat à la fin de l'exécution
  inutile de mettre autant de libellés ces code ont été cachés par des fallbacks jusque là .je doute de l'utilité de toutes ces informations

## 5. État de livraison (honnêteté)
- Contrat **v4.0.0** fonctionnel (53 opérations, `x-alimentation` + preuves `fichier:ligne`).
  YAML parseable OK (38 chemins). **Validation OpenAPI stricte NON faite** (`openapi-spec-validator`
  non installé) — à exécuter avant release.
- **Tests des appels** : pas encore exécutés (campagne cadrée par toi, exécutée par moi, à faire).
- **Non déployé** : image bakée → servi en prod après **release CI + deploy-core**. La mise en
  ligne actuelle = instance **locale** (`10.0.1.80:5055/api/docs`), zéro impact prod.
- **`policy/manifest` sous-spécifié** : décrit `{type:object}` ; le vrai schéma
  (`arch/objects/policies/accessMatrix`, cf. `design-preparation/6ENDPOINTS…` + `policy-dataset.sample.json`)
  est à **enrichir** dans le contrat.
- **Reste à produire** : OpenAPI **portal-api** (33 endpoints, aucun aujourd'hui — c'est ce qui
  manque au design pour `applications/categories/groups/keycloak-clients/config/user/docker/headscale`) ;
  **API agent** (`/api/agent/*`, nouveaux appels) ; alignement (préfixes réels via HAProxy, lien `$ref` plutôt que copie).

## 6. Recouvrement portal-api ↔ credentials-api (analysé sur le swagger global publié)

Swagger global publié : `http://10.0.1.80:5055/api/docs` — **85 opérations** (38 `/api/credential/*`
+ 29 `/api/portail/*`). Les préfixes suppriment les collisions de chemin ; reste le **recouvrement
fonctionnel** (mêmes données exposées à plusieurs endroits) :

| # | Sujet | Endpoints qui se recouvrent | Nature / à trancher |
|---|---|---|---|
| **O1** | **Liste applications / services** | `/api/portail/applications` (applications.json persisté) · `/api/credential/keycloak/clients` (clients Keycloak `portal.visible`) · `/api/portail/config` (seed env `APPLICATIONS_CONFIG`) · `/api/portail/capabilities` (env `DEPLOY_*`) | **4 sources** de la notion « apps/services ». **Défaut principal** : quelle est la **source de vérité** de la grille d'accueil ? |
| **O2** | **Listes de groupes** | `/api/portail/groups` (extraits d'applications.json + seed) · `accessMatrix` dans `/api/credential/policy/manifest` | 2 origines de la liste des groupes |
| **O3** | **« Qui accède à quoi » (ACL)** | `/api/credential/policy/manifest` (**déclaré**) · `/api/portail/admin/haproxy-acl` (**observé** live) · `/api/portail/authz/*` (**Keycloak**) | complémentaires (déclaré/observé/IdP) — pas des doublons, mais 3 lectures d'accès |
| **O4** | **Keycloak** | `/api/credential/keycloak/clients` · `/api/portail/authz/*` | 2 facettes du même IdP (clients publiables vs permissions fines) |
| **O5** | **/health** | credential + portail | trivial (une sonde par backend) |

**Lecture** : le seul recouvrement à **trancher** est **O1** (source unique des applications).
O2 est lié à O1 (les groupes suivent la source d'apps). O3/O4 sont du **déclaré-vs-observé /
facettes** à assumer, pas à fusionner. O5 trivial.

**Défauts consolidés** (au-delà du recouvrement) : préfixes = cible non câblée (HAProxy) ;
formes API ≠ formes maquette (Q5) ; `policy/manifest` sous-spécifié ; tension SSE (Q4) ;
named credentials v2/v3 (Q1) ; hétérogénéité des erreurs (§4) ; endpoints manquants
`clamav-engine`/`sources` (§2) → relèveront sans doute de `/api/agent/*`.
