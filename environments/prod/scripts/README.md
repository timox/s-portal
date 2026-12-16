# Scripts utilitaires — index

Les scripts shell présents dans ce dossier sont **conservés pour les
opérations interactives ou de vérification** que Ansible n'a pas vocation
à reproduire (audit ponctuel, restore interactif, test externe).

> **Path opérationnel** : pour les déploiements et le lifecycle quotidien,
> utiliser Ansible. Voir [`../../../README.md`](../../../README.md) (racine projet)
> et [`../../../ansible/README.md`](../../../ansible/README.md).

## Index

Chaque script est documenté dans le README du rôle Ansible afférent, qui
détaille son usage, son équivalent Ansible (s'il existe) et la raison de
son maintien.

| Script | Rôle Ansible afférent | Couvert par Ansible ? |
|--------|----------------------|-----------------------|
| `backup-{akvorado,configs,etherpad,guacamole,headscale,mss,oidcwarden,openbao,pingvin,portal-db,syncin}.sh` | [`sportal_backup`](../../../ansible/roles/sportal_backup/README.md) | ✅ copié + cron (selon `sportal_backup_<service>_enabled`) |
| `backup-keycloak.sh` | [`sportal_backup`](../../../ansible/roles/sportal_backup/README.md) | non : cron forcé absent (Keycloak externe, `sportal_backup_keycloak_enabled: false`) |
| `backup-keycloak.conf.example` | [`sportal_keycloak`](../../../ansible/roles/sportal_keycloak/README.md) | ⚙️ template config |
| `restore-keycloak.sh` | [`sportal_keycloak`](../../../ansible/roles/sportal_keycloak/README.md#restore-keycloaksh) | ❌ interactif par design |
| `audit-report.sh` | — | ❌ outil ponctuel (PDF ANSSI) |
| `test-external.sh` | — | ❌ lancé depuis l'extérieur du réseau |
| `post-deployment-verification.sh` | — | ❌ smoke tests legacy (oauth2-proxy) |
| `prepare-system.sh` | [`sportal_host`](../../../ansible/roles/sportal_host/README.md#prepare-systemsh) | ✅ bootstrap manuel |
| `setup-data-dirs.sh` | [`sportal_host`](../../../ansible/roles/sportal_host/README.md#setup-data-dirssh) | ✅ recovery manuel |
| `remove-ufw.sh` | [`sportal_host`](../../../ansible/roles/sportal_host/README.md#remove-ufwsh) | ✅ |
| `performance-tuning.sh` | [`sportal_host`](../../../ansible/roles/sportal_host/README.md#performance-tuningsh--vm-optimizationsh) | 🟡 partiel (cas avancés) |
| `vm-optimization.sh` | [`sportal_host`](../../../ansible/roles/sportal_host/README.md#performance-tuningsh--vm-optimizationsh) | 🟡 partiel |
| `docker-purge.sh` | [`sportal_host`](../../../ansible/roles/sportal_host/README.md#docker-purgesh) | ✅ porte de sortie destructive |

## Scripts par module

Certains modules embarquent leurs propres scripts spécialisés :

| Module | Scripts | Doc |
|--------|---------|-----|
| Guacamole | `manage-connections.sh`, `purge-drive.sh`, `purge-recordings.sh`, `scan-airlock.sh`, `diagnose-*.sh`, `install-rds-certs.sh`, `setup-rdp-gateway-cert.sh`, `sync-guacamole-admins.sh`, `install-usertrust-ca.sh` | [`sportal_guacamole`](../../../ansible/roles/sportal_guacamole/README.md#scripts-colocalisés) |
| LinShare | `backup-linshare.sh`, `configure-linshare-oidc.sh` | [`sportal_linshare`](../../../ansible/roles/sportal_linshare/README.md) |

## Principe

Ansible n'a de valeur ajoutée que pour les opérations **répétables et
configurables par inventaire** (déploiement, cron, config). Les opérations
**one-shot interactives** (restore avec arguments précis, audit PDF
ponctuel, test externe depuis l'extérieur du réseau) restent en shell — les
wrapper en playbook ajoute une couche d'indirection (extra_vars + become +
délégation) pour zéro bénéfice.

Détails dans [`../../../CLAUDE.md`](../../../CLAUDE.md), chapitre
*DÉPLOIEMENT — Ansible*.
