# Ansible — pomeguac

Automatisation Ansible du portail sécurisé. **Seul point d'entrée maintenu**
pour le déploiement et la gestion du cycle de vie.

- Pour les **principes d'architecture** : [`../README.md`](../README.md)
- Pour la **référence détaillée des playbooks** : [`PLAYBOOKS.md`](PLAYBOOKS.md)
- Pour chaque **rôle individuel** : `roles/<role>/README.md`

> Tous les playbooks se lancent depuis le contrôleur. `ansible.cfg` vit dans
> `ansible/` avec un inventaire **relatif** (`inventory = inventory/hosts.yml`) :
> lancer depuis `ansible/` (`cd ansible && ansible-playbook <pb>.yml`), ou depuis
> la racine avec `-i ansible/inventory/hosts.yml`. Les templates AWX (un par
> playbook, `CLAUDE.md` principes 0 et 8) reprennent ces mêmes playbooks.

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

| Composant | Version | Notes |
|-----------|---------|-------|
| `ansible-core` | ≥ 2.14 | |
| Python | ≥ 3.10 | sur le contrôleur |
| `ansible.posix` | ≥ 1.5.0 | `requirements.yml` |
| `community.general` | ≥ 8.0.0 | `requirements.yml` |
| `community.docker` | ≥ 3.0.0 | requis pour `docker_compose_v2` |
| SSH | — | clé privée vers les hôtes cibles |

```bash
ansible-galaxy collection install -r ansible/requirements.yml
```

---

## Configuration initiale

### 1. Secrets

`inventory/group_vars/all/secrets.yml` **existe déjà et est suivi par git** avec les
secrets réels (dépôt privé, décision assumée — cf. `CLAUDE.md`, principe 7 ;
`.gitignore` le laisse volontairement commenté). Sur un clone du dépôt, **ne pas
le recréer** : l'éditer. Le modèle `inventory/secrets.yml.example` (hors
`group_vars/`, donc jamais chargé par Ansible) ne sert qu'à une installation
entièrement nouvelle, sans historique :

```bash
# UNIQUEMENT pour un déploiement neuf, jamais sur ce dépôt : écraserait les secrets réels
cp inventory/secrets.yml.example inventory/group_vars/all/secrets.yml
```

Au minimum :

```yaml
# TLS
pomeguac_tls_cert_src_path: "/data/certs/wildcard.example.com.crt"
pomeguac_tls_key_src_path:  "/data/certs/wildcard.example.com.key"

# OIDC client secrets (récupérés dans Keycloak admin UI)
pomeguac_oidc_client_secret: "..."                # oauth2-proxy
pomeguac_oidcwarden_client_secret: "..."
```

Les secrets opérationnels (cookie, redis, db passwords, encryption keys) sont
**auto-générés** par `pomeguac_config` au premier run et persistés dans
`/data/pomeguac/environments/prod/.generated_secrets` sur le core. Les
satellites les consomment via `slurp + delegate_to` (cf. `satellite.yml`).

### 2. Variables non-sensibles

```bash
vim inventory/group_vars/all/main.yml
```

À minima :

```yaml
pomeguac_domain: votre-domaine.com
pomeguac_keycloak_issuer: "https://kc.votre-domaine.com/realms/portal"

# Activer les services optionnels
pomeguac_deploy_guacamole: true
```

### 3. Inventaire

```yaml
# inventory/hosts.yml
all:
  children:
    pomeguac:
      hosts:
        portal-core.example.lan:
          ansible_host: 192.0.2.10
          ansible_user: debian

    # Satellites — décommenter si déport activé
      hosts:
        portal-sat4.example.lan:
          ansible_host: 192.0.2.20
```

Voir [`inventory/README.md`](inventory/README.md) pour le détail des
group_vars et host_vars.

---

## Inventaire

### Méta-groupe `pomeguac_satellites`

