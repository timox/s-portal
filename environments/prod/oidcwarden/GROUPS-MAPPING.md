# OIDCWarden — mapping groupes Keycloak → organisations / collections

Comment les **groupes Keycloak (AD)** pilotent l'accès dans le coffre vaultwarden
(org, collections). Réf. amont : [README oidcwarden — Organization mapping](https://github.com/timshel/oidcwarden/blob/main/README.md).

## Ce que fait oidcwarden (et ce qu'il ne fait PAS)

- ✅ Groupe OIDC → **appartenance à une organisation** (par nom d'org ou `ExternalId`).
- ✅ Groupe OIDC → **groupe INTERNE d'organisation** (par `ExternalId`), et ce sont
  ces groupes d'org qu'on **affecte aux collections** dans vaultwarden → **accès fin**.
- ✅ **Révocation** : retiré du groupe Keycloak → appartenance retirée automatiquement.
- ✅ **Rôle** dans l'org (Owner/Admin/User) via `resource_access/<client>/roles`.
- ❌ PAS de mapping direct « groupe = collection » ni de SCIM. L'affectation
  **groupe d'org → collection(s)** se fait **une fois, à la main, dans vaultwarden**.
- ⚠️ L'org (et ses groupes/collections) doit être **créée d'abord** manuellement.

## Le mécanisme de matching (précis)

Le claim `groups` du token (chemin `SSO_ORGANIZATIONS_TOKEN_PATH=/groups`) contient
les noms de groupes. Pour chaque valeur :

| Format de la valeur | Matche |
|---|---|
| simple `example-infra` (notre cas, `full.path: false`) | une **org** par `name`/`ExternalId`, **et** un **groupe d'org** par son **`ExternalId`** |
| chemin `EXAMPLE/infra` (nécessiterait `full.path: true`) | org + groupe d'org **par nom** |

- Matcher un **groupe d'org** rend l'utilisateur **automatiquement membre de l'org parente**
  (pas besoin d'un groupe séparé pour l'org).
- ⚠️ Une valeur simple qui matche **à la fois** un nom d'org ET un ExternalId de groupe =
  ambiguïté → **erreur qui désactive le sync**. D'où l'allowlist.

## Deux modèles

### A. 1 org + toutes les collections (simple, défaut actuel)
`SSO_ORGANIZATIONS_ALL_COLLECTIONS=true` : un membre de l'org voit **toutes** ses
collections. Un seul groupe pivot (nom = nom de l'org) suffit pour faire entrer les gens.

### B. Accès FIN par collection (groupe → collection)
`SSO_ORGANIZATIONS_ALL_COLLECTIONS=false`, puis, **dans vaultwarden** (une fois) :
1. Créer les **collections** (ex. `Serveurs`, `Comptes AD`, `Applications`).
2. Créer les **groupes d'org** et cocher les collections qu'ils voient.
3. Sur chaque groupe d'org, mettre **`ExternalId` = le nom du groupe AD** (ex. `example-infra`).

Résultat : user dans `example-infra` → groupe d'org `infra` (matché par ExternalId) → ses
collections + membre de l'org auto. `example-app` → `metier` → sa collection. Etc.

## Configuration côté déploiement (sportal)

Variables d'inventaire (`group_vars/all/main.yml`) → rendues dans `.env` par
`sportal_config` → consommées par `oidcwarden/docker-compose.yml` :

| Variable inventaire | Env compose | Rôle |
|---|---|---|
| `sportal_oidcwarden_orgs_all_collections` (déf. `true`) | `SSO_ORGANIZATIONS_ALL_COLLECTIONS` | `false` pour le modèle B |
| `sportal_oidcwarden_orgs_groups_enabled` (déf. `true`) | `SSO_ORGANIZATIONS_GROUPS_ENABLED` | sync groupes OIDC → groupes d'org (prereq `ORG_GROUPS_ENABLED=true`) |
| `sportal_oidcwarden_groups_allowlist` (déf. `""`) | `SSO_PROVIDER_GROUPS_ALLOWLIST` | liste des groupes AD dédiés vaultwarden ; **vide = tous les ~300 groupes AD** |
| `sportal_oidcwarden_orgs_revocation` (déf. `true`) | `SSO_ORGANIZATIONS_REVOCATION` | retrait auto quand le groupe disparaît |

Déploiement : `cd /data/sportal/ansible && ansible-playbook deploy-oidcwarden.yml` (le rôle
`sportal_config` re-rend le `.env` avant `sportal_oidcwarden` ; aucun tag `audit` n'existe
dans ce playbook ni dans le rôle).

### L'allowlist — combien de groupes déclarer ?
**Seulement ceux dédiés à vaultwarden**, pas les 300 groupes AD. Sans allowlist, tous
sont considérés (les non-mappés sont ignorés au mapping) MAIS la **révocation** pourrait
toucher des appartenances gérées à la main. Avec allowlist, oidcwarden ne considère et
ne révoque **que** les groupes listés. Ex :
```
sportal_oidcwarden_groups_allowlist: "example-infra,example-app,example-service-a"
```

## État vérifié (2026-07-24)

- Le client Keycloak `vaultwarden` a bien le scope `groups` (mapper
  `oidc-group-membership-mapper`, `claim.name: groups`, `full.path: false`) → **Keycloak
  envoie déjà les groupes**. Chaîne technique complète.
- Realm fédéré AD : ~300 groupes. **Aucun nommé `EXAMPLE`** (le nom de l'org) et aucun
  `ExternalId` posé → rien ne matche → adhésion auto inexistante (1 user / 1 org à la main).
- **Reste une décision métier** : choisir le modèle (A ou B), nommer le(s) groupe(s)
  pivot / poser les `ExternalId`, remplir l'allowlist. Non tranché ici (implique la
  nomenclature AD, externe).
