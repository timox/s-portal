# Inventaire Ansible

L'inventaire est la **source de vérité** du déploiement : tout ce qui est propre à
un site (domaine, adresses, groupes, applications publiées) se règle ici, jamais
dans les rôles ni sur les VM.

Les fichiers livrés sont un **exemple cohérent** (`example.com`, `example.lan`,
`10.0.x.x`, groupes `example-*`) à adapter. Mode d'emploi complet :
[`docs/INSTALLATION.md`](../../docs/INSTALLATION.md) et
[`docs/CONFIGURATION.md`](../../docs/CONFIGURATION.md).

| Fichier | Contenu | Versionné |
|---|---|---|
| `hosts.yml` | VM du cœur (groupe `sportal`) et des satellites (`sportal_<service>`) | oui (exemple) |
| `group_vars/all/main.yml` | Valeurs non sensibles : domaine, Keycloak, groupes, catalogue, drapeaux `sportal_deploy_<service>`, adresses des backends | oui (exemple) |
| `group_vars/all/secrets.yml` | Secrets ; créé à partir de `secrets.yml.example` | **non** (`.gitignore`) |
| `group_vars/sportal_<groupe>.yml` | Valeurs qui diffèrent pour un groupe d'hôtes | oui |
| `host_vars/<cœur>.yml` | Routes HAProxy en sous-chemin (`haproxy_path_backends`) | oui (exemple) |

Le fichier `host_vars/portal-core.example.lan.yml` doit porter le nom d'inventaire
du cœur : le renommer si `hosts.yml` change ce nom.

## Hiérarchie des variables

Du plus prioritaire au moins prioritaire : extra-vars (à réserver au dépannage),
`host_vars`, `group_vars/<groupe>`, `group_vars/all`, defaults des rôles. Documenter les réglages permanents dans l’inventaire.
Ne jamais versionner les valeurs secrètes.

## Démarrer

Depuis la racine du dépôt, créer le fichier de secrets local à partir du
modèle s’il n’existe pas encore. Le mode `600` en réserve la lecture et
l’écriture au propriétaire.

```bash
secrets=ansible/inventory/group_vars/all/secrets.yml
if [ ! -e "$secrets" ]; then
  install -m 600 ansible/inventory/secrets.yml.example "$secrets"
fi
```

Renseigner ce fichier local, puis adapter `hosts.yml`, `group_vars/all/main.yml`
et les fichiers de `host_vars/`. Si le fichier local existe déjà, comparer
ses clés au modèle et compléter les valeurs manquantes sans le remplacer.
Pour les secrets lus dans OpenBao, suivre le
[guide de configuration](../../docs/CONFIGURATION.md).
