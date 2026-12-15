# pomeguac_freeradius

Déploie **FreeRADIUS** + le plugin `privacyidea_radius` (`rlm_perl`) sur
`10.0.1.84` (colocalisé avec privacyIDEA). C'est le point RADIUS que
joignent NPS (passerelle RDS) et le Kemp ESP — protocoles sans navigateur,
là où Keycloak ne va pas. Conception :
[`docs/05-securite/MFA-RADIUS-NPS-CONCEPTION.md`](../../../environments/prod/docs/05-securite/MFA-RADIUS-NPS-CONCEPTION.md).

**Idempotent : oui.** **Atomique : oui** (un seul service, pas d'étape
d'initialisation séparée comme `pi-init` chez privacyIDEA).

## Ce que fait le rôle

1. Crée les répertoires persistants (`/data/freeradius/freeradius-privacyidea`).
2. Engendre — une fois, si absent — un secret RADIUS partagé par client
   déclaré dans `pomeguac_freeradius_clients`, gardé dans OpenBao.
3. Rend `rlm_perl.ini` (URL de privacyIDEA) et `clients.conf` (clients
   autorisés + secrets) depuis les gabarits du rôle, et le `docker-compose.yml`.
4. Démarre FreeRADIUS via `community.docker.docker_compose_v2`, en forçant
   un `recreate` si l'un des trois fichiers rendus a changé (un bind-mount de
   fichier ne fait pas relire son contenu à un conteneur déjà démarré).
5. Vérifie que le conteneur est `running`.

## Le Dockerfile — corrigé le 16/09/2026, jamais construit avant

`environments/prod/freeradius/Dockerfile` chargeait le module mais ne
l'invoquait jamais (chemin `/etc/freeradius/3.0/` inexistant dans cette
image — le vrai chemin est `/etc/freeradius/`, sans suffixe de version).
Corrigé et validé par build local + `radiusd -C` + `radtest` en debug : voir
le message du commit qui a corrigé le Dockerfile pour le détail. Le module
est maintenant réellement invoqué, et **rejette** (ne laisse jamais passer)
quand privacyIDEA est injoignable — conforme à l'invariant « pas de fallback ».

## Pourquoi FreeRADIUS parle à privacyIDEA en interne

Les deux conteneurs sont sur le même réseau Docker (`pomeguac-net`, même
nœud) : `rlm_perl.ini` pointe vers `http://privacyidea:8080/validate/check`
(nom de conteneur), pas vers le port publié sur l'hôte
(`pomeguac_privacyidea_port`, 8083) — évite un aller-retour par la pile IP de
l'hôte pour un trafic purement inter-conteneurs.

## Pourquoi le secret RADIUS n'est pas un fichier Docker secret

privacyIDEA le peut (`PI_ENCFILE=/run/secrets/enckey`, etc.) parce que son
image sait lire `*_FILE` en variable d'environnement. `clients.conf` de
FreeRADIUS n'a pas cette indirection — le secret y est écrit en clair. La
protection est la même que pour les secrets privacyIDEA : le **dossier**
(`0700` root), pas le mode du fichier (`0644`, pour que l'utilisateur non-root
du conteneur le lise à travers le montage).

## Variables

| Variable | Défaut | Description |
|---|---|---|
| `pomeguac_freeradius_image` | `ghcr.io/.../freeradius-privacyidea:{{ pomeguac_release_version }}` | Image construite par la CI, jamais `:latest` |
| `pomeguac_freeradius_data_dir` | `/data/freeradius/freeradius-privacyidea` | Racine des données persistantes |
| `pomeguac_freeradius_config_dir` | `{{ data_dir }}/config` | `rlm_perl.ini` + `clients.conf` rendus, `0700` |
| `pomeguac_freeradius_auth_port` | `1812` | Port hôte publié, UDP, authentification |
| `pomeguac_freeradius_acct_port` | `1813` | Port hôte publié, UDP, accounting |
| `pomeguac_freeradius_privacyidea_url` | `http://privacyidea:8080/validate/check` | Endpoint interrogé par `rlm_perl` (réseau Docker interne) |
| `pomeguac_freeradius_openbao_addr` | `pomeguac_openbao_api_addr` \| `https://10.0.1.84:8200` | Adresse du coffre |
| `pomeguac_freeradius_openbao_path` | `apps/freeradius` | Chemin KV du/des secret(s) RADIUS |
| `pomeguac_freeradius_clients` | 1 entrée (contrôleur, test) ; inventaire : 3 (contrôleur, NPS, Kemp ESP — `group_vars/all/main.yml`) | Liste `{name, ipaddr, secret_var, shortname?, require_message_authenticator?}` — un secret engendré par `secret_var` |
| `pomeguac_freeradius_recreate` | `auto` | `auto` \| `always`, transmis à `docker_compose_v2` hors changement de fichier rendu |
| `pomeguac_deploy_freeradius` | `false` (global) | Posé à `true` dans `deploy-freeradius.yml`, jamais dans le défaut global |

Variables héritées, non définies par ce rôle : `pomeguac_openbao_write_approle_role_id`
/ `_secret_id` (écriture, génération des secrets) et
`pomeguac_openbao_approle_role_id` / `_secret_id` (lecture, matérialisation) —
mêmes AppRoles que `pomeguac_privacyidea`.

## Ajouter un client RADIUS (NPS, Kemp ESP)

Ajouter une entrée à `pomeguac_freeradius_clients` avec un `secret_var`
distinct — le rôle engendre le secret manquant au prochain déploiement, sans
toucher aux clients existants :

```yaml
pomeguac_freeradius_clients:
  - name: controleur
    ipaddr: 10.0.1.80
    secret_var: radius_secret_test
  - name: nps
    ipaddr: <IP du serveur NPS>
    secret_var: radius_secret_nps
```

## Déploiement

```bash
ansible-playbook ansible/deploy-freeradius.yml
```

Le compose et les deux fichiers de config sont **rendus par ce rôle**, ils
n'existent pas dans le dépôt — même leçon que privacyIDEA et le défaut 16
(`KNOWN-ISSUES.md`) : un fichier à la fois versionné et rendu est écrasé par
le rsync puis re-rendu, et le conteneur recréé à chaque déploiement.

## Ce qui reste

> **Mis à jour le 24/09/2026** : les trois points ci-dessous, listés ici comme
> restant à faire, sont faits.

- **Test bout en bout contre privacyIDEA vivant** : PoC Kemp ESP + RADIUS +
  privacyIDEA validé sur OWA (commit `f773e95b`, 17/09/2026).
- **NPS en relais RADIUS** : client déclaré (commit `1fa0794a`,
  `group_vars/all/main.yml`, `pomeguac_freeradius_clients`), flux 71 dans `MATRICE-FLUX.md`.
- **Kemp ESP** : client déclaré avec `require_message_authenticator: "no"`
  (commit `8edd5312`), flux 72 dans `MATRICE-FLUX.md`.
