# pomeguac_guac_agent — API de gestion des drives RDP Guacamole

Déploie, sur la VM Guacamole (10.0.1.86), un **service HTTP léger** (port 9098,
systemd) pour l'introspection et la purge des drives RDP (/data/guacamole/drive).

Utilisé par `credentials-api` pour lister les drives (taille, count fichiers, mtime)
et déclencher des purges sélectives (par drive ou globale).

## Architecture

```
credentials-api (.85:5000)  --GET/POST http://10.0.1.86:9098/drives* (token auth)-->  guac-agent
                                                                                              |
                                                                    (/data/guacamole/drive)  |
                                                                    listage + purge contenu
```

`credentials-api` communique en HTTP avec authentification par header
`X-Guac-Agent-Token` (token fort stocké en mode 0600). Aucun accès direct au
filesystem — tout passe par l'API.

## Endpoints HTTP (token requis sauf `/healthz`)

| Méthode | Endpoint | Accès | Description |
|---|---|---|---|
| **GET** | `/healthz` | ✓ public | Health check — `{"status":"ok"}` (200) |
| **GET** | `/drives` | ✗ auth | Liste drives — `{"drives":[{name,size_bytes,file_count,mtime}],"total_bytes":...}` |
| **POST** | `/drives/purge` | ✗ auth | Purge drives — body `{"all":true}` ou `{"names":["drive1","drive2"]}` |
| **GET** | `/drives/<user>/files` | ✗ auth | Liste récursive des fichiers du drive (`path`, `name`, `size_bytes`, `mtime`) |
| **GET** | `/drives/<user>/file?path=` | ✗ auth | Téléchargement d'un fichier du drive |
| **DELETE** | `/drives/<user>/file?path=` | ✗ auth | Suppression d'un fichier du drive |
| **POST** | `/drives/<user>/scan` | ✗ auth | Scan antivirus à la demande (`clamdscan` via `docker exec` dans le conteneur scanner) |
| **POST** | `/drives/<user>/upload` | ✗ auth | Dépôt d'un fichier via le sas |
| **POST** | `/drives/<user>/provision` | ✗ auth | Création idempotente du dossier drive de l'utilisateur |

**Authentification** : header `X-Guac-Agent-Token` obligatoire pour tous les
endpoints sauf `/healthz`. Retour **401** si manquant/invalide.

### Exemple — lister les drives

```bash
TOK=$(cat /data/guacamole/guac-agent.token)
curl -s -H "X-Guac-Agent-Token: $TOK" http://127.0.0.1:9098/drives

# Réponse
{
  "drives": [
    {"name": "admin-infra", "size_bytes": 524288, "file_count": 12, "mtime": 1718571000},
    {"name": "user-std", "size_bytes": 1048576, "file_count": 5, "mtime": 1718570000}
  ],
  "total_bytes": 1572864
}
```

### Exemple — purger le contenu d'une drive

```bash
TOK=$(cat /data/guacamole/guac-agent.token)
curl -s -X POST -H "X-Guac-Agent-Token: $TOK" \
  -H "Content-Type: application/json" \
  -d '{"names":["admin-infra"]}' \
  http://127.0.0.1:9098/drives/purge

# Réponse
{"purged": ["admin-infra"], "errors": []}
```

### Exemple — purger TOUTES les drives

```bash
curl -s -X POST -H "X-Guac-Agent-Token: $TOK" \
  -H "Content-Type: application/json" \
  -d '{"all":true}' \
  http://127.0.0.1:9098/drives/purge
```

## Sécurité

- **Validation stricte des chemins** : regex `^[A-Za-z0-9._@-]+$` sur les noms.
- **Rejection des traversals** : `.` et `..` rejetés ; `os.path.realpath()` pour
  vérifier la containment dans `/data/guacamole/drive`.
- **Token fort** : 64 hex (256 bits) stocké mode 0600 (`guac-agent.token`),
  généré une seule fois en secrets.yml (inventaire).
- **Une seule exécution de commande** : le scan à la demande lance `clamdscan`
  par `subprocess.run(["docker", "exec", ...])` dans le conteneur scanner ;
  le reste est du code Python stdlib (`os`, `shutil`, `pathlib`).
- **Purge du CONTENU** : les dossiers visés ne sont pas supprimés, juste
  vidés (préserve la structure).

## Variables (defaults)

| Variable | Défaut | Description |
|---|---|---|
| `pomeguac_deploy_guac_agent` | `false` (inventaire : `true` dans `group_vars/all/main.yml`, rôle appliqué au seul groupe `pomeguac_guacamole`) | flag d'activation |
| `pomeguac_guac_agent_port` | `9098` | port HTTP |
| `pomeguac_guac_agent_listen_addr` | `0.0.0.0` | bind address |
| `pomeguac_guac_agent_drive_path` | `/data/guacamole/drive` | chemin des drives |
| `pomeguac_guac_agent_script_path` | `/data/guacamole/guac-agent.py` | script Python |
| `pomeguac_guac_agent_token_file` | `/data/guacamole/guac-agent.token` | fichier token (mode 0600) |
| `pomeguac_guac_agent_log_dir` | `/var/log/guacamole` | logs |
| `pomeguac_guac_agent_url` | `http://10.0.1.86:9098` | URL publique (credentials-api) |
| `pomeguac_guac_agent_token` | (secrets.yml) | token fort (inventaire) |

## Déploiement

```bash
# pomeguac_deploy_guac_agent: true déjà posé dans group_vars/all/main.yml
ansible-playbook ansible/deploy-guac-agent.yml

# Ou dans le run satellite complet :
ansible-playbook ansible/satellite.yml --limit pomeguac_guacamole --tags guac-agent
```

## Exploitation

```bash
# Vérifier le service
systemctl status guac-agent
journalctl -u guac-agent -n 30

# Test health check (public)
curl http://127.0.0.1:9098/healthz

# Test lister drives (requiert token)
TOK=$(cat /data/guacamole/guac-agent.token)
curl -H "X-Guac-Agent-Token: $TOK" http://127.0.0.1:9098/drives

# Voir le script
cat /data/guacamole/guac-agent.py

# Token
cat /data/guacamole/guac-agent.token  (mode 0600, root only)
```

## Intégration à credentials-api

**Variables d'environnement** (générées par `pomeguac_config`) :
- `GUAC_AGENT_URL` : URL de l'agent (defaut `http://10.0.1.86:9098`)
- `GUAC_AGENT_TOKEN` : token d'auth (depuis secrets.yml)

**Consommation** : credentials-api l'utilise pour explorer les drives
après upload RDP, trier par taille/âge, et déclencher des purges
automatiques ou manuelles.

## Notes de sécurité

- `GET /drives` ne retourne que des agrégats par drive (count + size) ; en
  revanche `GET /drives/<user>/files` liste récursivement les noms de fichiers
  d'un drive (vue utilisateur, scopée par credentials-api au username appelant).
- Token changé via re-génération secrets.yml + redeploy (un seul endroit).
- Firewall (Kemp/iptables) doit restreindre `.85` ↔ `.86:9098`.