Toutes les VMs satellites héritent des overrides de
`inventory/group_vars/pomeguac_satellites.yml` (`pomeguac_deploy_syslog: false`,
`pomeguac_is_core: false`). Le Docker `log-driver=syslog` vers le core n'y est
plus : il a été rapatrié dans `group_vars/all/main.yml` (commit `37e30b40`).
Le meta-groupe est défini dans `inventory/hosts.yml` :

```yaml
pomeguac_satellites:
  children:
    pomeguac_pingvin:
    pomeguac_oidcwarden:
    pomeguac_guacamole:
    pomeguac_openbao:
    pomeguac_bastion_guac:
    pomeguac_etherpad:
```

### Conditions pour activer un satellite

| Condition | Où elle vit réellement | Effet |
|-----------|------------------------|-------|
| IP renseignée | `hosts.yml` (groupe `pomeguac_<service>`) | Ansible sait où se connecter |

Détail par groupe : [`inventory/README.md`](inventory/README.md).

---

## Index des playbooks

Détails et options dans [`PLAYBOOKS.md`](PLAYBOOKS.md).

| Playbook | Usage |
|----------|-------|
| `site.yml` | Déploiement complet depuis zéro (core) |
| `provision.yml` | OS + Docker uniquement |
| `deploy-core.yml` | Infra + .env + HAProxy + oauth2-proxy + portal + base portail + creds-api + agent/api-v2 |
| `satellite.yml` | Provisionnement + déploiement d'une ou plusieurs VMs satellites |
| `deploy-guacamole.yml` | Guacamole autonome |
| `deploy-oidcwarden.yml` | OIDCWarden autonome |
| `deploy-syslog.yml` | Receveur syslog core (rsyslog natif) |
| `deploy-intranet-proxy.yml` | Proxy intranet sub_filter |
| `deploy-guacamole-logout-redirect-ext.yml` | Extension JAR logout-redirect |
| `deploy-guacamole-filetransfer-ext.yml` | Extension JAR Secure File Transfer (sas scanné) |
| `deploy-guacamole-drive-scan.yml` | Sas antivirus du drive Guacamole (`.86`) |
| `deploy-guac-agent.yml` | Agent des drives RDP sur la VM Guacamole (`.86`) |
| `deploy-fileshare.yml` | Partage Samba du drive (serveur `.86`, montage CIFS sur `.90`) |
| `deploy-bastion.yml` | Navigateur confiné : spawner kiosk (`pomeguac_bastion`) |
| `deploy-bastion-guac.yml` | Guacamole dédié au navigateur confiné (`.90`, contexte `/ephnav`) |
| `deploy-host-agents.yml` | Agent unifié (conteneur `pomeguac_agent`) sur tous les satellites |
| `deploy-openbao.yml` | OpenBao autonome (`.84`) |
| `deploy-privacyidea.yml` | privacyIDEA autonome (`.84`) |
| `deploy-freeradius.yml` | FreeRADIUS + plugin privacyIDEA (`.84`) |
| `deploy-pingvin.yml` | Pingvin Share autonome (`.87`) |
| `deploy-etherpad.yml` | Etherpad autonome (groupe `pomeguac_etherpad`) |
| `deploy-antibot.yml` | Anti-bot (cœur, interne à `pomeguac-net`, sans route HAProxy) |
| `deploy.yml` | Alias de `deploy-core.yml` (compatibilité anciens templates AWX) |
| `verify-haproxy-dataplane.yml` | Pilote Data Plane API : vérification locale sur le contrôleur, ne touche aucune VM |
| `configure-keycloak.yml` | Realm + clients OIDC Keycloak via API |
| `backup.yml` | Crons de sauvegarde sur la VM cible |
| `manage.yml` | Lifecycle (stop/restart/destroy/info/status/logs/prune) |

---

## Index des rôles

Les 40 rôles du dépôt, par domaine. `pomeguac_portal_api` a été retiré de cet
index (le rôle n'existe plus sur le disque — absorbé par `pomeguac_credentials_api`,
cf. `CLAUDE.md` § « portal-api absorbé »).

**Cœur** (`10.0.1.85`, déployés par `deploy-core.yml`) :

