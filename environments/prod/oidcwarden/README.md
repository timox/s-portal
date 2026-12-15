# OIDCWarden — coffre-fort de mots de passe

Fork de Vaultwarden (Timshel) avec SSO OIDC étendu : rôles et organisations pilotés
par le jeton Keycloak. Service du portail déployé sur la VM `10.0.1.88`, publié sous
`https://vault.example.com/`. Ce dossier contient le compose et la note de mapping des
groupes ; tout le reste vient de l'inventaire. État au 24/09/2026.

Documentation amont : https://github.com/Timshel/OIDCWarden (et `SSO.md` du même dépôt).

## Contenu du dossier

| Fichier | Rôle |
|---|---|
| `docker-compose.yml` | service `vaultwarden` (nom de conteneur historique), image `timshel/oidcwarden:${OIDCWARDEN_VERSION}`, port `8222:80`, données `/data/vaultwarden`, bundle CA `/data/certs/ca-bundle.crt`, réseau `pomeguac-net` ; toutes les variables `SSO_*` y sont déclarées, alimentées par `../.env` |
| `GROUPS-MAPPING.md` | comment les groupes Keycloak deviennent organisations / groupes d'organisation / collections, et les deux modèles possibles |

Il n'y a **pas** de `.env` ni de `.env.example` à copier : `environments/prod/.env` est
rendu sur la VM par le rôle `pomeguac_config` (`dot_env.j2`) à chaque déploiement.

## Déploiement

```bash
# depuis le contrôleur
cd /data/pomeguac/ansible
ansible-playbook deploy-oidcwarden.yml                 # .env + compose sur portal-sat3.example.lan
# ou
ansible-playbook satellite.yml --limit portal-sat3.example.lan --tags oidcwarden
```

`deploy-oidcwarden.yml` (`hosts: pomeguac_oidcwarden`, mode satellite) enchaîne
`pomeguac_common`, `pomeguac_config` puis `pomeguac_oidcwarden`, qui lance
`docker compose` (projet `oidcwarden`, `pull: missing`) et vérifie que le conteneur
`vaultwarden` tourne. Le flag est `pomeguac_deploy_oidcwarden: true` dans
`group_vars/all/main.yml`. Aucune commande `docker compose` à la main : un conteneur
relancé hors Ansible sera recréé au prochain déploiement.

## Variables (inventaire → `.env` → conteneur)

| Inventaire (`group_vars/all/main.yml`) | Valeur | `.env` | Conteneur |
|---|---|---|---|
| `pomeguac_oidcwarden_version` | `v2026.7.0-1` | `OIDCWARDEN_VERSION` | tag d'image |
| `pomeguac_oidcwarden_hostname` | `vault.example.com` | `OIDCWARDEN_HOSTNAME` | (HAProxy) ; `DOMAIN` du conteneur = `https://vault.${DOMAIN}` |
| `pomeguac_oidcwarden_backend_host` / `_port` | `10.0.1.88` / `8222` | — | cible du backend HAProxy `bk_vaultwarden` |
| `pomeguac_oidcwarden_port` | `8222` | `OIDCWARDEN_PORT` | port publié (`VAULTWARDEN_PORT` dans le compose n'est pas rendu : le défaut `8222` s'applique) |
| `pomeguac_oidcwarden_client_id` | `vaultwarden` | `OIDCWARDEN_CLIENT_ID` | `SSO_CLIENT_ID` |
| `pomeguac_oidcwarden_client_secret` (`secrets.yml`, écrit par `configure-keycloak.yml`) | — | `OIDCWARDEN_CLIENT_SECRET` | `SSO_CLIENT_SECRET` |
| `pomeguac_keycloak_issuer` | `https://kc.example.com/realms/portal` | `KEYCLOAK_ISSUER` | `SSO_AUTHORITY` |
| `pomeguac_oidcwarden_sso_only` | `false` | `OIDCWARDEN_SSO_ONLY` | `SSO_ONLY` |
| `pomeguac_oidcwarden_signups_allowed` / `_invitations_allowed` | `false` / `true` | `OIDCWARDEN_SIGNUPS_ALLOWED` / `_INVITATIONS_ALLOWED` | rendues mais le compose lit `VAULTWARDEN_SIGNUPS_ALLOWED` / `VAULTWARDEN_INVITATIONS_ALLOWED` (non rendues) → défauts du compose `false` / `true`, mêmes valeurs |
| `pomeguac_oidcwarden_roles_enabled` / `_roles_token_path` | `true` / `/resource_access/vaultwarden/roles` | `OIDCWARDEN_ROLES_*` | `SSO_ROLES_ENABLED`, `SSO_ROLES_TOKEN_PATH` |
| `pomeguac_oidcwarden_orgs_enabled` / `_orgs_revocation` / `_orgs_token_path` | `true` / `true` / `/groups` | `OIDCWARDEN_ORGS_*` | `SSO_ORGANIZATIONS_*` |
| `pomeguac_oidcwarden_orgs_all_collections` / `_orgs_groups_enabled` / `_groups_allowlist` | `true` / `true` / `""` | `OIDCWARDEN_ORGS_ALL_COLLECTIONS`, `OIDCWARDEN_ORGS_GROUPS_ENABLED`, `OIDCWARDEN_GROUPS_ALLOWLIST` | `SSO_ORGANIZATIONS_ALL_COLLECTIONS`, `SSO_ORGANIZATIONS_GROUPS_ENABLED`, `SSO_PROVIDER_GROUPS_ALLOWLIST` |
| `oidcwarden_admin_token` (`.generated_secrets` du cœur, généré par `pomeguac_config/tasks/secrets.yml`) | — | `OIDCWARDEN_ADMIN_TOKEN` | `ADMIN_TOKEN` (`/admin`) |

