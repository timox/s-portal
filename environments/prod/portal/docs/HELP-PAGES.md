# Pages d'aide — contenu éditable du portail

Ce document décrit les pages d'aide du portail : où elles vivent, par quelles routes elles
sont lues et écrites, comment un administrateur les édite et comment le jeu initial peut
être inséré. État du dépôt au 24/09/2026 ; sources en fin de document.

## Vues

Les pages d'aide sont rattachées à une **vue** (`view_id`). La liste des vues valides est
`VALID_VIEWS` dans `credentials-api/routes/content.py:73-80` :

| `view_id` | Libellé dans Configuration → Contenus (`ContentConfig.jsx:59-66`) | Où elle s'affiche |
|---|---|---|
| `applications` | Applications | contenu de la vue Applications |
| `connexions-distantes` | Connexions distantes | vue Connexions distantes |
| `mes-identifiants` | Mes identifiants | vue Mes identifiants |
| `mes-fichiers` | Mes fichiers (drive) | vue Mes fichiers |
| `profil-keycloak` | Profil Keycloak | vue Profil Keycloak |
| `bastion-ephemere` | Navigateur confiné | vue Navigateur confiné |
| `aide` | Aide (Pages globales) | entrée **Aide** du menu Navigation (`HelpPages.jsx`, vue par défaut) |
| `changelog` | Nouveautés (correspondants) | entrée **Nouveautés** du menu Correspondants (`HelpPages.jsx` avec `view: 'changelog'`) |

## Stockage et routes

```
ContentConfig.jsx (administrateur) / HelpPages.jsx (lecture)
    │  /api/applications/portail/content/{view_id}/help-pages[/{slug}]
    ▼
haproxy — route `portail_content` de pomeguac_api_routes → credentials-api
    ▼
credentials-api/routes/content.py (blueprint content_bp)
    ▼
pomeguac-postgres, table pomeguac_settings, clé "content:{view_id}" → {"helpPages": [...]}
```

| Méthode | Route | Qui | Comportement (`content.py`) |
|---|---|---|---|
| GET | `/api/applications/portail/content/{view_id}/help-pages` | tout utilisateur authentifié | Liste `{pages: [{slug, title, order, enabled, groups}]}` triée par `order` puis titre. Non-administrateur : seulement les pages `enabled` sans groupe ou dont un groupe est dans `X-Forwarded-Groups` (l.381-398) |
| GET | `…/help-pages/{slug}` | idem | Page avec `body_html` (Markdown rendu puis nettoyé) ; `body_md` ajouté pour un administrateur ; 404 si absente ou non visible (l.400-420) |
| POST | `…/help-pages` | administrateur (`ADMIN_GROUPS`) | Crée ; `slug` `[a-z0-9-]{1,61}` et `title` obligatoires ; 409 si le slug existe ou si `_MAX_PAGES` est atteint (l.422-443) |
| PUT | `…/help-pages/{slug}` | administrateur | Remplace la page (l.445-471) |
| DELETE | `…/help-pages/{slug}` | administrateur | Supprime (l.473-486) |

Format d'une page tel que normalisé par `_normalize_page` (l.358-372) :

```json
{
  "slug": "premiere-connexion",
  "title": "Première connexion",
  "body_md": "# Markdown\n\nContenu…",
  "groups": [],
  "order": 10,
  "enabled": true
}
```

Le champ du contenu est **`body_md`** (pas `content`). `groups` vide = page visible de tous.

Rendu : `markdown` (extensions `extra`, `sane_lists`, `nl2br`, `tables`) puis `bleach.clean`
avec liste blanche de balises et d'attributs (`content.py:98-110, 151-164`). Aucun script,
aucun attribut d'événement ne passe. Le front affiche `body_html` tel quel ; il n'y a pas de
table des matières générée.

Un administrateur voit dans `HelpPages.jsx` un bouton « Modifier » qui ouvre
Configuration → Contenus sur la vue concernée (`window.__openConfigView`).

