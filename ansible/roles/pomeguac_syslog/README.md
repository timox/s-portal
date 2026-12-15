# pomeguac_syslog

Receveur syslog centralisé du core (10.0.1.85). Concentre les logs des
satellites (.84, .86 à .90) puis relaie le tout vers Loki/Alloy distant.

**Ce rôle ne s'exécute que sur le core.** Les satellites n'ont pas besoin
de receiver — ils émettent via le log-driver Docker (cf. `pomeguac_host`).

## Architecture

```
satellites .86-.89  ──UDP/514──▶  core .85 (ce rôle)
                                       │  forward agrégé
                                       ▼
                                Loki/Alloy 10.10.0.231:514
                                       │
                                       ▼
                                  Grafana
```

Voir la section **Observabilité — architecture des logs** dans le
`CLAUDE.md` racine du repo pour le rationale complet.

## Implémentation

Le rôle pose un drop-in rsyslog `/etc/rsyslog.d/50-pomeguac-remote.conf`
(template `templates/50-pomeguac-remote.conf.j2`) qui :

1. Active les modules `imudp` + `imtcp` sur le port 514
2. Stocke localement les messages reçus dans
   `{{ pomeguac_syslog_log_dir }}/<fromhost-ip>/<programname>.log`
3. Forwarde tout le trafic reçu vers `pomeguac_syslog_remote_target`
   (Loki/Alloy distant)

Le service `rsyslog` est redémarré (`state: restarted`) via le handler
`restart rsyslog` quand le drop-in change. Le rôle pose aussi
`/etc/logrotate.d/pomeguac-syslog` (rotation des `.log` locaux) et un cron de
purge des logs orphelins qui appelle `api-v2` (`/api/logs/purge`).

> L'ancienne approche par container (`docker compose` avec
> `rsyslog/syslog_appliance_alpine`) subsiste dans `environments/prod/syslog/`
> mais **n'est plus utilisée** : le rôle configure le rsyslog natif de l'hôte.

## Variables principales

| Variable | Défaut | Description |
|----------|--------|-------------|
| `pomeguac_deploy_syslog` | `true` sur le core, `false` sur les satellites (via `group_vars/pomeguac_satellites.yml`) | Active le déploiement |
| `pomeguac_syslog_log_dir` | `/data/syslog/logs` | Répertoire de stockage local |
| `pomeguac_syslog_remote_target` | `10.10.0.231:514` | Cible UDP du relais (vide = pas de forward) |
| `pomeguac_syslog_udp_port` / `_tcp_port` | `514` / `514` | Ports d'écoute |
| `pomeguac_syslog_logrotate_rotate` | `3` | Rotations conservées (jours) |
| `pomeguac_syslog_logrotate_maxsize` | `100M` | Rotation anticipée au-delà |
| `pomeguac_syslog_purge_hour` / `_minute` | `4` / `30` | Horaire du cron de purge des logs orphelins |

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

Prérequis : `pomeguac_deploy_syslog: true` dans l'inventaire (sur le core
uniquement) et `.env` généré par `pomeguac_config`.

Pour les commandes CLI, voir la section [Index des playbooks](../../README.md#index-des-playbooks)
du README central.