| Rôle | Doc | Fonction |
|------|-----|----------|
| `pomeguac_host` | [README](roles/pomeguac_host/README.md) | Provisionnement OS, paquets, Docker, sysctl, ulimits, `/data` |
| `pomeguac_certs` | [README](roles/pomeguac_certs/README.md) | Déploiement cert TLS wildcard + CA custom |
| `pomeguac_common` | [README](roles/pomeguac_common/README.md) | Réseau Docker `pomeguac-net`, CA bundle |
| `pomeguac_config` | [README](roles/pomeguac_config/README.md) | Checkout git, génération `.env`, secrets auto-générés |
| `pomeguac_haproxy` | [README](roles/pomeguac_haproxy/README.md) | Reverse proxy TLS + Lua auth-request |
| `pomeguac_oauth2_proxy` | [README](roles/pomeguac_oauth2_proxy/README.md) | Auth OIDC + Redis session storage |
| `pomeguac_portal_db` | [README](roles/pomeguac_portal_db/README.md) | Base Postgres dédiée au portail (`pomeguac-postgres`), découplée de la base Guacamole |
| `pomeguac_credentials_api` | [README](roles/pomeguac_credentials_api/README.md) | API credentials RDP chiffrés, catalogue, connexions — a absorbé `portal-api` |
| `pomeguac_agent` | [README](roles/pomeguac_agent/README.md) | Agent unifié (même image sur toutes les VMs) + agrégateur `api-v2` (cœur seul) |

**Guacamole et ses extensions :**

| Rôle | Doc | Fonction |
|------|-----|----------|
| `pomeguac_guacamole` | [README](roles/pomeguac_guacamole/README.md) | Bastion RDP/SSH/VNC + scripts mgmt |
| `pomeguac_guacamole_drive_scan` | [README](roles/pomeguac_guacamole_drive_scan/README.md) | Sas antivirus temps réel du drive Guacamole (`.86`) |
| `pomeguac_guacamole_filetransfer_ext` | [README](roles/pomeguac_guacamole_filetransfer_ext/README.md) | Extension Secure File Transfer |
| `pomeguac_guacamole_logout_redirect_ext` | [README](roles/pomeguac_guacamole_logout_redirect_ext/README.md) | Extension redirect logout vers portail |
| `pomeguac_guac_agent` | [README](roles/pomeguac_guac_agent/README.md) | Service HTTP léger (`.86`, port 9098) : introspection/purge des drives RDP |

**Navigateur confiné (bastion) :**

| Rôle | Doc | Fonction |
|------|-----|----------|
| `pomeguac_bastion` | [README](roles/pomeguac_bastion/README.md) | Conteneurs xrdp jetables, créés/détruits par session |
| `pomeguac_bastion_guac` | [README](roles/pomeguac_bastion_guac/README.md) | Stack Guacamole allégée dédiée au nœud bastion (`.90`, json-auth, `/ephnav`) |
| `pomeguac_host_agent` | [README](roles/pomeguac_host_agent/README.md) | **Rôle mort** : agent host en service systemd, remplacé par le conteneur `pomeguac_agent` (commit `92cd6859`, 09/07/2026) ; aucun playbook ne l'inclut, suppression proposée |

**Applications optionnelles (satellites) :**

| Rôle | Doc | Fonction |
|------|-----|----------|
| `pomeguac_oidcwarden` | [README](roles/pomeguac_oidcwarden/README.md) | Coffre-fort OIDCWarden |
| `pomeguac_etherpad` | [README](roles/pomeguac_etherpad/README.md) | Édition collaborative de texte (OIDC natif) |
| `pomeguac_fileshare` | [README](roles/pomeguac_fileshare/README.md) | Rôle serveur/client Samba selon la VM |
| `pomeguac_openbao` | [README](roles/pomeguac_openbao/README.md) | Coffre secrets/PKI, VM dédiée `.84` |
| `pomeguac_privacyidea` | [README](roles/pomeguac_privacyidea/README.md) | Serveur de seconds facteurs (TOTP via RADIUS), co-localisé OpenBao `.84` |
| `pomeguac_freeradius` | [README](roles/pomeguac_freeradius/README.md) | FreeRADIUS + plugin privacyIDEA, `.84` |
| `pomeguac_intranet_proxy` | [README](roles/pomeguac_intranet_proxy/README.md) | Proxysites OpenResty (intranet **désactivé**, PharmSap et CRPlus actifs) |

