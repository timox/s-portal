# pomeguac_agent

Déploie l'agent unifié (`environments/prod/agent/agent.py`) — capteur et
actionneur d'état par nœud, jamais une autorité (cf. `CLAUDE.md`, section
Architecture). Sur le cœur, déploie aussi `api-v2`, l'agrégateur de flotte.

Un seul fichier de code, une seule image, déployée telle quelle sur les 7
nœuds (cœur + 6 satellites) — `network_mode: host` sur les satellites,
réseau `pomeguac-net` + port publié en loopback sur le cœur. Ce que peut
faire un agent (`capabilities`) est donc identique partout ; ce qu'il PEUT
déclencher ici et maintenant (`checks`) dépend uniquement des variables
d'environnement posées par le déploiement de CE nœud (`APP_PROXY`,
`BASTION_SCRIPT`...). Deux agents qui affichent des `checks` différents ne
font pas tourner deux codes différents.

`pomeguac_host_agent` (rôle voisin, service systemd) copie le **même**
`agent.py` — mécanisme de déploiement alternatif, pas une variante de code.
Écrit mais non câblé dans un playbook à ce jour.

## Endpoints ajoutés le 19/09/2026

Servis sous `/api/vms/{host}/agent/...` (le suffixe seul compte, `{host}`
est ignoré — l'agent est local à une VM) :

| Endpoint | Renvoie |
|---|---|
| `checks/hostname` | Hostname réel de l'HÔTE, via la commande `hostname` (subprocess) — pas l'API Docker. Sert à détecter le drift de nommage (VMs clonées jamais renommées). |
| `checks/dockerlabel` | `{name, project, service}` par conteneur — sert à détecter si des conteneurs ont bougé/disparu/changé de `project`. |

`properties` porte aussi désormais `project`/`service` par conteneur
(label natif `com.docker.compose.project`/`service`, posé par
`docker compose` lui-même — jamais recalculé). Une **Application** est
l'ensemble des conteneurs qui partagent le même `project` ; c'est déjà,
systématiquement, le même identifiant que l'`app_id` utilisé ailleurs
(catalogue, `access_matrix`, `haproxy_extra_backends`).

## Le relais d'API applicative (`APP_PROXY`) — deux bugs corrigés le 19/09/2026

`/api/applications/{id}/api/{subpath}` relaie vers l'API LOCALE d'une
application hébergée sur ce nœud : `api-v2` résout l'agent par
`REGISTRY.get(id)` (`pomeguac_api_v2_agents`, **clé = id d'application,
jamais un nom de VM**), l'agent résout la cible locale par
`APP_PROXY.get(id)` (`pomeguac_host_agent_app_proxy`) et construit
`target + '/' + subpath`.

**Le préfixe, s'il en faut un, est dans `target` lui-même** — l'agent n'en
rajoute plus. Avant le 19/09/2026, `target + '/api/' + subpath` était en
dur : ça fonctionnait pour Etherpad (API sous `/api/1/...`) mais cassait
silencieusement toute app sans ce préfixe — privacyIDEA (`/system/...`,
`/auth`, `/validate/...`) en 404 générique, jamais une erreur de l'agent.
Premier consommateur réel du mécanisme (écrit à l'origine pour lui), jamais
vérifié bout en bout avant cette date. Deux bugs distincts, pas un :
1. `pomeguac_api_v2_agents` n'avait de clé que pour les VMs, pas pour
   `privacyidea` elle-même.
2. Le préfixe `/api/` en dur ci-dessus.

Exemples de déclaration `pomeguac_host_agent_app_proxy` (`group_vars` de la
VM qui héberge l'app) :
```yaml
# privacyIDEA : aucun préfixe dans ses propres routes
pomeguac_host_agent_app_proxy: "privacyidea=http://127.0.0.1:8083"
# Etherpad : API sous /api/1/... -> préfixe explicite dans la déclaration
pomeguac_host_agent_app_proxy: "etherpad=http://127.0.0.1:9001/api"
```

Doc API : `environments/prod/portal/api-preparation/openapi-global.yaml`,
chemin `/api/applications/{id}/api/{subpath}`.
