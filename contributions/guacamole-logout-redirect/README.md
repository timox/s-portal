# Guacamole Logout Redirect Extension

Extension Apache Guacamole 1.6 qui force la **redirection vers le portail**
apres un clic sur "Deconnexion" dans l'UI Guacamole.

## Pourquoi

Guacamole upstream ne fait que tuer sa session locale au logout. La
session SSO Keycloak reste active et l'utilisateur peut se reconnecter
sans ressaisir son mot de passe ("Reconnexion silencieuse"). Cette
extension renvoie le navigateur vers `https://portail.<domain>/logout`
qui orchestre la deconnexion globale via Keycloak `end_session`.

## Lien jeton Guacamole / compte portail

Le jeton Guacamole vit dans le `localStorage` du navigateur et survit a une
deconnexion du portail si le rebond `?slo=1` ne l'a pas invalide. Au chargement,
a chaque changement de route, a chaque nouveau jeton et a chaque retour sur
l'onglet, l'extension lit l'identite du portail (`/oauth2/userinfo`, meme hote) :

| Cas | Effet |
|---|---|
| Session OpenID dont le nom differe du login portail | jeton invalide, rechargement (nouveau passage par Keycloak) |
| Jeton deja lie a un autre compte portail (`localStorage` `pomeguac.tokenOwner`) | idem ; couvre les sessions json-auth, qui portent le login AD |
| `/oauth2/userinfo` en 401/403 | idem |
| Erreur reseau ou 5xx | rien : une session n'est pas coupee sur un aleas |

Le portail n'est pas deconnecte. Un seul rechargement par 30 s et par onglet.

## Construction

Pas de Java a compiler — l'extension est purement JS. Le JAR est zippe
par GitHub Actions (`.github/workflows/build-logout-redirect-extension.yml`).
Build manuel local pour iterer :

```bash
cd contributions/guacamole-logout-redirect/src/main/resources
mkdir -p ../../../target
jar cf ../../../target/guacamole-logout-redirect.jar .
# OU : zip -r ../../../target/guacamole-logout-redirect.jar .
```

## Installation

Deploiement Ansible : `ansible/deploy-guacamole-logout-redirect-ext.yml`
(role `pomeguac_guacamole_logout_redirect_ext`). Le JAR est telecharge
depuis la release rolling `guacamole-logout-redirect-ext-latest`.

Installation manuelle :
```bash
cp guacamole-logout-redirect.jar /data/guacamole/extensions/
docker restart guacamole-web
```

## Configuration

Aucune. L'URL du portail est deduite du hostname Guacamole courant :
`guacamole.<domain>` → `portail.<domain>/logout`.
