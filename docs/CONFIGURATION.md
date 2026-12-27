# Configuration

Tout ce qui est propre à un site se règle dans `ansible/inventory/`. Les rôles n'en
contiennent pas : changer de domaine, d'annuaire ou de liste d'applications ne
demande aucune modification de code.

Après chaque changement, vérifier le rendu sans VM :

```bash
cd ansible && ansible-playbook tests/render-snapshot.yml -e snapshot_dir=/tmp/rendu
```

## 1. Le minimum à régler

| Variable | Fichier | Rôle |
|---|---|---|
| hôtes et adresses | `hosts.yml` | une VM par groupe `sportal_<service>`, le cœur dans `sportal` |
| `sportal_domain` | `group_vars/all/main.yml` | domaine public ; les noms d'hôte publics en dérivent (`portail.`, `guacamole.`, `vault.`…) |
| `sportal_portal_hostname` et `sportal_<service>_hostname` | idem | à surcharger si un nom ne suit pas `<préfixe>.<domaine>` |
| `sportal_keycloak_issuer` | idem | URL OIDC complète du realm (`https://<keycloak>/realms/<realm>`) ; URL, hôte et realm en dérivent |
| `sportal_groups` | idem | noms des groupes de l'annuaire, déclarés **une seule fois** (§ 2) |
| `sportal_deploy_<service>` | idem | active ou non chaque service (§ 3) |
| `sportal_<service>_backend_host` / `_port` | idem | adresse de chaque service sur les satellites |
| `sportal_core_ip` | idem | adresse du cœur, vue des satellites (syslog, agents) |
| `sportal_portal_apps` | idem | catalogue des tuiles (§ 5) |
| `sportal_github_owner`, `sportal_github_repository` | idem | registre des images et dépôt cloné sur les cibles |
| `sportal_tls_cert_source` et fichiers associés | idem / `secrets.yml` | certificat : `file` (chemins ou contenu) ou `openbao` |
| `sportal_ad_realm`, `sportal_ntp_servers`, `sportal_dns_*` | idem | annuaire, temps, DNS internes (Kerberos pour Guacamole) |
| `sportal_syslog_remote_target` | idem | collecteur de journaux central (le cœur relaie ceux des satellites) |
| `sportal_smtp_*` | idem | relais de messagerie |
| `haproxy_path_backends` | `host_vars/<cœur>.yml` | applications servies en sous-chemin du portail |

Les adresses `10.0.x.x`, les noms `*.example.lan` et les groupes `example-*` livrés sont
des exemples. Une recherche de `example.lan` et de `10.` dans l'inventaire liste ce
qu'il reste à remplacer.

## 2. Groupes et droits

Les groupes viennent de l'annuaire (fédération LDAP de Keycloak) ou de Keycloak.
`configure-keycloak.yml` n'en crée aucun.

| Variable | Contenu |
|---|---|
| `sportal_groups` | dictionnaire clé → nom réel du groupe ; tout le reste désigne un groupe par sa clé (`sportal_groups.portal_admin`) |
| `sportal_portal_view_audiences` | les trois publics du portail : administrateurs, correspondants, utilisateurs |
| `sportal_portal_roles` | rôles à périmètre (un groupe qui gère une population) |
| `sportal_access_matrix` | par application : `enforced`, `user_groups`, `admin_groups` |

`sportal_access_matrix` est rendue **à la fois** dans `haproxy.cfg` (refus 403 hors
des groupes quand `enforced: true`) et dans `policy-manifest.json` lu par l'API :
ce que le proxy applique et ce que le portail affiche ne peuvent pas diverger.

## 3. Services

| Drapeau | Service | Hôte |
|---|---|---|
| `sportal_deploy_guacamole` | bastion RDP/SSH/VNC | `sportal_guacamole` |
| `sportal_deploy_bastion_guac` (dans `group_vars/sportal_bastion_guac.yml`) | navigateur confiné | `sportal_bastion_guac` |
| `sportal_deploy_openbao` | coffre de secrets | `sportal_openbao` |
| `sportal_deploy_privacyidea`, `sportal_deploy_freeradius` | seconds facteurs, RADIUS | `sportal_privacyidea` |
| `sportal_deploy_oidcwarden` | gestionnaire de mots de passe | `sportal_oidcwarden` |
| `sportal_deploy_pingvin` | partage de fichiers | `sportal_pingvin` |
| `sportal_deploy_etherpad`, `sportal_deploy_docs`, `sportal_deploy_drive` | édition collaborative, documents, fichiers | `sportal_etherpad`, `sportal_docs`, `sportal_drive` |
| `sportal_deploy_filestash`, `sportal_deploy_eurooffice` | fichiers web, éditeur WOPI | `sportal_filestash`, `sportal_eurooffice` |
| `sportal_deploy_antibot` | page de contrôle anti-robot avant l'authentification | cœur |
| `sportal_deploy_app1`, `sportal_deploy_app2` | deux emplacements de site proxifié (§ 5) | cœur |

Un service désactivé n'a ni route HAProxy, ni tuile, ni client Keycloak actif.

## 4. Secrets

| Où | Quoi |
|---|---|
| `group_vars/all/secrets.yml` (non versionné) | clé de descellement et AppRoles d'OpenBao, secrets clients OIDC (écrits par `configure-keycloak.yml`), mots de passe de base. Modèle : `secrets.yml.example` |
| `.generated_secrets` sur le cœur | mots de passe générés au premier `deploy-core.yml` (Redis, cookie oauth2-proxy, clé de chiffrement…) ; les satellites les lisent, ne les régénèrent pas |
| OpenBao, `secret/users/<login>/creds/*` | identifiants des utilisateurs, écrits par `credentials-api` |
| OpenBao, `secret/apps/*` | secrets de service, lus au rendu par l'AppRole `ansible` |

