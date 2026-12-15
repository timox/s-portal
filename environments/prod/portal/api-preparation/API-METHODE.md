> **Document de conception daté — méthode de juin 2026 pour construire `openapi-global.yaml` depuis la maquette.** Implémentation réelle au 24/09/2026 : `api-v2` expose `/api/vms`, `/api/vms/{host}/agent`, `/api/vms/fleet/*`, `/api/logs` et le proxy `/api/applications/{id}/api/*` (pas `/api/agent/*`, `api-v2/api_v2.py:10-19`) ; `portal-api` a été absorbé par `credentials-api` (`routes/portal_apps.py`, `routes/__init__.py`). Ne pas lire comme l'état courant.

# Méthode de spécification des API (à valider AVANT production des swaggers)

Ce document fixe la **méthode** de construction des contrats OpenAPI du portail.
Il est la règle ; tout swagger produit doit s'y conformer. Aucune règle ici n'est
de mon initiative : chaque point reprend une consigne donnée.

## 1. Référence (d'où vient la vérité)

- **La référence = les données et leur structuration définies par la maquette**
  (ce que chaque écran consomme) + une **justification fonctionnelle** par endpoint.
- **Le code n'est PAS la référence.** C'est l'implémentation actuelle, possiblement
  divergente/incomplète/fausse, à **réconcilier** avec le contrat. Les inventaires de
  routes tirés du code sont de la **matière à confronter**, pas le contrat.
- Conséquence : on **adapte le code/l'API à la maquette**, jamais l'inverse.

## 2. Ce que chaque endpoint DOIT documenter

| Champ | Contenu | Encodage OpenAPI |
|---|---|---|
| **Raison d'être fonctionnelle** | à quoi sert l'endpoint, fonctionnellement | `summary` (court) + `description` |
| **Méthode d'alimentation** | **source** de la donnée + **mécanisme** d'obtention (ex : SQL `guacamole_connection`, lecture `/data/applications.json`, `docker inspect`, proxy Keycloak Admin API, `df`, `clamd VERSION`…) | bloc `x-alimentation: { source, mecanisme }` par opération |
| **Nature** | `GET` = rend compte d'un état ; `POST/PUT/DELETE` = modifie un état | `method` |
| **Codes retour** | **chaque** code a un sens défini (voir §3) | `responses` (chaque code documenté) |
| **Obsolescence** | si obsolète : marqué et **inhibé** (voir §4) | `deprecated: true` + §4 |

## 3. Codes retour (chacun a un sens, pas de remédiation)

- Un endpoint **réussit ou échoue** ; chaque code porte un sens explicite.
- **Dépendance externe injoignable** (Keycloak, Headscale, DB, clamd, agent…) →
  **code d'erreur explicite** signifiant l'impossibilité de communiquer
  (ex. `502`/`503` `{error, code:"upstream_unreachable"}`). C'est **normal** et **attendu**.
- **Aucun fallback, aucune remédiation, aucune tentative de réparation** côté API.
- **Aucune remédiation/contournement silencieux pour éviter un risque** : un risque
  perçu est **signalé** au décideur, qui tranche. L'API n'évalue pas le risque.

## 4. Code mort / obsolète

- Le code obsolète **figure dans le swagger** (pour qu'on ne le recrée pas par mégarde —
  déjà arrivé).
- Il est **marqué `deprecated: true`** ET **inhibé** (réponse fixe `410 Gone` /
  `{error, code:"obsolete"}`, ou retiré du routage), avec mention de ce qui le remplace.
- **L'inhibition n'est autorisée QUE pour l'obsolescence** (raison fonctionnelle),
  jamais au titre d'un risque.

## 5. Périmètre — ce qui n'est PAS du ressort de l'API

- **Pas de gestion de flux de logs / SSE.** Le suivi temps réel des logs = **syslog
  centralisé** (hors API). L'API fournit seulement les **métadonnées** : quels logs
  existent, quel satellite, quel conteneur. Les endpoints de streaming SSE sont retirés.
- **Environnement hôte** : `docker inspect` / commandes hôte, directement (légitime).

## 6. Livrables et ordre

1. **Swagger `credentials-api`** (existe déjà, 69 Ko, servi sur `/api/docs`) → mis au
   standard de cette méthode (justif fonctionnelle, alimentation, obsolètes, codes retour ;
   + 6 routes du code absentes du yaml).
2. **Swagger `portal-api`** (aucun aujourd'hui) → créé selon cette méthode, **servi** sur URL.
3. **Évaluation du recouvrement** entre les deux API.
4. **API `agent`** = **relais traçable** (chemins préfixés `/relay/portal/...`,
   `/relay/cred/...`) **recouvrant** : routes portal-api, routes credentials-api,
   endpoints attendus par l'interface, et fonctions propres de l'agent (propriétés VM,
   checks). **On ne force pas** le passage par l'agent : les 2 API gardent leur accès direct.

## 7. Forme et mise à disposition

- **Norme = OpenAPI 3.x.** « Swagger » = l'UI servie au-dessus.
- **Livrable = swagger testable servi sur une URL** ; l'API mise à disposition est
  **opérationnelle**.
- **Les tests sont cadrés par tes directives (tu décides quoi/comment tester) et
  exécutés par MOI** — pas par toi. Je te rapporte les résultats fidèlement (succès,
  échecs, sens de chaque code retour), sans biaiser ni gater au titre d'un risque.
- **Itération** : les images sont **bakées** (`credentials-api`, `portal-api`), mais on
  **n'attend PAS la CI à chaque correction**. Pendant le développement et les tests →
  **build Docker LOCAL temporaire** (le compose a déjà `build: .` en fallback). Une fois
  **les tests terminés** → **release CI officielle + `deploy-core.yml`** pour figer
  l'image bakée durable. Le build local ne dispense pas de la release finale.

## 8. Méthode de travail (alimentation des endpoints — traçabilité)

Pour chaque endpoint, le contenu des champs §2 est établi ainsi :
1. **Besoin fonctionnel** lu dans la **maquette** (écran consommateur + structure de donnée
   attendue : `PORTAL-DATA-PLAN.md` §1, contrat maquette `front/.../openapi.yaml`).
2. **Mécanisme/source** d'alimentation déterminé et **vérifié** (preuve `fichier:ligne`
   côté implémentation existante quand elle existe ; sinon marqué « à implémenter »).
3. **Confrontation au code** : route existante = réconciliée ; route absente = à créer ;
   route de code sans justification fonctionnelle = candidate à l'obsolescence (§4).
4. **Endpoint de premier niveau (accessible directement) sans définition fonctionnelle**
   → c'est **très probablement un problème de structuration** de l'API : il est **relevé
   et signalé explicitement** (pas masqué, pas tranché en douce). À distinguer du simple
   obsolète (§4) : ici on remonte un défaut de conception à arbitrer.
5. Chaque assertion non vérifiée est **marquée comme telle**, jamais présentée comme acquise.