Fixés dans le compose (pas de variable) : `SSO_ENABLED=true`, `SSO_SCOPES="email profile groups"`,
`SSO_FRONTEND=override`, `SSO_SIGNUPS_MATCH_EMAIL=true`, `SSO_ALLOW_UNKNOWN_EMAIL_VERIFICATION=true`,
`SSO_ROLES_DEFAULT_TO_USER=true`, `ORGANIZATION_INVITE_AUTO_ACCEPT=true`, `ORG_GROUPS_ENABLED=true`,
`SSO_SYNC_ON_REFRESH=true`, `WEBSOCKET_ENABLED=true`, `ICON_SERVICE=internal`, `LOG_LEVEL=info`,
`EXTENDED_LOGGING=true`, `TZ=Europe/Paris`. SMTP : bloc commenté, non configuré.

## Accès et groupes

Le coffre est **derrière le portail** : HAProxy exige une session oauth2-proxy et
l'appartenance à `GG-USER-VAULTWARDEN`, `GG-ADMIN-VAULTWARDEN` ou `GG-ADMIN-PORTAIL`
(`pomeguac_access_matrix.vaultwarden`, `enforced: true`), puis OIDCWarden fait son propre
OIDC (client Keycloak `vaultwarden`, PKCE S256, callback
`/identity/connect/oidc-signin`). Détail et séquence :
[`docs/04-modules/vaultwarden/OIDCWARDEN-SSO.md`](../docs/04-modules/vaultwarden/OIDCWARDEN-SSO.md).

Les clients Bitwarden officiels (extension, bureau, mobile) se configurent en
« self-hosted » avec `https://vault.example.com` ; ils traversent la même gate HAProxy.

## Exploitation

| Action | Commande / lieu |
|---|---|
| Console d'administration | `https://vault.example.com/admin`, jeton = `OIDCWARDEN_ADMIN_TOKEN` du `.env` rendu sur `.88` (`/data/pomeguac/environments/prod/.env`, mode 0600) |
| Journaux | sur `.88` : `docker logs vaultwarden --tail 100 -f` (et via syslog sur le cœur) |
| Sauvegarde | `environments/prod/scripts/backup-oidcwarden.sh`, cron posé par `pomeguac_backup` (`pomeguac_backup_oidcwarden_cron: "30 2 * * *"`) |
| Montée de version | changer `pomeguac_oidcwarden_version` dans l'inventaire, relancer `deploy-oidcwarden.yml` |
| Mapping groupes → organisations | `GROUPS-MAPPING.md` (actions dans l'interface du coffre, puis variables d'inventaire) |

## Sources

`docker-compose.yml`, `GROUPS-MAPPING.md`, `ansible/deploy-oidcwarden.yml`, `ansible/satellite.yml`,
`ansible/roles/pomeguac_oidcwarden/{defaults/main.yml,tasks/*.yml}`,
`ansible/roles/pomeguac_config/templates/dot_env.j2`, `ansible/roles/pomeguac_config/tasks/secrets.yml`,
`ansible/inventory/group_vars/all/main.yml`, `ansible/inventory/hosts.yml`,
`ansible/roles/pomeguac_haproxy/templates/haproxy.cfg.j2`, `ansible/roles/pomeguac_backup/defaults/main.yml`,
`ansible/roles/pomeguac_keycloak/defaults/configure.yml`.
