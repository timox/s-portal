# Ansible — s-portal

Automatisation Ansible du portail sécurisé. **Seul point d'entrée maintenu**
pour le déploiement et la gestion du cycle de vie.

- Pour les **principes d'architecture** : [`../README.md`](../README.md)
- Pour la **référence détaillée des playbooks** : [`PLAYBOOKS.md`](PLAYBOOKS.md)
- Pour chaque **rôle individuel** : `roles/<role>/README.md`

Pour une première installation, suivre [le guide d’installation](../docs/INSTALLATION.md).
Il précise l’ordre de construction des images, d’amorçage d’OpenBao et de
déploiement des services. Lancer les playbooks depuis le répertoire `ansible/`
du contrôleur pour utiliser [ansible.cfg](ansible.cfg) et son inventaire relatif.

---

## Sommaire

- [Prérequis](#prérequis)
- [Configuration initiale](#configuration-initiale)
- [Inventaire](#inventaire)
- [Index des playbooks](#index-des-playbooks)
- [Index des rôles](#index-des-rôles)
- [Opérations courantes](#opérations-courantes)

---

## Prérequis

Sur le contrôleur, installer Git, Python 3 et Ansible Core. Prévoir un accès
SSH aux cibles et HTTPS à OpenBao. Installer les dépendances Python et
les collections Ansible depuis la racine du dépôt.

```bash
python3 -m pip install -r ansible/requirements.txt
ansible-galaxy collection install -r ansible/requirements.yml
```

Les versions minimales des dépendances sont définies dans
[requirements.txt](requirements.txt) et [requirements.yml](requirements.yml).

---

## Configuration initiale

L’inventaire fourni est un exemple. Adapter les hôtes, le domaine, Keycloak,
les groupes, le registre d’images et le catalogue selon le
[guide de configuration](../docs/CONFIGURATION.md).

### Secrets

Seul le modèle [secrets.yml.example](inventory/secrets.yml.example) est fourni.
Le fichier local `inventory/group_vars/all/secrets.yml` est ignoré par Git.
Suivre les [instructions de l’inventaire](inventory/README.md#démarrer) pour
le créer sans écraser un fichier existant. Ne jamais publier les secrets réels.

Certains secrets sont générés sur le cœur dans `.generated_secrets`.
D’autres sont lus dans OpenBao, selon les rôles. Respecter la séquence
d’amorçage du guide d’installation avant de lancer `site.yml`.

## Inventaire

Dans [hosts.yml](inventory/hosts.yml), le groupe `sportal` désigne le cœur.
Les groupes de services satellites héritent des paramètres communs de
[sportal_satellites](inventory/group_vars/sportal_satellites.yml).
Voici un extrait minimal pour un cœur et une VM Guacamole.

```yaml
all:
  children:
    sportal:
      hosts:
        portal-core.example.lan:
          ansible_host: 192.0.2.10
    sportal_satellites:
      children:
        sportal_guacamole:
    sportal_guacamole:
      hosts:
        portal-sat1.example.lan:
          ansible_host: 192.0.2.20
```

Dans [group_vars/all/main.yml](inventory/group_vars/all/main.yml), adapter
les drapeaux `sportal_deploy_<service>` et les adresses des services.
Les adresses et noms d’hôtes des README de rôles illustrent une topologie
possible. L’inventaire de votre site détermine les cibles réelles.

---

## Index des playbooks

Détails et options dans [`PLAYBOOKS.md`](PLAYBOOKS.md).

| Playbook | Usage |
|----------|-------|
| `site.yml` | Déploiement du cœur après amorçage |
| `provision.yml` | OS + Docker uniquement |
| `deploy-core.yml` | Infra + .env + HAProxy + oauth2-proxy + portal + base portail + creds-api + agent/api-v2 |
| `satellite.yml` | Provisionnement + déploiement d'une ou plusieurs VMs satellites |
| `deploy-guacamole.yml` | Guacamole autonome |
| `deploy-oidcwarden.yml` | OIDCWarden autonome |
| `deploy-syslog.yml` | Receveur syslog core (rsyslog natif) |
| `deploy-intranet-proxy.yml` | Proxy intranet sub_filter |
| `deploy-guacamole-logout-redirect-ext.yml` | Extension JAR logout-redirect |
| `deploy-guacamole-filetransfer-ext.yml` | Extension JAR Secure File Transfer (sas scanné) |
| `deploy-guacamole-drive-scan.yml` | Sas antivirus du drive Guacamole |
| `deploy-guac-agent.yml` | Agent des drives RDP sur la VM Guacamole |
| `deploy-fileshare.yml` | Partage Samba du drive (serveur et montage CIFS) |
| `deploy-bastion.yml` | Navigateur confiné : spawner kiosk (`sportal_bastion`) |
| `deploy-bastion-guac.yml` | Guacamole dédié au navigateur confiné (contexte `/ephnav`) |
| `deploy-host-agents.yml` | Agent unifié (conteneur `sportal_agent`) sur tous les satellites |
| `deploy-openbao.yml` | OpenBao autonome |
| `deploy-privacyidea.yml` | privacyIDEA autonome |
| `deploy-freeradius.yml` | FreeRADIUS + plugin privacyIDEA |
| `deploy-pingvin.yml` | Pingvin Share autonome |
| `deploy-etherpad.yml` | Etherpad autonome (groupe `sportal_etherpad`) |
| `deploy-antibot.yml` | Anti-bot (cœur, interne à `sportal-net`, sans route HAProxy) |
| `deploy.yml` | Alias de `deploy-core.yml` (compatibilité anciens templates AWX) |
| `verify-haproxy-dataplane.yml` | Pilote Data Plane API : vérification locale sur le contrôleur, ne touche aucune VM |
| `configure-keycloak.yml` | Realm + clients OIDC Keycloak via API |
| `backup.yml` | Crons de sauvegarde sur la VM cible |
| `manage.yml` | Lifecycle (stop/restart/destroy/info/status/logs/prune) |

---

## Index des rôles

Les principaux rôles sont regroupés ci-dessous par domaine.
Voir le [répertoire des rôles](roles/) pour la liste complète.

**Cœur** (`deploy-core.yml`)

| Rôle | Doc | Fonction |
|------|-----|----------|
| `sportal_host` | [README](roles/sportal_host/README.md) | Provisionnement OS, paquets, Docker, sysctl, ulimits, `/data` |
| `sportal_certs` | [README](roles/sportal_certs/README.md) | Déploiement cert TLS wildcard + CA custom |
| `sportal_common` | [README](roles/sportal_common/README.md) | Réseau Docker `sportal-net`, CA bundle |
| `sportal_config` | [README](roles/sportal_config/README.md) | Checkout git, génération `.env`, secrets auto-générés |
| `sportal_haproxy` | [README](roles/sportal_haproxy/README.md) | Reverse proxy TLS + Lua auth-request |
| `sportal_oauth2_proxy` | [README](roles/sportal_oauth2_proxy/README.md) | Auth OIDC + Redis session storage |
| `sportal_portal_db` | [README](roles/sportal_portal_db/README.md) | Base Postgres dédiée au portail (`sportal-postgres`), découplée de la base Guacamole |
| `sportal_credentials_api` | [README](roles/sportal_credentials_api/README.md) | API credentials RDP chiffrés, catalogue, connexions |
| `sportal_agent` | [README](roles/sportal_agent/README.md) | Agent unifié (même image sur toutes les VMs) + agrégateur `api-v2` (cœur seul) |

**Guacamole et ses extensions :**

| Rôle | Doc | Fonction |
|------|-----|----------|
| `sportal_guacamole` | [README](roles/sportal_guacamole/README.md) | Bastion RDP/SSH/VNC + scripts mgmt |
| `sportal_guacamole_drive_scan` | [README](roles/sportal_guacamole_drive_scan/README.md) | Sas antivirus temps réel du drive Guacamole |
| `sportal_guacamole_filetransfer_ext` | [README](roles/sportal_guacamole_filetransfer_ext/README.md) | Extension Secure File Transfer |
| `sportal_guacamole_logout_redirect_ext` | [README](roles/sportal_guacamole_logout_redirect_ext/README.md) | Extension redirect logout vers portail |
| `sportal_guac_agent` | [README](roles/sportal_guac_agent/README.md) | Service HTTP léger (port 9098) : introspection/purge des drives RDP |

**Navigateur confiné (bastion) :**

| Rôle | Doc | Fonction |
|------|-----|----------|
| `sportal_bastion` | [README](roles/sportal_bastion/README.md) | Conteneurs xrdp jetables, créés/détruits par session |
| `sportal_bastion_guac` | [README](roles/sportal_bastion_guac/README.md) | Stack Guacamole allégée dédiée au nœud bastion (json-auth, `/ephnav`) |

**Applications optionnelles (satellites) :**

| Rôle | Doc | Fonction |
|------|-----|----------|
| `sportal_oidcwarden` | [README](roles/sportal_oidcwarden/README.md) | Coffre-fort OIDCWarden |
| `sportal_etherpad` | [README](roles/sportal_etherpad/README.md) | Édition collaborative de texte (OIDC natif) |
| `sportal_fileshare` | [README](roles/sportal_fileshare/README.md) | Rôle serveur/client Samba selon la VM |
| `sportal_openbao` | [README](roles/sportal_openbao/README.md) | Coffre secrets/PKI |
| `sportal_privacyidea` | [README](roles/sportal_privacyidea/README.md) | Serveur de seconds facteurs (TOTP via RADIUS) |
| `sportal_freeradius` | [README](roles/sportal_freeradius/README.md) | FreeRADIUS + plugin privacyIDEA |
| `sportal_intranet_proxy` | [README](roles/sportal_intranet_proxy/README.md) | Proxysites OpenResty (intranet, App1 et App2, désactivés par défaut) |

**Infrastructure et exploitation :**

| Rôle | Doc | Fonction |
|------|-----|----------|
| `sportal_syslog` | [README](roles/sportal_syslog/README.md) | Receveur syslog natif (core only) |
| `sportal_keycloak` | [README](roles/sportal_keycloak/README.md) | IdP local + scripts backup/restore |
| `sportal_backup` | [README](roles/sportal_backup/README.md) | Crons sauvegarde + scripts par service |
| `sportal_manage` | [README](roles/sportal_manage/README.md) | Lifecycle services (stop/restart/destroy/info/…) |
| `sportal_docker_app` | [README](roles/sportal_docker_app/README.md) | Helper générique `docker_compose_v2` — **non appelé** : inclus par aucun rôle ni playbook (`grep -rn sportal_docker_app ansible/*.yml ansible/roles/*/tasks` vide) |

---

## Opérations courantes

Depuis la racine du dépôt, vérifier le rendu sur le contrôleur sans contacter
les VM. Conserver les fichiers produits hors du dépôt.

```bash
cd ansible
rendu=$(mktemp -d) && ansible-playbook tests/render-snapshot.yml -e "snapshot_dir=$rendu"
```

Après amorçage, choisir le playbook correspondant à l’opération souhaitée
depuis `ansible/`. Vérifier les cibles dans l’inventaire avant exécution.

| Opération | Commande |
|---|---|
| Déployer le cœur | `ansible-playbook site.yml` |
| Déployer Guacamole | `ansible-playbook deploy-guacamole.yml` |
| Déployer OIDCWarden | `ansible-playbook deploy-oidcwarden.yml` |
| Consulter l’état du cœur | `ansible-playbook manage.yml --tags status` |

`manage.yml` cible le groupe `sportal`. Pour un satellite, utiliser le
playbook du service. Voir [PLAYBOOKS.md](PLAYBOOKS.md) pour les options.

---

## Scripts utilitaires

Les scripts shell vivent dans `ansible/scripts/<catégorie>/` (index :
[`scripts/README.md`](scripts/README.md)) ; `environments/prod/scripts/` et
`environments/prod/<service>/scripts/` en sont pour l'essentiel des liens
symboliques, plus quelques scripts propres (`backup-portal-db.sh`,
`purge-recordings.sh`…), listés dans
[`environments/prod/scripts/README.md`](../environments/prod/scripts/README.md).