## Édition par l'interface

1. Portail → Administration → **Configuration** → onglet **Contenus** (`ContentConfig.jsx`).
2. Choisir la vue (liste ci-dessus), puis l'onglet **Aide**.
3. **Nouvelle page** ou icône crayon sur une page existante : `slug`, `title`, contenu
   Markdown, `order`, `enabled`, `groups`.

La même page de configuration porte aussi les **textes** (`…/content/{view_id}/texts`,
clés déclarées dans `content-keys.js`) et la **présentation** par groupe
(`…/content/{view_id}/presentation`) ; ce sont d'autres objets, hors de ce document.

## Jeu initial (seed)

| Élément | Emplacement |
|---|---|
| Données | `environments/prod/portal/api-preparation/help-pages-seed.json` — un objet `{view_id: [{slug, title, content}]}` pour 7 vues (`applications` … `aide` ; pas de `changelog`) |
| Script Python | `environments/prod/portal/scripts/seed-help-pages.py` — options `--dry-run`, `--view VIEW`, `--api-url URL` (défaut `http://localhost:5000`), `--user USER` (défaut `admin@example.com`) ; envoie `X-Forwarded-User` et `X-Forwarded-Groups: GG-ADMIN-PORTAIL` |
| Enveloppes shell | `scripts/insert-help-pages.sh`, `scripts/seed-help-pages-prod.sh` (mêmes valeurs par défaut) |

Deux réserves, tirées du code et **non corrigées ici** :

- Le script envoie le contenu sous la clé `content` (`seed-help-pages.py:46-53`), alors que
  l'API ne lit que `body_md` (`content.py:369`). Tel quel, le seed crée des pages au corps
  vide.
- `credentials-api` ne publie pas de port sur l'hôte (`credentials-api/docker-compose.yml`,
  pas de bloc `ports:`) : `http://localhost:5000` n'est joignable que depuis le réseau
  Docker `pomeguac-net`, pas depuis un shell sur la VM.

Aucun rôle Ansible n'exécute ce seed. L'exécution réelle sur la plate-forme n'est pas
vérifiable depuis le dépôt ; les pages en service sont celles de la base.

## Sauvegarde

Les pages vivent dans `pomeguac_settings` ; la sauvegarde de la base du portail est posée par
`ansible/roles/pomeguac_backup/tasks/portal_db.yml`. Un export ponctuel par l'API
(`GET …/help-pages/{slug}` par page, en administrateur) renvoie `body_md`.

## Dépannage

| Symptôme | Cause dans le code | Vérification |
|---|---|---|
| « Aucune page d'aide » | Aucune page `enabled` visible pour les groupes de l'utilisateur, ou vue vide | `GET …/help-pages` en administrateur liste tout |
| 400 `Vue inconnue` | `view_id` hors `VALID_VIEWS` | `content.py:73-80` |
| 403 sur POST/PUT/DELETE | `X-Forwarded-Groups` sans groupe de `ADMIN_GROUPS` (`PORTAL_ADMIN_GROUP`) | `auth.py:16`, `content.py:166` |
| 502 `store_unavailable` | base `pomeguac-postgres` injoignable | `content.py:_save` |
| Page seedée vide | clé `content` au lieu de `body_md` | voir ci-dessus |

## Sources

- `environments/prod/credentials-api/routes/content.py`, `auth.py`, `db.py`, `docker-compose.yml`
- `environments/prod/portal/www/HelpPages.jsx`, `ContentConfig.jsx`, `data.js`, `content-keys.js`
- `environments/prod/portal/scripts/seed-help-pages.py`, `insert-help-pages.sh`, `seed-help-pages-prod.sh`
- `environments/prod/portal/api-preparation/help-pages-seed.json`
- `ansible/inventory/group_vars/all/main.yml` (`pomeguac_api_routes`, id `portail_content`)
