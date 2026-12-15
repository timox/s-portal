# oauth2-proxy

Passerelle d'authentification OIDC du portail. Elle authentifie auprès de
Keycloak, tient la session (dans Redis) et répond aux sous-requêtes
d'authentification de HAProxy en injectant `X-Forwarded-User`,
`X-Forwarded-Email` et `X-Forwarded-Groups`.

## Déploiement

Par Ansible, jamais à la main :

```bash
ansible-playbook ansible/deploy-core.yml --tags oauth2_proxy
```

Le rôle `ansible/roles/pomeguac_oauth2_proxy/` rend la configuration depuis
`templates/oauth2-proxy.cfg.j2` et déploie la stack (oauth2-proxy + Redis).
Les valeurs viennent de l'inventaire (`pomeguac_oauth2_*`).

## Ce dossier

Il est synchronisé depuis le contrôleur par `pomeguac_config` : les fichiers
présents sur la VM sont des **rendus**, ils ne s'éditent pas sur place — la
modification serait perdue au déploiement suivant.

| Fichier | Description |
|---|---|
| `docker-compose.yml` | Stack Docker (oauth2-proxy + Redis) |

## Exploitation

```bash
docker logs oauth2-proxy --tail 100 -f
curl http://localhost:4180/ping             # sonde de vie
curl http://localhost:9090/metrics          # métriques
```
