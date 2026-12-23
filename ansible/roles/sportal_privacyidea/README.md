# sportal_privacyidea

Déploie **privacyIDEA**, le serveur de seconds facteurs, sur `10.0.1.84`
(co-localisé avec OpenBao). **Il porte tous les seconds facteurs du portail**
(décisions de septembre 2026) : TOTP, push, WebAuthn/FIDO2, passkeys.

| Canal | Intégration | État |
|---|---|---|
| Navigateur (portail, applications OIDC, reset de mot de passe) | `privacyidea/keycloak-provider`, SPI installée sur le serveur Keycloak (hors de ce dépôt) | Installé ; jetons TOTP déjà obtenables via Keycloak |
| Hors web (passerelle RDS via NPS, VPN, Kemp ESP) | FreeRADIUS + module privacyIDEA (rôle `sportal_freeradius`) | En production |
| Ouverture de session Windows | Credential Provider privacyIDEA | À déployer |

**Keycloak reste l'IdP.** privacyIDEA ne dit jamais qui vous êtes — il dit qu'un
identifiant a présenté un facteur valide. **Un seul magasin de facteurs** : le
WebAuthn natif de Keycloak n'est pas utilisé. Conception RADIUS :
[`docs/05-securite/MFA-RADIUS-NPS-CONCEPTION.md`](../../../environments/prod/docs/05-securite/MFA-RADIUS-NPS-CONCEPTION.md).
Décision : `docs/03-architecture/ARCHITECTURE-DECISIONS.md`, décision 3.

## Le provider Keycloak : direction rétablie

```
Keycloak ──(plugin SPI, HTTPS)──▶ privacyIDEA ──▶ MariaDB
 (identité / SSO)                  (2e facteur)     (tokens chiffrés via enckey)
```