Secrets de service à écrire dans OpenBao avant d'activer le service correspondant
(étape 5 de l'installation) :

| Chemin | Champs lus | Utilisé par |
|---|---|---|
| `secret/apps/guacamole-svc-admin` | `password` | compte de service Guacamole lu par `credentials-api` (toujours) |
| `secret/apps/github-ghcr` | `token` | login ghcr.io si les paquets sont privés |
| `secret/apps/oidcwarden` | jeton d'admin, secret client | OIDCWarden |
| `secret/apps/docs`, `secret/apps/drive` | clé Django, mot de passe de base… | Docs, Fichiers |
| `secret/apps/eurooffice` | secret JWT | Euro-Office |
| `secret/apps/privacyidea`, `secret/apps/freeradius` | engendrés ou lus par leurs rôles | privacyIDEA, FreeRADIUS |
| `secret/apps/guacamole-jmx`, `secret/apps/dns-update`, `secret/apps/acme-dns`, `secret/apps/antibot` | selon le rôle | supervision JMX, DNS dynamique, ACME, anti-bot |

Les noms exacts des champs sont dans les lookups `vault_kv2_get` de
`group_vars/all/main.yml` et des rôles (`grep -rn vault_kv2_get ansible/`).

## 5. Publier une application

Une entrée de `sportal_portal_apps` :

```yaml
- { id: monapp, name: "Mon application", icon: "globe", order: 50,
    url: "https://monapp.{{ sportal_domain }}/", description: "…" }
```

| Mode | Ce qu'il faut en plus |
|---|---|
| Lien simple | rien : la tuile pointe vers `url` |
| Navigateur confiné | `category: bastion` ; l'URL doit être autorisée par `sportal_bastion_selfservice_allowed_domains` ; `sportal_bastion_extra_hosts` si le conteneur ne résout pas le nom |
| Service publié par HAProxy | `deployed`, `backend` ; une route : nom d'hôte dédié (`haproxy_extra_backends` ou `sportal_haproxy_routes_custom`) ou sous-chemin (`haproxy_path_backends`) ; une entrée dans `sportal_access_matrix` |
| Proxifié | `category: proxysite` ; aujourd'hui deux emplacements (`sportal_app1_*`, `sportal_app2_*`) servis par le rôle `sportal_intranet_proxy` |

`icon` est un nom d'icône [Lucide](https://lucide.dev/icons/). Les icônes, la
présentation et les textes par vue se règlent aussi dans l'interface
d'administration du portail.

## 6. Ce qui reste à généraliser

| Point | État |
|---|---|
| Préfixe `sportal_` | conservé (variables, rôles, images, réseau Docker `sportal-net`, `/data/sportal`) |
| Sites proxifiés | deux emplacements nommés (`app1`, `app2`) au lieu d'une liste |
| Commentaires de l'inventaire | gardent l'historique daté des choix du site d'origine |
| Blocs de services retirés (LinShare, Headscale, Sync-in, MSS, Oxidized) | encore présents dans certains gabarits, inactifs (drapeau à `false`) |
| `environments/prod/.env.example` | référence historique ; le `.env` réel est rendu par `sportal_config` |

## Vérifier une configuration déléguée

Les capacités et les populations sont déclarées dans l’inventaire. Dans
**Configuration → Groupes & apps**, l’administrateur choisit les onglets proposés
à chaque rôle. La console indique les capacités manquantes. Les cases modifient
la présentation de la console, sans attribuer de droits.

| Parcours | Comportement à vérifier |
|---|---|
| Groupes & apps | Changer rapidement de rôle. Les cases et le dernier auteur restent ceux du rôle sélectionné. Une liste vide et un échec de lecture ont des messages distincts. |
| Affichage | Une audience personnelle hors du périmètre d’écriture reste consultable. Refuser de quitter un brouillon conserve le texte. Rafraîchir relit la vue sélectionnée. |
| Annonce générale | Changer de rôle émetteur pendant la lecture. Confirmer le destinataire avant diffusion. Les super-administrateurs voient les annonces actives de toutes les populations. |
| Validation utilisateur | Rechercher par identifiant ou service dans le groupe. Sélectionner un login ouvre le diagnostic sans perdre le filtre. |
| Guacamole → Nettoyage | Après modification du login, recharger le dossier avant toute suppression. |

Le catalogue personnel reste celui de l’appelant. Pour les super-administrateurs,
l’éditeur demande `GET /api/catalogue?group=…` pour une audience déclarée.
Cette projection d’un seul groupe ne simule pas les droits cumulés d’une personne.
Les correspondants conservent leur catalogue personnel. Le champ `canEdit` de la
présentation indique la portée d’écriture. L’API revérifie le droit et l’existence
du groupe lors de la sauvegarde.

La liste des membres utilise `GET /api/groups/{name}/members?page=1&q=…`.
Une page contient au plus 50 résultats visibles. `hasMore` indique si une suite
existe. Le décalage se calcule après filtrage, sans exposer de total hors
périmètre. Une page éloignée peut nécessiter plusieurs lectures Keycloak.
Sans paramètre de page, la limite historique de 500 reste en vigueur.

Mettre à jour l’API avant le portail. Une ancienne API ne fournit ni
`canEdit` ni `hasMore`. Contrôler ensuite les profils administrateur,
correspondant général et correspondant limité avec les groupes de l’instance.
