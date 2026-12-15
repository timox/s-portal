# pomeguac_host

Provisionne le système d'exploitation hôte : paquets apt, Docker, tuning
sysctl/limits, arborescence `/data`, et suppression optionnelle d'UFW (le
filtrage réseau est délégué à l'infrastructure).

Requiert Debian/Ubuntu.

## Variables principales

| Variable | Défaut | Description |
|----------|--------|-------------|
| `pomeguac_host_packages` | `{{ pomeguac_packages }}` | Liste des paquets apt |
| `pomeguac_host_deploy_user` | `{{ pomeguac_deploy_user }}` | Utilisateur ajouté au groupe `docker` |
| `pomeguac_host_remove_ufw` | `{{ pomeguac_remove_ufw }}` | Supprimer UFW (`true`/`false`) |
| `pomeguac_host_data_root` / `pomeguac_host_log_root` | `/data` / `/data/logs` | Racines des données et des logs |
| `pomeguac_host_base_dirs` | voir `defaults/main.yml` | Répertoires de base (`/data`, `/data/certs`, `custom-ca`, logs) |
| `pomeguac_host_services` | voir `defaults/main.yml` | Services pour lesquels un sous-répertoire `/data/<service>` est créé |
| `pomeguac_host_sysctl_params` | voir `defaults/main.yml` | Sysctl `/etc/sysctl.d/99-pomeguac.conf` |
| `pomeguac_host_limits_file` | `/etc/security/limits.d/99-pomeguac.conf` | ulimits |
| `pomeguac_host_configure_docker_daemon` | `true` | Écrire `/etc/docker/daemon.json` |
| `pomeguac_host_docker_daemon_config` | voir `defaults/main.yml` | Config Docker (data-root, log-driver, ulimits…) |

### Override inventaire (Docker log-driver)

Le défaut du rôle (`log-driver: json-file`) est écrasé par
[`inventory/group_vars/all/main.yml`](../../inventory/group_vars/all/main.yml)
(`pomeguac_host_docker_daemon_config`, `log-driver=syslog` vers
`udp://10.0.1.85:514`). La valeur y a été rapatriée depuis
`group_vars/pomeguac_satellites.yml` par le commit `37e30b40` : elle s'applique
donc à **tous** les hôtes provisionnés, cœur compris.

Subtilité : applicable au prochain run, mais nécessite **`systemctl restart docker`**
(le rôle s'en charge) puis recreate des containers (au prochain
`deploy-<service>.yml` ou via `manage.yml --tags clean,<service>`).

## Tags

| Tag | Description |
|-----|-------------|
| `provision` | Toutes les tâches |
| `packages` | apt + Docker + limits.d |
| `sysctl` | Paramètres kernel |
| `directories` | Arborescence `/data` |
| `ntp` | Synchronisation horaire (`tasks/ntp.yml`, `pomeguac_ntp_servers`) |

UFW removal est dans `provision` (pas de tag propre) ; conditionné par
`pomeguac_host_remove_ufw`.

---

## Scripts colocalisés

Outils shell pour cas exceptionnels (bootstrap hors Ansible, tuning avancé,
recovery). **Le rôle Ansible couvre 80 % du périmètre par défaut** ; les
scripts ci-dessous restent utiles pour :
- bootstrap rapide d'une VM neuve avant qu'Ansible ne soit configuré
- tuning manuel avancé non couvert par les defaults
- intervention d'urgence sans contrôleur Ansible disponible

### `prepare-system.sh`

Bootstrap rapide hors Ansible : installe Docker, paquets de base, désactive
UFW. Utilisé pour préparer une VM neuve à recevoir un déploiement Ansible
ultérieur.

```bash
ssh root@nouvelle-vm
curl -fsSL https://raw.githubusercontent.com/<owner>/s-portal/main/environments/prod/scripts/prepare-system.sh | bash
```

### `setup-data-dirs.sh`

Recrée l'arborescence `/data` (Guacamole, LinShare, certs, etc.) avec les
bons UID/GID. Utile après un wipe accidentel ou pour préparer une VM avant
Ansible.

```bash
./setup-data-dirs.sh
```

Équivalent Ansible : `ansible-playbook ansible/provision.yml --tags directories`.

### `remove-ufw.sh`

Retire UFW de la VM. Le filtrage est délégué au firewall infra (Fortinet) ;
UFW localement n'apporte rien et masque parfois des problèmes de routage.

```bash
./remove-ufw.sh
```

Équivalent Ansible : `ansible-playbook ansible/provision.yml -e pomeguac_host_remove_ufw=true`.

### `performance-tuning.sh` / `vm-optimization.sh`

Tuning avancé spécifique RDP (TCP window scaling, qdisc fq, file-max,
nr_open, bridge-nf-call). Le rôle Ansible (`tasks/sysctl.yml`) couvre la
plupart des paramètres dans `pomeguac_host_sysctl_params`, mais ces scripts
poussent plus loin (cas RDP intensif, charge réseau spécifique).

```bash
# Tuning complet
./performance-tuning.sh

# Optimisation VM Debian (sur hyperviseur)
./vm-optimization.sh
```

Variables manquantes dans le rôle Ansible si besoin (à ajouter selon usage) :
- `fs.nr_open`
- `net.core.default_qdisc = fq`

(`fs.file-max` et `net.bridge.bridge-nf-call-{ip,ip6}tables` sont désormais
dans `pomeguac_host_sysctl_params`.)

### `docker-purge.sh`

Purge totale Docker (containers, images, volumes, networks, build cache).
**DESTRUCTIF** — porte de sortie hors Ansible si la VM doit être nettoyée
de fond en comble.

```bash
./docker-purge.sh
```

Équivalent Ansible (plus doux) : `ansible-playbook ansible/manage.yml --tags prune`.

---

## Commandes CLI

```bash
ansible-playbook ansible/provision.yml -i ansible/inventory/hosts.yml
ansible-playbook ansible/provision.yml --tags sysctl
ansible-playbook ansible/provision.yml --tags packages
```

Voir [`../../PLAYBOOKS.md`](../../PLAYBOOKS.md#provisionyml).