`privacyidea/keycloak-provider` (`.jar` dans `providers/` + `kc.sh build`)
s'insère comme étape du Browser Flow. Cette direction avait été **abandonnée**
(cf. `SPORTAL_TIMELINE.md`, § *Le RDS*) au motif qu'elle créait deux magasins de
facteurs à côté du WebAuthn natif de Keycloak. Le problème est résolu en sens
inverse : c'est le WebAuthn natif qui est écarté, privacyIDEA restant l'unique
magasin. Source : [github.com/privacyidea/keycloak-provider](https://github.com/privacyidea/keycloak-provider).

## L'amont est épinglé sur une préversion

| | |
|---|---|
| Dépôt | `privacyidea/privacyidea` |
| Tag | `v3.14dev4` (préversion, 22/09/2026, commit `3e75067e`) |

Le déploiement Docker de privacyIDEA **n'est dans aucune version stable**. Les
v3.13.x ne portent qu'un squelette de cinq fichiers, dont l'entrypoint se résume
à lancer gunicorn — avec un `TODO` dedans. Ni création de tables, ni migrations,
ni amorçage de l'administrateur.

La pile complète — `pi-init`, `pi-cron`, huit secrets, canari d'`enckey` — vit
sur `master` et dans la préversion `v3.14dev4`, qu'on épingle : un tag, pas
`master` (une branche est une cible mouvante). Le répertoire `deploy/docker`
diffère du commit `43f405f3` (14/08/2026, épinglage précédent) par le seul
renommage `static_new` → `static` du Dockerfile et un test de fumée de la WebUI.

**Le jour où une version publiée porte cette pile**, épingler le tag et retirer
cet avertissement.

## Pourquoi on construit l'image

privacyIDEA ne publie aucune image utilisable :

| Image | État |
|---|---|
| `privacyidea/otpserver` — l'officielle | dernier envoi le **11/10/2015** |
| `gpappsoft/privacyidea-docker` | vivante, signée, mais **projet personnel**, hors NetKnights |

Elle est donc construite depuis la source par la CI, avec le Dockerfile de
l'éditeur, comme les autres images du projet.

## Trois rôles, une seule image

Le rôle est choisi à l'exécution par l'entrypoint :

| Service | Sélecteur | Ce qu'il fait |
|---|---|---|
| `pi-init` | `PI_INIT_ONLY=true` | tables, migrations, amorçage de l'admin, **puis sort** |
| `pi` | *(défaut)* | les processus web gunicorn sur 8080 |
| `pi-cron` | `PI_CRON_MODE=true` | rotation de l'audit, purge des défis |

`pi` et `pi-cron` attendent que `pi-init` soit **sorti en succès** : les
migrations ne courent jamais contre des processus déjà en service.

## Les secrets vivent dans OpenBao

Huit secrets, engendrés **une fois** dans le coffre (`secret/data/apps/privacyidea`)
puis matérialisés en fichiers sur la cible — les secrets Docker *sont* des
fichiers. Rien dans `secrets.yml`, rien dans `.generated_secrets`.

Recette reprise telle quelle de l'amont (`scripts/init-secrets.sh`) :

| Secret | Génération |
|---|---|
| `enckey` | **96 octets binaires bruts** |
| `pi_pepper` | `token_urlsafe()` |
| `secret_key` | `token_hex()` |
| `mariadb_password`, `mariadb_root_password` | `token_urlsafe(32)` |
| `audit_key_private` / `_public` | `openssl genrsa 2048` + `pubout` |
| `bootstrap_admin_password` | `token_urlsafe(18)` |

**Deux pièges, et ils ne pardonnent pas.**

L'`enckey` est **binaire**. Elle transite en base64 dans le coffre et se décode
sur place, en lisant un fichier — jamais en argument de commande, qui
l'exposerait dans la liste des processus. Sa taille est vérifiée à 96 octets
avant remplacement : une `enckey` tronquée rend tous les jetons indéchiffrables,
et l'erreur ne se voit qu'à l'usage.

**Rien n'est jamais régénéré.** Regénérer l'`enckey` perd les jetons ; regénérer
le `pepper` invalide les hachages.

**Droits** : dossier `0700` root, fichiers `0644`. C'est le choix de l'amont et
il ne se durcit pas : le conteneur tourne en utilisateur `nonroot` et lit les
fichiers à travers le montage. En `0400` root, privacyIDEA démarrerait en erreur
sans dire pourquoi. Ce qui protège ici, c'est le dossier.

## Intégration au portail

| Exigence | Comment |
|---|---|
| Montages | `/data/privacyidea/mariadb`, `/data/privacyidea/privacyidea` — convention `/data/<appli>/<image>` |
| Déclarée dans l'API | route `/api/applications/privacyidea/api/` vers `api-v2` |
| Transmise par l'agent | `APP_PROXY` sur `.84` — **première utilisation** de ce mécanisme, écrit dans `agent.py` mais jusqu'ici inemployé |
| Accès | `sportal_access_matrix`, `admin_groups: [example-admin-portail]` |

### L'interface n'est pas servie par le portail — et pourquoi

privacyIDEA **ne peut pas être servie sous un sous-chemin** : son index Angular
porte `<base href="/">` en dur. Sous `portail.example.com/pi/`, le navigateur
demanderait ses assets à la racine du portail. C'est le même empêchement
qu'Oxidized, qui a dû prendre un nom d'hôte dédié.

`PRIVACYIDEA_PI_BASE_URL` ne résout pas cela : il sert à fabriquer des liens
(réinitialisation de mot de passe), pas à servir sous un préfixe.

**DNS `pi.example.com` ajouté le 16/09/2026.** L'entrée `haproxy_extra_backends`
(hostname dédié, `groups_authorized: [example-admin-portail]`, pas d'`oidc_native`
puisque son UI ne parle pas OIDC) et la tuile de catalogue sont posées dans
`group_vars/all/main.yml`. La tuile était masquée tant que
`sportal_deploy_privacyidea` valait `false` (catalogue = miroir de l'état
réel, pas une promesse) ; il est à `true` depuis le 19/09/2026. **Reste côté Kemp** : déclarer `pi.example.com`
comme URL autorisée, sans quoi la requête n'atteint jamais HAProxy.

L'API continue de passer par l'agent — ce sont des appels JSON, aucun asset,
aucune difficulté, indépendant de ce hostname.

### Son UI ne parle pas OIDC

privacyIDEA authentifie ses administrateurs contre sa propre base ou un realm
LDAP. La politique `LOGINMODE` ne propose que « contre privacyIDEA » ou
« désactivé » — aucune délégation à un fournisseur OIDC. Le plugin « Keycloak »
de sa documentation est l'inverse : privacyIDEA fournissant un facteur *dans*
Keycloak, la direction abandonnée.

D'où le motif OpenBao : le gate est en amont, même si l'application ne parle pas
OIDC.

## Déploiement

```bash
ansible-playbook ansible/deploy-privacyidea.yml
```

Le compose est **rendu par ce rôle**, il n'existe pas dans le dépôt — leçon du
défaut 16 : un compose à la fois versionné et rendu est écrasé par le rsync,
re-rendu, et le conteneur recréé à chaque déploiement.

## Résolution des utilisateurs — via Keycloak, pas un annuaire séparé

privacyIDEA résout ses utilisateurs (pour l'assignation de jetons) via un
résolveur natif `keycloakresolver` (`KCResolv`, realm `portal`) qui interroge
l'API admin de Keycloak — mêmes utilisateurs, mêmes groupes que Keycloak, donc
que l'AD. Compte de service `svc-privacyidea-resolver` (rôles
`realm-management` → `view-users`/`query-users` uniquement), géré par
`sportal_keycloak/tasks/service_accounts.yml` — voir ce rôle, pas celui-ci,
pour le déploiement du compte.

**Ça ne remplace pas la vérification TOTP.** Le résolveur répond à « qui est
cet utilisateur ? », jamais à « ce code est-il le bon ? » — le jeton et sa
vérification restent entièrement dans privacyIDEA, y compris pour un
utilisateur résolu depuis Keycloak. Détail complet dans
`MFA-RADIUS-NPS-CONCEPTION.md`.

## Ce qui reste

- **FreeRADIUS** (`sportal_freeradius`) : construit, déployé, `radtest` en
  `Access-Accept` vérifié — voir ce rôle pour l'état du point RADIUS.
- **NPS en relais RADIUS** : client déclaré côté FreeRADIUS
  (`sportal_freeradius_clients`), procédure de configuration Windows
  documentée dans `MFA-RADIUS-NPS-CONCEPTION.md`. **Mis à jour le 24/09/2026** :
  NPS est déployé et actif (flux 71 de `MATRICE-FLUX.md`, confirmé le
  20/09/2026) ; le PoC Kemp ESP + RADIUS + privacyIDEA est validé bout en bout
  (commit `f773e95b`).