**Infrastructure et exploitation :**

| Rôle | Doc | Fonction |
|------|-----|----------|
| `pomeguac_syslog` | [README](roles/pomeguac_syslog/README.md) | Receveur syslog natif (core only) |
| `pomeguac_keycloak` | [README](roles/pomeguac_keycloak/README.md) | IdP local + scripts backup/restore |
| `pomeguac_backup` | [README](roles/pomeguac_backup/README.md) | Crons sauvegarde + scripts par service |
| `pomeguac_manage` | [README](roles/pomeguac_manage/README.md) | Lifecycle services (stop/restart/destroy/info/…) |
| `pomeguac_docker_app` | [README](roles/pomeguac_docker_app/README.md) | Helper générique `docker_compose_v2` — **non appelé** : inclus par aucun rôle ni playbook (`grep -rn pomeguac_docker_app ansible/*.yml ansible/roles/*/tasks` vide) |

Aucun rôle ne déclare de dépendance meta — chaque playbook liste explicitement
ce qu'il consomme. `dependencies: []` est explicite dans la plupart des
`meta/main.yml` ; il est simplement absent dans `pomeguac_common`,
`pomeguac_pingvin`, `pomeguac_oidcwarden`,
`pomeguac_openbao`, `pomeguac_syslog`, et ces quatre rôles
n'ont pas de `meta/main.yml` : `pomeguac_backup`, `pomeguac_certs`,
`pomeguac_config`, `pomeguac_host`.

---

## Opérations courantes

Depuis `ansible/` (l'inventaire d'`ansible.cfg` est relatif) ; depuis la racine,
ajouter `-i ansible/inventory/hosts.yml`.

```bash
cd ansible

# Déploiement complet depuis zéro (cœur)
ansible-playbook site.yml

# Dry-run
ansible-playbook site.yml --check --diff

# Déployer/redéployer un service (chacun re-rend le .env via pomeguac_config)
ansible-playbook deploy-guacamole.yml
ansible-playbook deploy-oidcwarden.yml

# Satellite spécifique
ansible-playbook satellite.yml --limit portal-sat1.example.lan

# Lifecycle — manage.yml vise `hosts: pomeguac` (le CŒUR seulement) ;
# --limit ne peut pas élargir la cible. Valable pour les stacks du cœur :
ansible-playbook manage.yml --tags "restart,haproxy"
ansible-playbook manage.yml --tags "logs,credentials_api"
ansible-playbook manage.yml --tags "restart,intranet_proxy"
ansible-playbook manage.yml --tags "destroy_all"        # ⚠ reset complet du cœur

# Pour un service SATELLITE (guacamole, oidcwarden, openbao, pingvin…) :
# rejouer son playbook, ou docker sur la VM
ansible-playbook deploy-guacamole.yml
ssh root@10.0.1.86 'cd /data/pomeguac/environments/prod/guacamole && docker compose restart'

# Info / état (cœur)
ansible-playbook manage.yml --tags info
ansible-playbook manage.yml --tags status
ansible-playbook manage.yml --tags prune
```

Pour la liste complète des tags et exemples de composition, voir
[`PLAYBOOKS.md`](PLAYBOOKS.md).

---

## Scripts utilitaires

Les scripts shell vivent dans `ansible/scripts/<catégorie>/` (index :
[`scripts/README.md`](scripts/README.md)) ; `environments/prod/scripts/` et
`environments/prod/<service>/scripts/` en sont pour l'essentiel des liens
symboliques, plus quelques scripts propres (`backup-portal-db.sh`,
`purge-recordings.sh`…), listés dans
[`environments/prod/scripts/README.md`](../environments/prod/scripts/README.md).
