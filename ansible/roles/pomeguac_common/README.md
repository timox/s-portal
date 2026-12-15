# pomeguac_common

Tâches communes exécutées sur chaque hôte avant les rôles de service : création des réseaux Docker bridge locaux et construction du bundle CA (système + CA personnalisés + certificat wildcard auto-signé).

Ce rôle n'est la dépendance meta d'aucun autre rôle : chaque playbook l'inclut explicitement avant les rôles de service (principe « dépendances meta minimales »).

## Variables principales

| Variable | Défaut | Description |
|----------|--------|-------------|
| `pomeguac_data_dir` | `/data` | Répertoire de données de base (doit correspondre au rôle `pomeguac_host`) |
| `pomeguac_docker_networks` | Voir `defaults/main.yml` | Liste des réseaux Docker bridge à créer sur cet hôte |
| `pomeguac_ca_bundle_path` | `/data/certs/ca-bundle.crt` | Chemin du bundle CA généré |
| `pomeguac_system_ca_bundle` | `/etc/ssl/certs/ca-certificates.crt` | Magasin CA système utilisé comme base |
| `pomeguac_custom_ca_dir` | `/data/certs/custom-ca` | Répertoire des CA personnalisés (format PEM, extensions `.crt`/`.pem`/`.cer`) |
| `pomeguac_ca_wildcard_cert_path` | `/data/certs/wildcard.<domain>.crt` | Chemin du certificat wildcard (positionné par le rôle `pomeguac_certs`) |
| `pomeguac_ghcr_force_login` | `false` | Force le `docker login ghcr.io` (images privées) |
| `pomeguac_docker_prune_enabled` | `true` | Cron hebdomadaire de purge des images Docker inutilisées |
| `pomeguac_docker_prune_retention_hours` | `168` | Âge minimal (heures) d'une image purgée |
| `pomeguac_docker_prune_schedule` | `17 3 * * 0` | Horaire cron de la purge |

**Déploiement multi-VM** : surcharger `pomeguac_docker_networks` dans `group_vars/<groupe>.yml` pour ne créer que les réseaux référencés par les docker-compose de ce service. La communication inter-VM passe par IP physique via les variables `pomeguac_*_backend_host`.

> Les réseaux Docker ne sont pas un outil de segmentation sécurité. La segmentation réseau est assurée par les VLANs et le firewall. La consolidation est faite : la liste par défaut ne contient plus que `pomeguac-net`, déclaré `external: true` par les docker-compose.

## Tags

| Tag | Description |
|-----|-------------|
| `common` | Exécute toutes les tâches du rôle |
| `networks` | Création des réseaux Docker bridge |
| `ca_bundle` | Construction du bundle CA |
| `certs` | Alias pour `ca_bundle` |
| `ghcr_login` | Connexion Docker à ghcr.io |
| `docker_prune` | Cron de purge des images Docker inutilisées |

## Utilisation

Pour les commandes CLI, voir la section [Index des playbooks](../../README.md#index-des-playbooks) du README central.
