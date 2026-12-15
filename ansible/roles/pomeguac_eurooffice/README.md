# pomeguac_eurooffice

Euro-Office Document Server (fork européen d'ONLYOFFICE Docs, AGPL-3.0), édition bureautique en
ligne ouverte par Filestash en WOPI. Image amont autonome `ghcr.io/euro-office/documentserver`
(nginx, PostgreSQL, RabbitMQ et Redis dans le conteneur).

## Flux

| Qui | Vers | Pour | MATRICE-FLUX |
|---|---|---|---|
| Navigateur, par HAProxy | `eof.<domaine>` → `.91:8086` | éditeur chargé dans l'iframe de Filestash | 99 |
| Filestash `.89` | `.91:8086/hosting/discovery` | adresse de l'éditeur par type de fichier | 100 |
| Euro-Office `.91` | `.89:8334/filestash/api/wopi/files/...` | lecture et enregistrement du document | 101 |

## Variables (inventaire, `group_vars/all/main.yml`)

| Variable | Rôle |
|---|---|
| `pomeguac_deploy_eurooffice` | conteneur, route HAProxy et `features.office` de Filestash |
| `pomeguac_eurooffice_image` | image épinglée par tag de release |
| `pomeguac_eurooffice_hostname`, `_port`, `_backend_host`, `_data_dir` | nom public, port publié, hôte (groupe `pomeguac_eurooffice`), données |
| `pomeguac_eurooffice_wopi_hosts` | seuls hôtes WOPI joignables par l'éditeur (Filestash), tout le reste refusé |
| `pomeguac_eurooffice_jwt_secret` | lu dans OpenBao, `secret/apps/eurooffice`, champ `jwt_secret` (32 caractères au moins) |
| `pomeguac_filestash_office_*` | les trois adresses de `features.office` côté Filestash |

## Pièges

- **Liste blanche WOPI obligatoire** (`pomeguac_eurooffice_wopi_hosts`, rendue en `ipfilter.rules` dans
  `local-production-linux.json`). `POST /hosting/wopi/<type>/<mode>` prend `wopisrc` dans la requête du
  navigateur, sans JWT (`server.js:323`), et `checkFileInfo` (`wopiClient.js:1020`) ne la filtre que par
  ces règles, ouvertes à `*` par défaut ; la requête part en direct, hors du filtre d'adresses privées
  (`utils.js:258`, `isInJwtToken=true`). Sans liste blanche, tout utilisateur de `eof.<domaine>` fait
  émettre par `.91` un GET, avec son `access_token`, vers n'importe quelle adresse interne — machines du
  portail comprises, que le pare-feu ne sépare pas. Essai du 30/11/2026 sur `.91` (Euro-Office v9.3.8,
  écouteur sur `.91:18999`) : sans la liste, l'écouteur reçoit `GET /wopi/files/ssrf?access_token=…` ;
  avec, refus `checkIpFilter` (403) et rien reçu, Filestash `.89` toujours joint.
- `ALLOW_PRIVATE_IP_ADDRESS` reste à `false` : il ne s'applique pas au chemin WOPI (même essai, Filestash
  joint sur son IP privée) et garde le filtre pour l'API Docs. JWT reste actif.
- `local.json` est réécrit par l'entrypoint à chaque démarrage : toute surcharge vit dans
  `local-production-linux.json` (`NODE_ENV=production-linux`, lu après `local.json`), monté en fichier ;
  le rôle recrée le conteneur quand il change.
- Pas de volume sur `/var/lib/postgresql` : la base est créée à la construction de l'image et rien ne la
  recrée au démarrage ; un dossier vide monté par-dessus fait boucler le conteneur. Les dossiers `logs`
  et `lib` montés doivent contenir l'arborescence de l'image (sinon nginx ne démarre pas) : le rôle la crée.
- Journal `docservice` en `WARN` : l'`access_token` n'y apparaît que dans les refus `checkIpFilter`.
- Filestash lit `features.office.enable` au démarrage seulement : le rôle Filestash recrée le conteneur
  quand `config.json` change.
- Les routes WOPI de Filestash n'appellent pas `PluginInjector` : sans garde, l'enregistrement
  (`Backend.Save` en direct) échapperait au sas antivirus et l'éditeur survivrait à la déconnexion.
  `plg_security_sessionkill/wopi.go` les garde au niveau du routeur : enregistrement par le sas, session
  refusée si révoquée ou antérieure au démarrage. Pas de contrôle d'inactivité : une édition longue
  enregistre sans que l'utilisateur touche à Filestash.
- **Jeton WOPI dédié.** En amont, l'`access_token` remis à l'éditeur est le cookie de session Filestash
  (`IframeContentHandler`), accepté en paramètre `authorization` sur toute l'API (`pkg/token/propagation.go`) :
  l'éditeur, ses journaux et le flux 101 en clair détenaient la session entière, identifiants du partage
  compris. La garde remplace ce jeton dans la page d'iframe par un jeton aléatoire lié au seul document
  ouvert (path64 du `WOPISrc`) et valable 10 h ; elle rend la session au handler côté serveur. Session brute,
  jeton d'un autre document ou expiré : refus. Filestash ne vérifie pas `X-WOPI-Proof` : sans objet une fois
  le jeton limité au document.
- HAProxy refuse `/filestash/api/wopi/files/` sur le portail (`deny_paths` de l'entrée `filestash` de
  `haproxy_path_backends`) : seul Euro-Office appelle ces routes, en direct sur `.89`.
- Sur le nom public, HAProxy refuse `/hosting/discovery` (Filestash le lit en direct sur `.91`) et pose
  `Content-Security-Policy: frame-ancestors https://<nom de Filestash>` : l'éditeur ne s'affiche que
  dans Filestash. Champs `deny_paths` et `frame_ancestors` de l'entrée `haproxy_extra_backends`,
  repris des réglages de Collabora dans Fichiers.
- Le plugin `plg_editor_onlyoffice` de Filestash n'est pas utilisé : il n'est pas compilé, ignore le
  préfixe `/filestash` et envoie un jeton JWT fixe (`foobar`).
