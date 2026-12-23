# s-portal

Portail d'accès sécurisé, réutilisable : authentification centralisée (OIDC),
bastion d'administration, navigateur confiné et publication d'applications
internes, déployés par Ansible.

s-portal est la version générique d'un portail en production. Le code, les rôles
et les gabarits sont repris tels quels ; tout ce qui était propre au site d'origine
(domaines, adresses, noms de machines, groupes, applications métier) est passé dans
un **inventaire d'exemple** à adapter.

## Ce que fait le portail

| Brique | Rôle | Sans elle |
|---|---|---|
| HAProxy | Reverse proxy TLS, routage par nom d'hôte et par chemin, contrôle d'accès par groupe | rien n'est joignable |
| oauth2-proxy | Authentification OIDC de chaque requête (auth-request Lua depuis HAProxy) | pas d'authentification |
| Keycloak (externe) | Fournisseur d'identité OIDC, groupes (fédération AD/LDAP possible) | pas d'identité |
| `credentials-api` | API du portail : catalogue, identifiants, connexions Guacamole, sessions, navigateur confiné | pas de portail |
| `api-v2` + agents | État de la flotte remonté par un agent par nœud, agrégé sur le cœur | pas d'observabilité |
| `portal-web` | Interface (React sans bundler, servie par nginx) | pas d'interface |
| OpenBao | Secrets : identifiants des utilisateurs, secrets de configuration, PKI interne | pas de secrets |
| Guacamole | Bastion RDP/SSH/VNC | pas de bastion |
| Navigateur confiné | Application interne ouverte dans un conteneur jetable ; l'utilisateur ne reçoit que des pixels | pas d'accès confiné |

Services optionnels, activés par drapeau : privacyIDEA + FreeRADIUS (seconds
facteurs), OIDCWarden (mots de passe), Pingvin Share, Etherpad, Docs et Fichiers
(La Suite numérique), Filestash, Euro-Office, anti-bot.

Trois modes de publication d'une application, portés par le champ `category` du
catalogue :

| Mode | `category` | Le portail… |
|---|---|---|
| Lien simple | *(aucune)* | affiche une tuile ; l'application est jointe directement |
| Navigateur confiné | `bastion` | ouvre l'application dans un conteneur jetable, sans l'exposer |
| Proxifié | `proxysite` | sert l'application sous un sous-chemin, avec réécriture d'URL |

## Architecture

```
Navigateur ─▶ (répartiteur amont) ─▶ HAProxy ─auth-request─▶ oauth2-proxy ─▶ Keycloak
                                       │
                                       ├─▶ portal-web, credentials-api, api-v2      (cœur)
                                       ├─▶ Guacamole, navigateur confiné            (satellites)
                                       └─▶ OpenBao, privacyIDEA, services optionnels (satellites)
```

Un **cœur** et des **satellites**, tous sur Debian avec Docker. Tout peut tenir sur
une seule machine pour un essai ; la séparation en VM suit la segmentation réseau.

## Démarrer

1. Lire [`docs/INSTALLATION.md`](docs/INSTALLATION.md) : prérequis, images, ordre de déploiement.
2. Adapter l'inventaire : [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md).
3. Déployer depuis `ansible/` : `ansible-playbook site.yml`, puis un
   `deploy-<service>.yml` par service.

## Arborescence

| Chemin | Contenu |
|---|---|
| `ansible/` | Playbooks (un par responsabilité), rôles `sportal_*`, inventaire d'exemple ([`ansible/README.md`](ansible/README.md), [`ansible/PLAYBOOKS.md`](ansible/PLAYBOOKS.md)) |
| `environments/prod/` | Code et `docker-compose.yml` de chaque service, synchronisés sur les cibles par Ansible |
| `contributions/` | Extensions Guacamole (transfert de fichiers, redirection de déconnexion) |
| `monitoring/` | Gabarits Zabbix |
| `.github/workflows/` | Construction et publication des images (`release.yml`), validations |

Les rôles, les groupes et les variables Ansible du projet utilisent le préfixe
`sportal_`. Les images sont publiées sous `ghcr.io/<propriétaire>/sportal/`.

Pour adapter une installation existante, mettre à jour l’inventaire et les
variables de CI, puis vérifier les chemins des volumes persistants et les
noms de base et d’utilisateur PostgreSQL avant tout redéploiement. Le changement
de préfixe ne déplace aucune donnée.

**Avant de migrer une installation existante**, sauvegarder la base et prévoir
la migration des tables vers les noms `sportal_*`. Le sel de dérivation de la
clé de chiffrement a également changé. Même avec la même valeur de
`ENCRYPTION_KEY`, l’API ne pourra pas déchiffrer les anciens identifiants
sans migration ou nouvelle saisie.

Les noms de groupes et d'applications fournis par défaut ont eux aussi changé :

| Élément | Avant de redéployer une installation existante |
|---|---|
| Groupes `example-*` | déclarer les vrais noms de l'annuaire dans `sportal_groups` ; comparaison exacte, casse comprise |
| Sites proxifiés `app1` et `app2` | reprendre `sportal_app1_*`, `sportal_app2_*` et leurs préfixes de chemin |
| Rôles de portail à périmètre | reprendre les clés de `sportal_groups` et les `id` de `sportal_portal_roles` |
| Clé d'API DNS | copier le secret vers `secret/apps/dns-provider` dans OpenBao, ou fixer `DNS_SECRET_PATH` et adapter la policy `dns-reader` |

## Principes

- **L'inventaire est la source de vérité.** Aucune valeur de site dans un rôle ;
  rien ne se corrige à la main sur une VM (le déploiement suivant l'écrase).
- **Ansible est le seul point d'entrée.** Un playbook par responsabilité.
- **Pas de repli silencieux.** Une valeur absente fait échouer le déploiement.
- **Les secrets ne sont jamais versionnés ici.** `secrets.yml` est ignoré par git ;
  les secrets migrés vivent dans OpenBao.
