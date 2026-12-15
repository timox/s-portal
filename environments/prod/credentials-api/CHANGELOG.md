# Changelog — credentials-api

Toutes les modifications notables de ce service. Format inspiré de
[Keep a Changelog](https://keepachangelog.com/), versionnage [SemVer](https://semver.org/).

## [3.5.0] — 2026-08-19

### Changé — Le TTL d'un credential est une durée de RÉTENTION
Le TTL décrivait un état que rien n'appliquait : le badge affichait « Expiré »,
l'aide promettait que « le secret expire et est purgé », et aucune purge
n'existait — le mot de passe restait indéfiniment. En parallèle, `launch.py`
refusait un lancement au-delà d'un seuil (TTL stratifié), c'est-à-dire qu'il
prétendait juger la validité AD du mot de passe, ce que le portail ne peut pas
savoir. Le TTL borne désormais la seule chose que le portail maîtrise : **combien
de temps il détient le secret**.

- **Rétention posée dans le coffre** — `openbao_store.set_retention()` écrit
  `delete_version_after` = TTL sur la métadonnée KV v2, **avant** chaque écriture
  du secret (`credential_store._store_secret`, point de passage unique). L'ordre
  n'est pas cosmétique : la règle ne s'applique qu'aux versions écrites ensuite,
  donc posée après, la version fraîchement écrite ressort sans `deletion_time`
  (constaté sur le coffre de production). À l'échéance
  OpenBao périme la version : `get_cred()` renvoie None, le portail ne peut plus
  rejouer le mot de passe, **même si aucun job du portail ne tourne**.
- **`POST /api/admin/credentials/purge-expired`** (admin, `?apply=true`) —
  destruction définitive de toutes les versions des comptes échus
  (`DELETE metadata`), car `delete_version_after` n'est qu'un *soft delete* côté
  KV v2. Le compte survit (label, login, tags, liaisons) : seul le secret part.
  Cron quotidien posé par le rôle `pomeguac_credentials_api`.
- **Policy OpenBao** — `users-rw.hcl` : ajout de `create`/`update` sur
  `secret/metadata/users/*` (nécessaire pour écrire `delete_version_after`).

### Retiré — code mort
- TTL stratifié : `TTL_STRICT_THRESHOLD_HOURS`, réponse `410
  credential_expired_hard`, champ `strict_threshold_hours` (4 occurrences dans
  l'OpenAPI). Passé l'échéance il n'y a plus de secret à injecter : le `409
  credential_no_password` existant est le seul chemin, et il est désormais
  documenté.
- Branche `InvalidTag` / `credential_undecryptable` de `launch.py` :
  inatteignable depuis le retrait du chiffrement applicatif (OpenBao est le
  coffre).

### Front (volume)
- Badge « Expiré » → « Secret purgé » ; libellé « Durée de validité » → « Durée
  de conservation », avec ce que le TTL fait réellement.
- Le coffre est nommé : mention **OpenBao** (openbao.org) en haut à droite de la
  vue et dans l'aide, qui explique aussi ce que la rétention borne (une session
  portail détournée rejoue le mot de passe sans le connaître).

## [3.4.4] — 2026-06-16

### Ajouté — Enregistrement de session pilotable
- **`POST /api/admin/connections/<id>/recording`** étendu (corps JSON) :
  - `enabled:false` → **désactivation** (retire tous les params recording/typescript) ;
  - `mode` : `graphical` (RDP/VNC) ou `typescript` (SSH) ;
  - `include_keys` : **toggle keylogging** (graphique, défaut false / RGPD).
- Mode graphique : `recording-path=${HISTORY_PATH}/${HISTORY_UUID}` (dossier nommé
  par l'UUID directement sous le search-path → **relecture par l'extension**
  `history-recording-storage`) **+** `recording-name=${GUAC_USERNAME}` (le fichier
  porte l'**identité de session**). On a les deux (relecture ET nom utilisateur).
- Mode typescript : `typescript-path=/record/${GUAC_USERNAME}` +
  `typescript-name=${HISTORY_UUID}.typescript`.
- **`GET /api/admin/connections/<id>/recording`** : état `{enabled, mode, include_keys}`.
- Helper `delete_connection_params` (guacamole.py).
- Front admin (volume) : section « Enregistrement » = sélecteur mode +
  case keylogging + boutons Activer/Désactiver + affichage de l'état courant.
- Tests : +7 (`TestRecording`) → 47 au total.

> Purge des enregistrements (rétention 10 j) gérée côté Ansible
> (`pomeguac_guacamole` : cron + `purge-recordings.sh`), pas dans ce service.

## [3.4.3] — 2026-06-15

### Sécurité / Corrigé
- **Plus de mot de passe en clair baké dans les connexions** (RDWeb/RDS). La sync
  RDWeb bakait `password` ET `gateway-password` en clair dans
  `guacamole_connection_parameter` — jamais nettoyés. Or le lancement injecte déjà
  ces secrets à la volée via le token JSON Auth. Désormais :
  - `map_rdp_to_guac_params` ne pose plus `password`/`gateway-password` (login et
    gateway-username, non secrets, conservés) ;
  - `_update_connection_params` **purge** `password`/`gateway-password` à chaque
    sync → nettoie aussi les connexions déjà synchronisées (re-sync = nettoyage) ;
  - `delete_static_password` (action admin « Supprimer le mot de passe en dur »)
    retire désormais **aussi `gateway-password`** (avant : seul `password`).

## [3.4.1] — 2026-06-15

### Changé
- **Identité de session Guacamole = identité du credential choisi** (transfert
  sécurisé / cohérence du partage). Le token JSON Auth porte désormais
  `${GUAC_USERNAME}` = nom d'utilisateur **nu** du credential utilisé (binding ou
  défaut), au lieu du compte portail. Conséquence : le dossier drive
  (`/drive/<user>`) et l'extension de transfert sont clés sur l'**identité AD
  réellement utilisée dans la session** (Règle : le partage suit l'identité de la
  session), pas sur le compte portail. `session_identity()` :
  `DOMAINE\user` / `.\user` / `user@realm` → `user`. Audit : le log de lancement
  trace `portail=<qui a lancé>` + `session_guac=<identité de session>`.

> v3.4.0 = guacd FreeRDP Kerberos (Protected Users) — voir le commit dédié.

## [3.3.10] — 2026-06-13

### Ajouté / Corrigé
- **Comptes locaux `.\utilisateur`** : le `.` désigne la machine cible (compte
  local, pas un domaine AD). `build_launch_payload` résout `.` vers le NetBIOS
  de la machine (1er label du `hostname`, ex. `wp-adm-dsi.example.lan` →
  `wp-adm-dsi`) — comme mstsc remplace `.` par le nom de la machine. Hostname IP
  → garde `.`.
- **Logins UPN `user@domaine`** : le paramètre `domain` est vidé (le domaine est
  porté par le username) pour éviter un conflit avec un `domain` hérité.

### Front (servi en volume)
- Vue user : suppression des badges « mot de passe en dur / login variable »
  (sans effet sur le lancement dans le modèle v3 — le compte choisi est injecté).
  Conservés côté admin (information sécurité + action de nettoyage).
- **Credential expiré signalé en ROUGE** (puce + pastille de statut), vues user,
  admin et « Mes identifiants ».

## [3.3.9] — 2026-06-12

### Corrigé
- **Double domaine RDP** : un credential dont le login est `DOMAINE\utilisateur`
  injecté sur une connexion ayant déjà un paramètre `domain` produisait
  `username=DOMAINE\utilisateur` + `domain=DOMAINE` → côté RDP `DOMAINE\DOMAINE\user`
  → **authentification refusée** (alors que mstsc fonctionne). `build_launch_payload`
  normalise désormais `DOMAINE\user` : domaine → paramètre `domain`, utilisateur
  seul → `username` (idem RD Gateway). Les logins UPN (`user@domaine`) sont laissés
  tels quels. (Le lecteur monté sur `${GUAC_USERNAME}` = identité **portail** est
  normal, sans rapport avec l'identifiant RDP.)

## [3.3.8] — 2026-06-12

Corrections sur l'UX comptes credential (retours utilisateur).

### Corrigé
- **HAProxy** : `/api/credential-accounts` n'était routé vers aucun backend
  credentials-api (le tiret casse le préfixe `path_beg /api/credentials`) →
  tombait sur le portail statique → **POST 405** + liste de comptes vide (le
  sélecteur n'affichait que « défaut »). ACL dédiée `is_api_cred_accounts`.
- **Front** : vue « Mes identifiants » réalignée sur l'en-tête standard
  (`content-header`) — le bandeau de titre manquait.
- `bound_credential` inclut désormais le `login` ; un compte lié hérité de la
  migration v2 (libellé technique `connection-<id>`) s'affiche par son **login**
  suivi de « (hérité) » au lieu de l'identifiant opaque. Choisir un autre compte
  le remplace.

## [3.3.7] — 2026-06-12

UX « comptes credential » v3 exposée dans le portail : plusieurs identifiants
par utilisateur, TTL propre par compte, association compte↔connexion.

### Ajouté
- **API « Mes identifiants »** (`/api/credential-accounts` GET/POST/PUT/DELETE) :
  CRUD de N comptes (libellé + login + mdp + TTL). TTL **0 = jamais** (compte de
  service longue durée, jamais bloqué au lancement) ; sinon borné [min, max].
- **API binding** (`/api/connections/<source>/<id>/credential-binding`
  GET/PUT/DELETE) : associe un compte à une connexion (préférence, sans écriture
  Guacamole). Le launch résout binding → compte, sinon défaut.
- `/api/connections` et `/api/admin/connections` renvoient `bound_credential`
  (compte lié de l'appelant : `{id,label,is_valid}`) par connexion → pilote le
  sélecteur + le bouton « Lancer ». L'admin teste avec **son** compte (résolution
  serveur par identité de l'appelant : jamais celui d'un autre).

### Corrigé
- `delete_connection` : `LEFT JOIN` sur le groupe parent → une connexion **sans
  dossier** (parent NULL) est de nouveau supprimable (par un admin).

### Front (servi en volume)
- Vue **« Mes identifiants »** (liste + modale add/edit avec TTL/jamais).
- Sélecteur **« Compte utilisé »** par connexion (vue user ET admin) → binding.
- « Lancer » visible dès qu'un compte est lié ; badge admin « Credential » corrigé
  (ne montre plus `[object Object]`).

## [3.3.6] — 2026-06-12

Bascule du STOCKAGE credential sur le modèle v3 (3 tables) **sans changer le
contrat front** ni revenir en arrière. Corrige le portail cassé par une
migration v3 antérieure qui exposait des routes incompatibles avec `portal.js`
(connexions non listées, bouton Lancer disparu, « ad_login and password
required », association credential impossible).

### Ajouté
- **`credential_store.py`** : couche de stockage unique sur `pomeguac_credential_account`
  + `pomeguac_credential_binding` + `pomeguac_connection_ownership`. Sert le défaut,
  le par-connexion, les nommés et la résolution au lancement (binding explicite →
  compte, sinon credential par défaut).
- `ensure_schema()` crée les 3 tables v3 au boot (idempotent) pour les déploiements neufs.

### Changé
- `routes/credentials.py`, `routes/launch.py`, `routes/connections.py` (clone),
  `routes/admin.py`, `rdweb.py` : lisent/écrivent désormais le modèle v3 au lieu de
  `user_connection_credentials`. Conservé : contrôle anti-IDOR (`user_can_read_connection`),
  `requires_clone`, états UI (`login_state`/`password_state` lus de Guacamole),
  lancement par JSON Auth token.
- **Plus d'écriture du mot de passe dans une connexion partagée** : le credential est
  injecté à la volée au lancement (conforme README/MIGRATION-V3). Les clones personnels
  enregistrent une `ownership` + un binding.
- `register_all` : surface front (routes v2) + API v3 additive (`/api/credential-accounts`,
  bindings) ; routes v3 incompatibles (`connections_v3`/`launch_v3`/`legacy_v3`) retirées.

### Tests
- `test_routes.py` (35 cas) : helpers store, routes credentials (défaut/nommés/par-connexion,
  requires_clone, IDOR), auth, launch ; remplace les tests des routes v3 supprimées.

## [3.3.2] — 2026-06-10

Alignement de version et hygiène (suite de la consolidation publiée en v3.3.1).

- **Versionnage** : `VERSION` (config + `/health` + `openapi.yaml`) aligné sur le
  schéma repo-wide (monorepo, tags `vX.Y.Z`) — le service ne porte plus de numéro
  indépendant. Corrige la divergence « 2.0.0 » publiée par erreur en v3.3.1.
- **Dépendances** : retrait de `flask-limiter` et `marshmallow` (ré-ajoutées par
  Dependabot mais plus importées depuis le découpage en modules).

## [3.3.1] — 2026-06-09

Consolidation majeure du service (décision : abandon de la réécriture Node,
le Python reste la version de référence). Aucune route ni contrat front cassé.
(Publiée initialement en signalant `version: 2.0.0` — corrigé en 3.3.2.)

### Sécurité
- **IDOR corrigé** : ajout d'un contrôle de permission READ Guacamole
  (`user_can_read_connection`, directe ∪ via groupe) sur `save_credential`,
  `delete_credential`, `launch_connection` → `403` si l'utilisateur n'a pas accès
  à la connexion. `clone_template` restreint aux vraies connexions-templates.
- **Chiffrement** : retrait du fallback AES-CBC non authentifié de
  `decrypt_password` (chemin de padding-oracle potentiel) — 100 % des données
  live sont en AES-256-GCM.
- **Rate-limit** (HAProxy) étendu à `/api/launch` et `/api/rdweb`.
- **Logs** : scrubber de secrets réécrit en `logging.Filter` réellement appliqué.

### Robustesse
- `connect_timeout` + `statement_timeout` sur les connexions PostgreSQL
  (évite le gel des workers sur une base satellite injoignable).
- Transactions atomiques (`save_credential`, `delete_credential`, application du
  credential par défaut via SAVEPOINT) — fin des états partiels.
- Schéma DB centralisé et appliqué au démarrage (`ensure_schema` /
  `bootstrap_schema`) — fin du DDL par-requête divergent.

### API & documentation
- Spécification **OpenAPI 3.1** (`openapi.yaml`, 26 routes).
- **Swagger UI** servie sur `/api/docs`, spec sur `/api/openapi.yaml`.
- Helper de **modèle d'erreur unifié** (`error_response`).
- `/health` expose désormais la version (`{"status":"ok","version":"3.3.0"}`).

### Refactor (sans changement de comportement)
- Découpage du monolithe `app.py` (~3143 lignes) en modules : `config`,
  `log_filter`, `crypto`, `db`, `guacamole`, `auth`, `responses` + package
  `routes/` (blueprints : system, keycloak, credentials, connections, admin,
  launch, internal). `app.py` reste l'entrypoint gunicorn (`app:app`).
- Suppression des dépendances mortes (`flask-limiter`, `marshmallow`).

### Tests
- Suite `test_credentials_api.py` (13 tests : chiffrement, scrubber, modèle
  d'erreur, parsing `.rdp`) + `requirements-dev.txt`.

### Hors périmètre (reporté)
- Dette crypto KDF (sha256 → PBKDF2/scrypt) : nécessite un re-chiffrement des
  credentials existants, planifié séparément.
