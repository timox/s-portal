# Guide du dépôt s-portal

## Périmètre de travail

- Avant toute modification, vérifier la racine avec `git rev-parse --show-toplevel` et lire `git status`. Préserver les changements en cours.
- Lire `README.md`, puis les sections pertinentes de `docs/CONFIGURATION.md`, de `ansible/PLAYBOOKS.md` et du rôle concerné.
- Garder le portail réutilisable. Un changement de domaine, d’annuaire ou d’application doit pouvoir se faire dans l’inventaire sans modifier le code des services.

## Applications développées par le projet

Avant d’ajouter une fonction, identifier le composant qui en porte déjà la responsabilité. Les cinq premières lignes correspondent aux images applicatives du projet. Le dernier service est déployé par Ansible sur l’hôte Guacamole.

| Composant | Responsabilité | Point d’entrée |
|---|---|---|
| `portal-web` | Présenter le catalogue, les connexions et les vues de gestion selon les capacités reçues | `environments/prod/portal/www/index.html` |
| `credentials-api` | Gérer les droits métier, identifiants, connexions, sessions et accès confinés | `environments/prod/credentials-api/app.py` |
| `api-v2` | Agréger sur le cœur les états et capacités remontés par les nœuds | `environments/prod/api-v2/api_v2.py` |
| `agent` | Observer un nœud et exécuter les actions locales autorisées | `environments/prod/agent/agent.py` |
| `antibot` | Proposer les défis anti-automates et vérifier leurs jetons | `environments/prod/anti-bot/src/app.js` |
| `guac-agent` | Gérer les lecteurs et fichiers sur l’hôte Guacamole | `ansible/roles/sportal_guac_agent/templates/guac-agent.py.j2` |

Les extensions de `contributions/` et les modules ajoutés aux logiciels tiers suivent les contrats de leurs hôtes. La construction locale d’une image Docker ne suffit pas à classer son contenu parmi les applications du projet.

## Sobriété architecturale

- Étendre le composant responsable. Ne pas ajouter de microservice, de couche d’abstraction, de script intermédiaire ou de dépendance si l’existant couvre le besoin.
- Pour toute nouvelle frontière entre composants, préciser la contrainte concrète, le contrat à maintenir et le coût d’exploitation. Obtenir l’accord de l’utilisateur avant une modification structurelle.
- Conserver les contrôles nécessaires à chaque frontière de confiance. Mutualiser la définition des règles sans supprimer leur application côté serveur.

## Une seule source pour chaque décision

| Décision | Référence |
|---|---|
| Hôtes, domaines, adresses et services activés | `ansible/inventory/` |
| Noms des groupes de l’annuaire | `sportal_groups`, avec respect exact de la casse |
| Publics et périmètres de gestion | `sportal_portal_view_audiences` et `sportal_portal_roles` |
| Catalogue et mode d’ouverture | `sportal_portal_apps` |
| Accès aux applications contrôlées par HAProxy | `sportal_access_matrix` |
| Déploiement et cycle de vie | Playbooks et rôles de `ansible/` |

- Avant de modifier un fichier dans `environments/prod/`, déterminer s’il est versionné comme source ou généré sur la cible. Pour un fichier généré, corriger la variable, le rôle ou le gabarit qui le produit.
- Utiliser Ansible comme seul point d’entrée pour le déploiement. Garder une responsabilité par playbook. Ne pas introduire de correction manuelle sur une VM ou dans un conteneur.

## Cohérence de l’interface

- Avant toute modification visuelle, lire `environments/prod/portal/design-system/README.md`. Les chemins suivants sont relatifs à `environments/prod/portal/`.
- Réutiliser les composants de `design-system/components/`, les éléments partagés de `www/parts.jsx` et les variables de `www/tokens/` importées par `www/styles.css`. Si une variante manque, étendre le composant commun sans créer de copie propre à une page.
- Garder la navigation dans `Sidebar.jsx`, les actions de page dans `PageHeader` et les actions sur une ressource près de celle-ci. Écrire les libellés en français, préserver les valeurs techniques et accompagner les couleurs d’état d’un texte ou d’un symbole explicite.
- Pour modifier le bundle partagé, partir des sources, suivre `design-system/REGEN.md` et lancer `bash scripts/check-portal-bundle.sh` depuis la racine du dépôt. Vérifier aussi la vue modifiée sur écran large et étroit, au clavier et avec les profils concernés.

## Accès et modes de publication

