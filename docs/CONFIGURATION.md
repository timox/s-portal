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
| hôtes et adresses | `hosts.yml` | une VM par groupe `pomeguac_<service>`, le cœur dans `pomeguac` |
| `pomeguac_domain` | `group_vars/all/main.yml` | domaine public ; les noms d'hôte publics en dérivent (`portail.`, `guacamole.`, `vault.`…) |
| `pomeguac_portal_hostname` et `pomeguac_<service>_hostname` | idem | à surcharger si un nom ne suit pas `<préfixe>.<domaine>` |
| `pomeguac_keycloak_issuer` | idem | URL OIDC complète du realm (`https://<keycloak>/realms/<realm>`) ; URL, hôte et realm en dérivent |
| `pomeguac_groups` | idem | noms des groupes de l'annuaire, déclarés **une seule fois** (§ 2) |
| `pomeguac_deploy_<service>` | idem | active ou non chaque service (§ 3) |
| `pomeguac_<service>_backend_host` / `_port` | idem | adresse de chaque service sur les satellites |
| `pomeguac_core_ip` | idem | adresse du cœur, vue des satellites (syslog, agents) |
| `pomeguac_portal_apps` | idem | catalogue des tuiles (§ 5) |
| `pomeguac_github_owner`, `pomeguac_github_repository` | idem | registre des images et dépôt cloné sur les cibles |
| `pomeguac_tls_cert_source` et fichiers associés | idem / `secrets.yml` | certificat : `file` (chemins ou contenu) ou `openbao` |
| `pomeguac_ad_realm`, `pomeguac_ntp_servers`, `pomeguac_dns_*` | idem | annuaire, temps, DNS internes (Kerberos pour Guacamole) |
| `pomeguac_syslog_remote_target` | idem | collecteur de journaux central (le cœur relaie ceux des satellites) |
| `pomeguac_smtp_*` | idem | relais de messagerie |
| `haproxy_path_backends` | `host_vars/<cœur>.yml` | applications servies en sous-chemin du portail |

Les adresses `10.0.x.x`, les noms `*.example.lan` et les groupes `GG-*` livrés sont
des exemples. Une recherche de `example.lan` et de `10.` dans l'inventaire liste ce
qu'il reste à remplacer.

## 2. Groupes et droits

Les groupes viennent de l'annuaire (fédération LDAP de Keycloak) ou de Keycloak.
`configure-keycloak.yml` n'en crée aucun.

| Variable | Contenu |
|---|---|
| `pomeguac_groups` | dictionnaire clé → nom réel du groupe ; tout le reste désigne un groupe par sa clé (`pomeguac_groups.portal_admin`) |
| `pomeguac_portal_view_audiences` | les trois publics du portail : administrateurs, correspondants, utilisateurs |
| `pomeguac_portal_roles` | rôles à périmètre (un groupe qui gère une population) |
| `pomeguac_access_matrix` | par application : `enforced`, `user_groups`, `admin_groups` |

`pomeguac_access_matrix` est rendue **à la fois** dans `haproxy.cfg` (refus 403 hors
des groupes quand `enforced: true`) et dans `policy-manifest.json` lu par l'API :
ce que le proxy applique et ce que le portail affiche ne peuvent pas diverger.

## 3. Services

| Drapeau | Service | Hôte |
|---|---|---|
| `pomeguac_deploy_guacamole` | bastion RDP/SSH/VNC | `pomeguac_guacamole` |
| `pomeguac_deploy_bastion_guac` (dans `group_vars/pomeguac_bastion_guac.yml`) | navigateur confiné | `pomeguac_bastion_guac` |
| `pomeguac_deploy_openbao` | coffre de secrets | `pomeguac_openbao` |
| `pomeguac_deploy_privacyidea`, `pomeguac_deploy_freeradius` | seconds facteurs, RADIUS | `pomeguac_privacyidea` |
| `pomeguac_deploy_oidcwarden` | gestionnaire de mots de passe | `pomeguac_oidcwarden` |
| `pomeguac_deploy_pingvin` | partage de fichiers | `pomeguac_pingvin` |
| `pomeguac_deploy_etherpad`, `pomeguac_deploy_docs`, `pomeguac_deploy_drive` | édition collaborative, documents, fichiers | `pomeguac_etherpad`, `pomeguac_docs`, `pomeguac_drive` |
| `pomeguac_deploy_filestash`, `pomeguac_deploy_eurooffice` | fichiers web, éditeur WOPI | `pomeguac_filestash`, `pomeguac_eurooffice` |
| `pomeguac_deploy_antibot` | page de contrôle anti-robot avant l'authentification | cœur |
| `pomeguac_deploy_pharmsap`, `pomeguac_deploy_crplus` | deux emplacements de site proxifié (§ 5) | cœur |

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

Une entrée de `pomeguac_portal_apps` :

```yaml
- { id: monapp, name: "Mon application", icon: "globe", order: 50,
    url: "https://monapp.{{ pomeguac_domain }}/", description: "…" }
```

| Mode | Ce qu'il faut en plus |
|---|---|
| Lien simple | rien : la tuile pointe vers `url` |
| Navigateur confiné | `category: bastion` ; l'URL doit être autorisée par `pomeguac_bastion_selfservice_allowed_domains` ; `pomeguac_bastion_extra_hosts` si le conteneur ne résout pas le nom |
| Service publié par HAProxy | `deployed`, `backend` ; une route : nom d'hôte dédié (`haproxy_extra_backends` ou `pomeguac_haproxy_routes_custom`) ou sous-chemin (`haproxy_path_backends`) ; une entrée dans `pomeguac_access_matrix` |
| Proxifié | `category: proxysite` ; aujourd'hui deux emplacements (`pomeguac_pharmsap_*`, `pomeguac_crplus_*`) servis par le rôle `pomeguac_intranet_proxy` |

`icon` est un nom d'icône [Lucide](https://lucide.dev/icons/). Les icônes, la
présentation et les textes par vue se règlent aussi dans l'interface
d'administration du portail.

## 6. Ce qui reste à généraliser

| Point | État |
|---|---|
| Préfixe `pomeguac_` | conservé (variables, rôles, images, réseau Docker `pomeguac-net`, `/data/pomeguac`) |
| Sites proxifiés | deux emplacements nommés (`pharmsap`, `crplus`) au lieu d'une liste |
| Commentaires de l'inventaire | gardent l'historique daté des choix du site d'origine |
| Blocs de services retirés (LinShare, Headscale, Sync-in, MSS, Oxidized) | encore présents dans certains gabarits, inactifs (drapeau à `false`) |
| `environments/prod/.env.example` | référence historique ; le `.env` réel est rendu par `pomeguac_config` |
