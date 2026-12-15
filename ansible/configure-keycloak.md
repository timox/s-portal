# configure-keycloak.yml

Configure les clients OIDC, le realm, les scopes et les groupes dans un Keycloak
**distant** via l'API admin. Ne deploie rien, ne touche a aucun container, ne
regenere pas le `.env`.

| | |
|---|---|
| **Hotes cibles** | `localhost` (controleur ou EE AWX) |
| **Become** | `false` (appels API uniquement) |
| **Role invoque** | `pomeguac_keycloak` (tasks_from `configure.yml`) |
| **Prerequis** | Keycloak deja deploye et joignable a `pomeguac_keycloak_issuer` |
| **Template AWX** | `Portail - Configure Keycloak` |

## Ce qu'il fait

1. Configure le realm (`keycloak_realm_name`, brute-force protection, SSO timeouts, locales)
2. Cree / met a jour le client-scope `groups` (mapper `oidc-group-membership-mapper`)
3. Cree les groupes ACL (`GG-ADMIN-*`, `GG-USER-*`)
4. (Optionnel) Federation LDAP si `keycloak_configure_ldap: true`
5. Cree / met a jour les clients OIDC : `oauth2-proxy`, `guacamole`, `linshare`,
   `vaultwarden`, `headscale`, `headplane`, `sync-in`, `pingvin-share`, `etherpad`,
   `proconnect` (`keycloak_clients` dans `roles/pomeguac_keycloak/defaults/configure.yml`) — avec redirect URIs, web origins, scopes,
   attributes (incl. `post.logout.redirect.uris` + `backchannel.logout.url`)
6. (Optionnel) Utilisateurs de test POC si `keycloak_create_test_users: true`
7. Comptes de service API (`keycloak_service_accounts`, mot de passe engendre dans OpenBao)

## Tags

Le role porte les tags `keycloak-realm`, `keycloak-scopes`, `keycloak-groups`,
`keycloak-ldap`, `keycloak-clients` (+ `keycloak-secrets`), `keycloak-test-users`,
`keycloak-service-accounts` et `keycloak-configure`.

> **Ils ne filtrent rien via ce playbook.** Le `include_role` porte
> `apply: tags: always` : le tag `always` est herite par toutes les taches
> incluses, qui s'executent donc quels que soient les `--tags` (verifie le
> 24/09/2026 sur une reproduction minimale avec ansible-core : sous
> `--tags <b>`, la tache taguee `<a>` s'execute aussi). `--tags keycloak-clients`
> rejoue donc aussi realm, scopes, groupes, LDAP et comptes de service.

## Variables

Heritees de `inventory/group_vars/all/main.yml` — pas besoin de les repasser :

| Variable | Defaut | Role |
|---|---|---|
| `pomeguac_domain` | `example.com` | Domaine principal (fallback hostnames) |
| `pomeguac_keycloak_issuer` | `https://kc.example.com/realms/portal` | URL issuer OIDC (definit le realm) |
| `pomeguac_portal_hostname` | `portail.example.com` | FQDN du portail (redirect_uris oauth2-proxy) |
| `pomeguac_keycloak_extra_domains` | `[]` | Portails supplementaires sur le meme realm |
| `pomeguac_<service>_hostname` | cf. `all/main.yml` | FQDN par service (guacamole, linshare, etc.) |
| `pomeguac_<service>_oidc_client_id` | `<service>` | Override du client_id |

### Secrets (inventory/group_vars/all/secrets.yml)

| Secret | Obligatoire | Usage |
|---|---|---|
| `pomeguac_keycloak_admin_password` | **oui** | Bind admin Keycloak (aussi auto-genere dans `.generated_secrets` par `deploy-core.yml` si absent, cf. `deploy-core.md`) |
| `pomeguac_oidc_client_secret` | recommande | Si present, met a jour le secret du client oauth2-proxy |
| `pomeguac_linshare_oidc_client_secret` | recommande | Idem pour linshare |
| `pomeguac_oidcwarden_client_secret` | recommande | Idem pour vaultwarden |
| `pomeguac_headscale_oidc_client_secret` | recommande | Idem pour headscale |
| `pomeguac_syncin_oidc_client_secret` | recommande | Idem pour sync-in |

Si un secret n'est pas defini, le client est cree/conserve sans rotation du secret ;
le secret genere par Keycloak est alors relu et persiste dans
`inventory/group_vars/all/secrets.yml` (bloc `blockinfile`, clients portant un
`secret_var_name`, `roles/pomeguac_keycloak/tasks/clients.yml`).

## Exemples CLI

```bash
# Tout pousser (realm + scopes + groupes + clients)
ansible-playbook ansible/configure-keycloak.yml

# NB : --tags keycloak-clients n'isole PAS les clients (cf. section Tags)

# Rotation d'un secret oauth2-proxy (rejoue aussi realm, scopes, groupes, LDAP,
# comptes de service : les tags ne filtrent pas). Le secret doit ensuite etre
# reporte dans secrets.yml (principe 7 : pas de secret durable en extra_vars)
ansible-playbook ansible/configure-keycloak.yml \
  -e "pomeguac_oidc_client_secret=NOUVEAU_SECRET"

# Ajouter un portail secondaire (multi-domain) : la valeur va dans l'inventaire
# (pomeguac_keycloak_extra_domains, group_vars/all/main.yml), puis
ansible-playbook ansible/configure-keycloak.yml
```

## Lancer depuis AWX

Job Template **`Portail - Configure Keycloak`** :

- **Inventory** : `pomeguac` (limite a localhost du EE)
- **Credentials** : `EXAMPLE - Keycloak Admin`
- **Job Tags** : vide (les tags ne filtrent pas, cf. section Tags)
- **Extra Vars** : vide en operation normale (tout dans l'inventaire)

## Dependances

- Keycloak en ligne (le playbook ne fait pas d'attente : il verifie seulement par
  `assert` que `pomeguac_keycloak_issuer` est defini et commence par `http(s)://`)
- Role `pomeguac_keycloak` — voir [roles/pomeguac_keycloak/README.md](roles/pomeguac_keycloak/README.md)
- Definitions des clients dans `roles/pomeguac_keycloak/defaults/configure.yml`
