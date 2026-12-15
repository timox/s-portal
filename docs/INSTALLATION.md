# Installation

Ce guide décrit une première installation de s-portal sur des VM vierges. Les
commandes Ansible se lancent depuis `ansible/` (c'est là que `ansible.cfg` désigne
l'inventaire).

## 1. Prérequis

| Élément | Exigence |
|---|---|
| VM cibles | Debian (ou Ubuntu), accès SSH root ou sudoer, un volume monté sur `/data` (tout le stockage persistant y vit) |
| Contrôleur Ansible | `ansible-core` récent, Python 3, `git` ; accès SSH aux cibles et HTTPS vers OpenBao |
| Keycloak | Un serveur existant et un realm dédié ; un compte admin pour `configure-keycloak.yml` |
| DNS et TLS | Un domaine (`pomeguac_domain`), des noms publics pointant vers HAProxy, un certificat wildcard ou des certificats par nom |
| Registre d'images | Les images construites par la CI de **votre** dépôt (§ 3) |

Sur le contrôleur :

```bash
pip install -r ansible/requirements.txt          # hvac (lecture d'OpenBao)
ansible-galaxy collection install -r ansible/requirements.yml
```

## 2. Copier le dépôt

Forker ou copier s-portal dans votre organisation. Le code est déployé sur les
cibles à partir de ce dépôt (`pomeguac_github_repository`), et les images sont
tirées de `ghcr.io/<pomeguac_github_owner>/pomeguac/*`.

## 3. Construire les images

Les images du projet (portail, API, agents, Guacamole, kiosques…) sont construites
par `.github/workflows/release.yml` au push d'un tag `vX.Y.Z` :

```bash
git tag v1.0.0 && git push origin v1.0.0
```

La version déployée est le **dernier tag** du checkout du contrôleur
(`pomeguac_release_version`, calculée par `git describe`) : un clone sans tag ne
peut pas déployer. Pour figer une version, surcharger cette variable dans
l'inventaire.

Si les paquets ghcr.io restent privés, les cibles doivent s'authentifier : jeton
GitHub `read:packages` rangé dans OpenBao (`secret/apps/github-ghcr`, champ
`token`), lu par `pomeguac_github_token`. Avec des paquets publics, mettre
`pomeguac_github_token: ""` dans l'inventaire.

## 4. Adapter l'inventaire

```bash
cp ansible/inventory/secrets.yml.example ansible/inventory/group_vars/all/secrets.yml
```

Puis régler au minimum ce que liste [`CONFIGURATION.md`](CONFIGURATION.md) § 1 :
hôtes, domaine, Keycloak, groupes, drapeaux des services, catalogue. Le fichier
`secrets.yml` rempli ne se versionne pas dans un dépôt public (il est ignoré par
`.gitignore`).

Vérifier le rendu sans toucher aucune VM :

```bash
cd ansible && ansible-playbook tests/render-snapshot.yml -e snapshot_dir=/tmp/rendu
```

Les fichiers produits (`haproxy.cfg`, `oauth2-proxy.cfg`, `policy-manifest.json`…)
montrent ce qui sera déployé.

## 5. Ordre de déploiement

OpenBao fournit des secrets au rendu de la configuration du cœur, et les satellites
lisent les secrets générés sur le cœur : à la première installation, chacun attend
l'autre. Le drapeau `pomeguac_openbao_bootstrap` rompt ce cycle : passé en
extra-var, il saute **explicitement** les lectures d'OpenBao (mot de passe du compte
de service Guacamole, secrets d'OIDCWarden, login ghcr.io). Il ne sert qu'aux
étapes 2 et 3, et ne s'écrit jamais dans l'inventaire.

| Étape | Commande (depuis `ansible/`) | Effet |
|---|---|---|
| 1 | `ansible-playbook provision.yml` | OS, Docker, `/data` sur le cœur et les satellites |
| 2 | `ansible-playbook deploy-core.yml -e pomeguac_openbao_bootstrap=true` | génère les secrets du cœur (`.generated_secrets`), rend son `.env`, démarre le cœur |
| 3 | `ansible-playbook satellite.yml --limit pomeguac_openbao -e pomeguac_openbao_bootstrap=true` | rend le `.env` de la VM OpenBao et démarre OpenBao, descellé par `pomeguac_openbao_unseal_key` |
| 4 | sur la VM OpenBao : `/data/pomeguac/environments/prod/openbao/bootstrap-openbao.sh` | initialise OpenBao (KV, Transit, PKI, AppRoles). Reporter les `role_id`/`secret_id` affichés dans `secrets.yml`, garder les clés de récupération hors des VM |
| 5 | écrire dans OpenBao les secrets de service ([`CONFIGURATION.md`](CONFIGURATION.md) § 4) | |
| 6 | `ansible-playbook configure-keycloak.yml -e pomeguac_keycloak_admin_password=…` | clients OIDC, scopes, mappers ; secrets clients écrits dans `secrets.yml` |
| 7 | `ansible-playbook site.yml` | cœur complet, sans le drapeau : les lectures d'OpenBao reprennent |
| 8 | `ansible-playbook satellite.yml --limit <groupe>` ou `deploy-<service>.yml` | Guacamole, navigateur confiné, privacyIDEA, services optionnels |

La liste des playbooks et de leurs tags est dans
[`ansible/PLAYBOOKS.md`](../ansible/PLAYBOOKS.md).

**Limite connue.** Le projet d'origine a été construit par étapes, sur des VM qui
existaient déjà ; cet enchaînement en est la reconstitution. Le rendu des
configurations est vérifié sans VM (§ 4), mais l'installation complète n'a pas
encore été rejouée sur des VM vierges. Tout écart constaté se corrige dans les
rôles ou l'inventaire, jamais à la main sur les VM.

## 6. Hors Ansible

| Action | Pourquoi |
|---|---|
| Déclarer chaque nom public sur le répartiteur ou le pare-feu amont | un nom non déclaré n'est pas routé jusqu'à HAProxy |
| Ouvrir les flux entre VM (cœur → satellites, satellites → syslog du cœur UDP/514, contrôleur → OpenBao 8200) | la segmentation est assurée par le réseau, pas par Docker |
| Créer les groupes dans l'annuaire (ou dans Keycloak) | `configure-keycloak.yml` ne crée aucun groupe |

## 7. Vérifier

```bash
cd ansible
ansible-playbook manage.yml --tags status        # conteneurs du cœur
ansible-playbook deploy-core.yml --check --diff  # écart entre le dépôt et la cible
```

Puis ouvrir `https://<pomeguac_portal_hostname>/` : redirection vers Keycloak,
retour sur le portail, tuiles filtrées selon les groupes de l'utilisateur.
