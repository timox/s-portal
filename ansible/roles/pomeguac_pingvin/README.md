# pomeguac_pingvin

Déploie **pingvin-share-x** (fork actif de `stonith404/pingvin-share`, l'original
étant archivé depuis juin 2025) sur la VM satellite LinShare (10.0.1.87), avec
un **ClamAV dédié**.

> **Statut mis à jour le 23/08/2026 : ce n'est plus une évaluation.** Pingvin est
> le service de partage de fichiers **en activité** depuis la désactivation de
> LinShare le 19/08/2026, décidée en sa faveur. LinShare reste réactivable.
> Limites d'exploitation et point ouvert sur la sauvegarde :
> `docs/04-modules/pingvin/README.md`.

## Caractéristiques

- Mono-app, base **SQLite** embarquée (pas de DB externe).
- Port interne **3000**, exposé via `PINGVIN_BIND`/`PINGVIN_PORT` (`.env`).
- **Auth OIDC native Keycloak**, configurée via l'UI admin (`/admin/config`), pas
  par ce rôle. HAProxy bypass l'auth-request pour ce hostname (`oidc_native: true`
  dans `haproxy_extra_backends`, `group_vars/all/main.yml`).
- **ClamAV dédié** (`pingvin-clamav`, clamd TCP 3310, image `clamav/clamav`).
  Scan **asynchrone** post-upload : un share contenant un fichier infecté est
  supprimé après coup (pas de rejet synchrone).

## Variables (defaults/main.yml)

| Variable | Défaut | Rôle |
|---|---|---|
| `pomeguac_deploy_pingvin` | — (non défini par le rôle ; inventaire : `true` global, rôle appliqué au seul groupe `pomeguac_linshare`) | Flag d'activation |
| `pomeguac_pingvin_version` | `v1.19.1` | Tag image pingvin-share-x |
| `pomeguac_pingvin_clamav_version` | `1.4` | Tag image clamav/clamav |
| `pomeguac_pingvin_bind` | `0.0.0.0` | Bind du port (cross-VM vers HAProxy) |
| `pomeguac_pingvin_port` | `3000` | Port hôte exposé |
| `pomeguac_pingvin_hostname` | `""` (inventaire : `pingvin.example.com`) | Hostname public |
| `pomeguac_pingvin_data_dir` | `/data/pingvin-share` | Données (data/, images/, clamav/) |

## Déploiement

```bash
# Autonome (ne touche pas au core) :
ansible-playbook ansible/deploy-pingvin.yml

# Ou via satellite.yml (provisionne + déploie pingvin sur 1.87 ; LinShare est
# no-op tant que pomeguac_deploy_linshare vaut false)
ansible-playbook ansible/satellite.yml --limit pomeguac_pingvin
```

## Actions opérateur externes (hors Ansible)

1. **Kemp** : déclarer `pingvin.example.com` comme URL autorisée (sinon non routé).
2. **Keycloak — client OIDC** : créé automatiquement par
   `ansible-playbook ansible/configure-keycloak.yml` (client `pingvin-share`
   ajouté à `keycloak_clients`). Le secret généré est persisté dans
   `inventory/group_vars/all/secrets.yml` sous `pomeguac_pingvin_oidc_client_secret`.
   → Pas de création manuelle dans l'UI Keycloak.
3. **pingvin** : sur `https://pingvin.example.com/admin/config`, section OAuth :
   - `oidc-discoveryUri` = `https://kc.example.com/realms/portal/.well-known/openid-configuration` (realm de `pomeguac_keycloak_issuer`, où `configure-keycloak.yml` crée le client — pas `POC`)
   - `oidc-clientId` = `pingvin-share`
   - `oidc-clientSecret` = (valeur de `pomeguac_pingvin_oidc_client_secret` dans secrets.yml)
   - `oidc-scope` = `openid email profile`