- Décliner la même matrice dans `haproxy.cfg` et dans le `policy-manifest.json` lu par l’API. Ne pas recopier une liste de groupes dans React.
- Masquer une tuile ne protège pas son URL. Pour chaque changement de droits, vérifier le résultat visible dans le portail et l’accès direct à la ressource. Avec `enforced: true`, un utilisateur authentifié hors des groupes autorisés doit recevoir un 403.
- Vérifier le périmètre de gestion côté API pour chaque action concernée. Un droit sur une population ne donne aucun droit sur les autres.
- Respecter le mode de publication choisi. Un lien simple ouvre l’URL directement, `bastion` passe par le navigateur confiné et `proxysite` par le sous-chemin configuré. Si le confinement échoue, ne jamais proposer un accès direct de secours.

## Un seul chemin d’exécution, échec explicite

- Si une condition nécessaire disparaît en cours d’opération, arrêter l’opération. Indiquer l’étape, la condition attendue et l’écart constaté sans divulguer de donnée sensible.
- Si l’identité ou les droits ne peuvent pas être établis, refuser l’accès. Distinguer une politique indisponible d’un refus explicite dans le diagnostic.
- Distinguer une demande envoyée, une opération aboutie et un état observé. Un agent injoignable ne prouve pas qu’un nœud ne porte aucune session.
- Ne pas masquer une incohérence par une valeur par défaut, un cache secondaire, une boucle de lecture ou une nouvelle tentative automatique. Toute exception doit répondre à une contrainte démontrée et être validée par l’utilisateur.
- Libérer uniquement les ressources engagées par l’opération. Signaler séparément tout échec de nettoyage et préserver les autres sessions.

## Secrets, données et continuité de service

- Ne jamais versionner de secret réel. Utiliser `ansible/inventory/secrets.yml.example` pour les exemples et respecter les chemins OpenBao prévus par les rôles. Exclure les secrets des journaux, captures, rendus partagés et PR.
- À configuration inchangée, un second déploiement ne doit pas recréer les services. Vérifier particulièrement HAProxy, dont la recréation coupe les tunnels Guacamole actifs.
- Avant de modifier un volume persistant, un schéma de base ou la dérivation d’une clé, documenter les données concernées, la sauvegarde, la migration et le retour arrière. Vérifier la lecture des données existantes sur un jeu d’essai.

## Réutilisation obligatoire

Pour chaque évolution technique, consulter la documentation et le code amont correspondant à la version déployée et au sujet traité.

| Sujet | Références amont |
|---|---|
| Routage, ACL, authentification déléguée | [HAProxy](https://www.haproxy.org/), [oauth2-proxy](https://oauth2-proxy.github.io/oauth2-proxy/) |
| Identité, groupes et clients OIDC | [Keycloak](https://www.keycloak.org/documentation) |
| Secrets, politiques et certificats | [OpenBao](https://openbao.org/docs/) |
| Connexions distantes et extensions | [Apache Guacamole](https://guacamole.apache.org/doc/) |
| Déploiement, modules et cycle de vie | [Ansible](https://docs.ansible.com/), [Docker Compose](https://docs.docker.com/compose/) |

Pour un autre service, consulter son projet amont. Ces références guident les choix techniques sans imposer de dépendances supplémentaires.

- Avant d’écrire une nouvelle implémentation, chercher d’abord dans les rôles, services et extensions du dépôt, puis vérifier les fonctions natives disponibles en amont.
- Réutiliser le mécanisme existant et respecter son contrat. Si une contrainte de licence, de version, de sécurité ou d’intégration l’empêche, présenter les éléments vérifiables à l’utilisateur avant toute réimplémentation ou nouvelle dépendance structurante.
- Pour toute PR concernée, citer la version ou le commit amont, le fichier ou la directive étudiée, le comportement vérifié et la décision de réutilisation. Si aucun équivalent ne convient, préciser la lacune constatée.

## Vérification et PR

- Prévoir une preuve par propriété distincte. Un rendu cohérent, un refus effectif et la préservation des sessions répondent à trois questions différentes.
- Après une modification de configuration, vérifier le rendu hors ligne avec l’inventaire d’exemple, depuis la racine du dépôt.

```bash
cd ansible && rendu=$(mktemp -d) &&
  ansible-playbook tests/render-snapshot.yml -e "snapshot_dir=$rendu"
```

- Examiner les fichiers produits et les comparer au comportement attendu. Pour une modification de droits, comparer la règle HAProxy et le manifeste de l’API, puis tester un accès autorisé et un accès refusé dans un environnement de test disponible.
- Dans la PR, préciser le comportement modifié, les vérifications exécutées, leurs résultats et les points restant à valider. Distinguer le rendu local des essais sur une instance déployée.
