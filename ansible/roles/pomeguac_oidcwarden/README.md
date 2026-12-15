# pomeguac_oidcwarden

Déploie [OIDCWarden](https://github.com/Timshel/OIDCWarden) (fork de
[Vaultwarden](https://github.com/dani-garcia/vaultwarden) avec SSO OIDC
avancé) via `docker_compose_v2`.

**Déploiement** : satellite VM `portal-sat3.example.lan` (10.0.1.88).
**Hostname public** : `vault.{{ pomeguac_domain }}`.

Pas de template de configuration : toutes les variables runtime sont injectées
dans `.env` par le rôle `pomeguac_config`. Le container lit `SSO_*` via
variables d'environnement.

## Stack Docker

| Container | Image | Port hôte | Rôle |
|-----------|-------|-----------|------|
| `oidcwarden` | `timshel/oidcwarden:v2026.7.0-1` | 8222 | Service complet (web + API + WebSocket) |

DB : SQLite local sur `/data/vaultwarden/db.sqlite3` (pas de PostgreSQL séparé).

Backend HAProxy sur le core (.85) :

```
vault.<domain> ──HAProxy──▶ 10.0.1.88:8222 (oidcwarden direct, OIDC natif)
```

Auth : OIDC natif via Keycloak (bypass oauth2-proxy). Le client Keycloak
`vaultwarden` est confidential, géré par `configure-keycloak.yml`.

## Variables principales

| Variable | Défaut | Description |
|----------|--------|-------------|
| `pomeguac_deploy_oidcwarden` | — (non défini par le rôle ; inventaire : `true`) | Active le déploiement |
| `pomeguac_oidcwarden_version` | `v2026.7.0-1` | Image OIDCWarden |
| `pomeguac_oidcwarden_port` | `8222` | Port exposé sur l'hôte |
| `pomeguac_oidcwarden_hostname` | `vault.{{ pomeguac_domain }}` | Hostname public |
| `pomeguac_oidcwarden_client_id` | `vaultwarden` | Client Keycloak |
| `pomeguac_oidcwarden_data_dir` | `/data/vaultwarden` | DB + attachments |

### SSO OIDC

| Variable | Défaut | Effet |
|----------|--------|-------|
| `pomeguac_oidcwarden_sso_only` | `false` | Si `true` : login email/mdp désactivé, **uniquement** SSO |
| `pomeguac_oidcwarden_signups_allowed` | `false` | Inscription publique désactivée |
| `pomeguac_oidcwarden_invitations_allowed` | `true` | Invitations admin autorisées |

### Rôles via OIDC

| Variable | Défaut | Effet |
|----------|--------|-------|
| `pomeguac_oidcwarden_roles_enabled` | `true` | Mapping rôles depuis le token |
| `pomeguac_oidcwarden_roles_token_path` | `/resource_access/vaultwarden/roles` | Chemin JSON dans le token |

Les rôles supportés sont `admin` (accès admin panel) et `user`. À configurer
côté Keycloak : **Realm Roles** + Client Roles `vaultwarden`, mappés vers
`resource_access.vaultwarden.roles`.

### Organisations via groupes OIDC

| Variable | Défaut | Effet |
|----------|--------|-------|
| `pomeguac_oidcwarden_orgs_enabled` | `true` | Provisionne les orgs depuis les groupes Keycloak |
| `pomeguac_oidcwarden_orgs_token_path` | `/groups` | Chemin JSON dans le token |
| `pomeguac_oidcwarden_orgs_revocation` | `true` | Révocation d'org au logout |

Chaque groupe Keycloak listé dans le claim `groups` devient une organisation
OIDCWarden (créée à la volée). L'utilisateur est ajouté/retiré
automatiquement à chaque login.

### Secrets

| Variable | Source | Description |
|----------|--------|-------------|
| `pomeguac_oidcwarden_client_secret` | `secrets.yml` | Client Keycloak `vaultwarden` |
| `pomeguac_oidcwarden_admin_token` | `.generated_secrets` du cœur | Token admin panel (`/admin`) — auto-généré au premier `deploy-core.yml` (`pomeguac_config/tasks/secrets.yml`), lu par le satellite via `slurp` |

## Tags

| Tag | Description |
|-----|-------------|
| `oidcwarden` | Toutes les tâches |

---

## Mode WebAuthn passwordless (Keycloak passkey + OIDC)

Cible : permettre la connexion **sans saisir de mot de passe** via une
passkey FIDO2 (Windows Hello, Touch ID, clé YubiKey, etc.). Le mot de
passe maître de déchiffrement du coffre reste nécessaire **une fois par
appareil** (architecture zero-knowledge de Vaultwarden — par design,
impossible à supprimer sans Key Connector enterprise).

### Architecture

```
Navigateur ──▶ vault.<domain>/login
                  │
                  │ click "Enterprise Single Sign-On"
                  ▼
              OIDCWarden  ──redirect OIDC──▶  Keycloak (client vaultwarden)
                                                │
                                                │ flow "browser-passkey"
                                                ▼
                                          Demande passkey
                                          (PIN ou biometrie locale)
                                                │
                                                ▼
                                          Token OIDC ──▶ OIDCWarden
                                                              │
                                                              ▼
                                                  Demande mot de passe maître
                                                  (1ère connexion / 1er appareil)
                                                              │
                                                              ▼
                                              Vault déchiffré localement
                                              (unlock biométrique ensuite)
```

### Pré-requis

1. **Keycloak realm avec flow passkey activé** — procédure complète dans
   [`environments/prod/docs/04-modules/keycloak/PASSKEY-2FA-FLOW.md`](../../../environments/prod/docs/04-modules/keycloak/PASSKEY-2FA-FLOW.md).
   Résumé :
   - *Authentication → Policies → WebAuthn Passwordless Policy* :
     `Require Resident Key: Yes`, `User Verification Requirement: required`
   - Dupliquer le flow `browser` → `browser-passkey` (Username Form +
     Passkey conditional)
   - Lier ce flow au client `vaultwarden` ou en flow par défaut realm
2. **Utilisateur a enregistré une passkey** dans son compte Keycloak
   (`https://kc.<domain>/realms/portal/account/`)
3. **Client Keycloak `vaultwarden`** configuré (voir section *Client OIDC
   Keycloak* ci-dessous)

### Configuration OIDCWarden pour passwordless

Dans `inventory/group_vars/all/main.yml` :

```yaml
# Désactive le login email/mdp natif Vaultwarden → SSO obligatoire
pomeguac_oidcwarden_sso_only: true

# Rôles activés pour mapping admin
pomeguac_oidcwarden_roles_enabled: true
pomeguac_oidcwarden_roles_token_path: "/resource_access/vaultwarden/roles"

# Orgs auto-provisionnées via groupes Keycloak
pomeguac_oidcwarden_orgs_enabled: true
pomeguac_oidcwarden_orgs_token_path: "/groups"
pomeguac_oidcwarden_orgs_revocation: true
```

Redéployer :

```bash
ansible-playbook ansible/satellite.yml --limit portal-sat3.example.lan \
  -e pomeguac_oidcwarden_recreate=always
```

### Flux utilisateur (1ʳᵉ connexion)

1. Utilisateur ouvre `https://vault.<domain>` → page de login Vaultwarden
2. Comme `SSO_ONLY=true`, **seul** le bouton *Enterprise Single Sign-On*
   est affiché (pas de formulaire email/mdp)
3. Redirige vers Keycloak → flow `browser-passkey` demande la passkey
4. Sélection de la passkey enregistrée → PIN ou biométrie locale
5. Retour à OIDCWarden, qui demande le **mot de passe maître Vaultwarden**
   (chiffrement du coffre — distinct du mot de passe AD)
6. Coffre déchiffré, session active

### Flux utilisateur (connexions suivantes)

1. Ouverture du navigateur → cookie OIDC encore valide
2. Bouton SSO → Keycloak vérifie la session (SSO max 1 h) ou redemande
   la passkey
3. Retour OIDCWarden → le vault est déjà déchiffré (cache local navigateur
   ou extension)
4. Pas de mot de passe maître saisi (l'extension Bitwarden Browser /
   l'app Desktop le mémorise après unlock biométrique)

### Limitations (à connaître)

| Limitation | Détail |
|-----------|--------|
| Mot de passe maître toujours nécessaire 1× | Architecture zero-knowledge : le serveur ne peut pas déchiffrer le vault. Sans **Key Connector** enterprise, le mot de passe maître reste indispensable au moins une fois par appareil. |
| Pas de SCIM provisioning | OIDCWarden ne supporte pas SCIM aujourd'hui : la création d'utilisateurs se fait à la 1ʳᵉ connexion OIDC ou par invitation admin |
| Mobile : passkey via plateforme | iOS/Android : la passkey doit être synchronisée via iCloud Keychain / Google Passkey Manager pour fonctionner sur mobile |
| Reset oublié | Si l'utilisateur perd à la fois sa passkey **et** son mot de passe maître, le vault est **irrécupérable** côté serveur. Backup manuel obligatoire. |
| `User Verification: required` | Force PIN/biométrie sur l'authenticator. Les clés sans verification (vieilles YubiKey) ne pourront pas être utilisées en passwordless |

### Vérifications post-deploy

```bash
# Confirmer SSO_ONLY actif
ssh root@portal-sat3.example.lan \
  docker exec oidcwarden env | grep -E 'SSO_|SIGNUPS_ALLOWED'
# attendu : SSO_ONLY=true, SIGNUPS_ALLOWED=false

# Tester le flux : naviguer vers vault.<domain>
#  → doit afficher UNIQUEMENT le bouton SSO (pas de formulaire login)

# Vérifier qu'une passkey est enregistrée côté Keycloak
# https://kc.<domain>/realms/portal/account/security/signing-in
#  → section "Passkey" doit lister au moins une entrée
```

### Bascule progressive (recommandé)

Ne pas activer `sso_only=true` immédiatement pour tous les utilisateurs :

1. **Phase 1 (en cours)** : `sso_only=false`, les utilisateurs créent leur
   compte OIDCWarden via SSO mais peuvent encore se logger par mdp si OIDC
   indisponible.
2. **Phase 2** : tous les utilisateurs ont enregistré une passkey dans
   Keycloak + ont migré leur compte.
3. **Phase 3** : `sso_only=true` — passwordless activé en hard.

État actuel : **Phase 1** (`pomeguac_oidcwarden_sso_only: false` par défaut).

Voir la roadmap globale MFA →
[`environments/prod/docs/05-securite/STRATEGIE-MFA-WEBAUTHN-VS-RADIUS.md`](../../../environments/prod/docs/05-securite/STRATEGIE-MFA-WEBAUTHN-VS-RADIUS.md).

---

## Admin panel

Accessible via `https://vault.<domain>/admin` avec
`pomeguac_oidcwarden_admin_token`. Permet :
- Configuration SMTP
- Gestion des utilisateurs invités
- Inspection des organisations
- Backups manuels SQLite

Le token est auto-généré et persisté en clair dans `.generated_secrets` sur le
cœur (il n'est pas dans `secrets.yml`, sauf surcharge explicite) — pour le
récupérer :

```bash
ssh root@10.0.1.85 \
  grep oidcwarden_admin_token /data/pomeguac/environments/prod/.generated_secrets
```

---

## SMTP et invitations

Le rôle injecte les `pomeguac_smtp_*` (depuis `group_vars/all/main.yml`) :

```env
SMTP_HOST=relaismtp.{{ pomeguac_domain }}
SMTP_PORT=25
SMTP_FROM=noreply@{{ pomeguac_domain }}
SMTP_SECURITY=starttls
SMTP_AUTH=false
```

Sans SMTP fonctionnel, les invitations échouent silencieusement (l'utilisateur
n'est jamais notifié). Vérifier les logs container `oidcwarden` après chaque
invitation pour confirmer l'envoi.

---

## Backups

Cron via `pomeguac_backup` (schedule `30 2 * * *`). Sauvegarde :
- `db.sqlite3` (vacuum avant dump pour cohérence)
- `attachments/` (pièces jointes)
- `sends/` (Bitwarden Send)

Voir [`../pomeguac_backup/README.md`](../pomeguac_backup/README.md).

---

## Client OIDC Keycloak

Géré par `configure-keycloak.yml`. Paramètres :

| Paramètre | Valeur |
|-----------|--------|
| Client ID | `vaultwarden` |
| Access Type | `confidential` |
| Standard Flow | ON |
| Direct Access Grants | ON |
| PKCE | `S256` |
| Valid Redirect URIs | `https://vault.<domain>/identity/connect/oidc-signin` |
| Web Origins | `https://vault.<domain>` |

**Mappers** :
- `groups` (Group Membership → claim `groups`)
- `email`, `preferred_username` (standard)
- `roles` (Client Role → claim `resource_access.vaultwarden.roles`)

---

## Commandes CLI

```bash
# Déploiement
ansible-playbook ansible/satellite.yml --limit portal-sat3.example.lan
ansible-playbook ansible/deploy-oidcwarden.yml

# Recreate
ansible-playbook ansible/satellite.yml --limit portal-sat3.example.lan \
  -e pomeguac_oidcwarden_recreate=always

# Logs
ansible-playbook ansible/manage.yml --tags "logs,oidcwarden"

# Backup manuel (sur la VM)
ssh root@portal-sat3.example.lan /usr/local/bin/backup-oidcwarden.sh
```

## Références

- OIDCWarden : https://github.com/Timshel/OIDCWarden
- Vaultwarden (upstream) : https://github.com/dani-garcia/vaultwarden
- Wiki SSO OIDCWarden : https://github.com/Timshel/OIDCWarden/wiki/SSO-using-OpenId-Connect
