# sportal_syslog

Le cœur reçoit les journaux des satellites via le pilote syslog de Docker.
Il les stocke localement et peut les relayer vers un collecteur distant.
Configurer `sportal_syslog_remote_target` dans
[l’inventaire](../../inventory/group_vars/all/main.yml) selon votre réseau.

## Implémentation

Le rôle pose un drop-in rsyslog `/etc/rsyslog.d/50-sportal-remote.conf`
(template `templates/50-sportal-remote.conf.j2`) qui :

1. Active les modules `imudp` + `imtcp` sur le port 514
2. Stocke localement les messages reçus dans
   `{{ sportal_syslog_log_dir }}/<fromhost-ip>/<programname>.log`
3. Relaie les journaux vers `sportal_syslog_remote_target` si la cible est renseignée

Le service `rsyslog` est redémarré (`state: restarted`) via le handler
`restart rsyslog` quand le drop-in change. Le rôle pose aussi
`/etc/logrotate.d/sportal-syslog` (rotation des `.log` locaux) et un cron de
purge des logs orphelins qui appelle `api-v2` (`/api/logs/purge`).

> L'ancienne approche par container (`docker compose` avec
> `rsyslog/syslog_appliance_alpine`) subsiste dans `environments/prod/syslog/`
> mais **n'est plus utilisée** : le rôle configure le rsyslog natif de l'hôte.

## Variables principales

| Variable | Défaut | Description |
|----------|--------|-------------|
| `sportal_deploy_syslog` | `true` sur le core, `false` sur les satellites (via `group_vars/sportal_satellites.yml`) | Active le déploiement |
| `sportal_syslog_log_dir` | `/data/syslog/logs` | Répertoire de stockage local |
| `sportal_syslog_remote_target` | Défini par l’inventaire | Cible UDP du relais (vide = pas de forward) |
| `sportal_syslog_udp_port` / `_tcp_port` | `514` / `514` | Ports d'écoute |
| `sportal_syslog_logrotate_rotate` | `3` | Rotations conservées (jours) |
| `sportal_syslog_logrotate_maxsize` | `100M` | Rotation anticipée au-delà |
| `sportal_syslog_purge_hour` / `_minute` | `4` / `30` | Horaire du cron de purge des logs orphelins |

## Tags

| Tag | Description |
|-----|-------------|
| `syslog` | Toutes les tâches du rôle |

## TODO retiré

L'idée d'exposer les logs via le portail admin
(`portal-api /api/syslog/<ip>/<container>?follow=1` SSE +
section *Logs satellites* dans `portal.js`) est **abandonnée** :
doublonne Grafana pour zéro bénéfice, et le streaming SSE par container
est non trivial à sécuriser sans réintroduire les bugs OIDC du portail.

## Utilisation

Prérequis : `sportal_deploy_syslog: true` dans l'inventaire (sur le core
uniquement) et `.env` généré par `sportal_config`.

Pour les commandes CLI, voir la section [Index des playbooks](../../README.md#index-des-playbooks)
du README central.
