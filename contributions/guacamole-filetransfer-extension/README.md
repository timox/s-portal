# Guacamole Secure File Transfer Extension

Extension Apache Guacamole 1.6.0 pour le transfert de fichiers via un
**staging local scanne par antivirus** avant mise a disposition dans le drive,
integree au projet Pomeguac.

A la difference de l'extension LinShare (qui proxifie une API externe avec un
flux OIDC autonome), cette extension est **volontairement simple** :

- **Aucune authentification autonome** : elle s'appuie sur la session
  Guacamole existante (token de session passe en `?token=`).
- **Aucune API externe** : elle lit/ecrit directement des repertoires locaux
  montes dans le conteneur `guacamole-web`.
- **Modele anti-malware** : l'utilisateur depose dans `staging`, un pipeline de
  scan externe (antivirus) deplace le fichier vers `drive` (sain) ou
  `quarantine` (infecte). Seuls les fichiers du `drive` sont telechargeables.

## Fonctionnalites

- **Upload** vers le staging (drag & drop + barre de progression)
- **Liste** fusionnee staging (PENDING) + drive (CLEAN) avec badges de statut
- **Polling** automatique pour suivre la transition PENDING -> CLEAN
- **Download** des fichiers scannes "clean" (drive uniquement)
- **Suppression** depuis staging ou drive

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         Navigateur                                │
│  Guacamole UI                                                     │
│  └── Panneau Secure File Transfer (AngularJS)                     │
│        filetransferService → /api/session/ext/filetransfer/*      │
│        (token de session Guacamole en ?token=...)                 │
└────────────────────────┬──────────────────────────────────────────┘
                         │
    ┌────────────────────▼──────────────────────────────────────────┐
    │  guacamole-web (Tomcat 9 / JDK 17)                             │
    │                                                                 │
    │  FileTransferAuthProvider                                       │
    │    getUserContext() → FileTransferUserContext                   │
    │      getResource()  → FileTransferResource (REST, scope user)   │
    │        GET    /files                  (staging + drive)         │
    │        POST   /upload                 (-> staging/<user>/)      │
    │        GET    /files/{name}/status                              │
    │        GET    /files/{name}/download  (drive/<user>/ only)      │
    │        DELETE /files/{name}           (staging et/ou drive)     │
    └──────────┬──────────────────┬───────────────────┬──────────────┘
               │ write            │ read              │ read
               ▼                  ▼                   ▼
        /staging/<user>     /drive/<user>      /quarantine/<user>
        (PENDING)           (CLEAN)            (INFECTED)
               │                  ▲
               └── scan AV externe ┘ (staging -> drive | quarantine)
```

### Pourquoi un UserContext (et pas une simple Application JAX-RS) ?

En retournant un `UserContext` depuis
`AbstractAuthenticationProvider.getUserContext()`, dont `getResource()` renvoie
une ressource REST JAX-RS, Guacamole monte automatiquement cette ressource sous
`/api/session/ext/filetransfer/`, **scope a l'utilisateur authentifie courant**.
Le nom d'utilisateur est injecte cote serveur (jamais fourni par le client),
ce qui garantit l'isolation des fichiers par utilisateur.

`authenticateUser` n'est PAS surcharge : ce provider n'authentifie jamais
(l'utilisateur l'est deja par les extensions openid + jdbc).

### Securite des chemins (`util/PathSafety`)

Tout nom de fichier (et le nom d'utilisateur, en defense en profondeur) est
valide : rejet de `..`, backslash, NUL, chemin absolu ; resolution + `normalize()`
puis verification que le chemin reste sous `<base>/<user>` (sinon HTTP 400).

L'extension **ecrit uniquement** sous `staging`, **lit** sous `drive` (et liste
`staging`), **supprime** sous staging/drive ; elle n'ecrit **jamais** dans
`drive` (transition possedee par le scanner).

## Configuration (`guacamole.properties`)

```properties
filetransfer-staging-dir:    /staging
filetransfer-drive-dir:      /drive
filetransfer-quarantine-dir: /quarantine
filetransfer-max-size:       2147483648
```

Et ajouter `filetransfer` a `extension-priority`.

### Volumes Docker (`guacamole-web`)

```yaml
- /data/guacamole/staging:/staging:rw
- /data/guacamole/drive:/drive:rw
- /data/guacamole/quarantine:/quarantine:ro
```

## Build

```bash
cd contributions/guacamole-filetransfer-extension
mvn clean package -DskipTests
```

Le JAR est genere dans `target/guacamole-filetransfer.jar`.

## Endpoints REST

| Methode | Path                                              | Description                |
|---------|---------------------------------------------------|----------------------------|
| GET     | /api/session/ext/filetransfer/files               | Liste staging + drive      |
| POST    | /api/session/ext/filetransfer/upload              | Upload vers staging        |
| GET     | /api/session/ext/filetransfer/files/{name}/status | Statut (PENDING/CLEAN/...) |
| GET     | /api/session/ext/filetransfer/files/{name}/download | Download (drive only)    |
| DELETE  | /api/session/ext/filetransfer/files/{name}        | Supprime (staging/drive)   |

## Structure du projet

```
contributions/guacamole-filetransfer-extension/
├── pom.xml
├── Dockerfile
├── README.md
└── src/
    └── main/
        ├── java/org/apache/guacamole/filetransfer/
        │   ├── FileTransferAuthProvider.java   # getUserContext -> UserContext
        │   ├── FileTransferUserContext.java     # getResource -> FileTransferResource
        │   ├── config/
        │   │   └── FileTransferConfig.java       # lecture guacamole.properties
        │   ├── rest/
        │   │   └── FileTransferResource.java     # ressource REST (scope user)
        │   └── util/
        │       └── PathSafety.java               # anti path-traversal
        └── resources/
            ├── guac-manifest.json
            ├── css/filetransfer.css
            ├── js/
            │   ├── filetransfer-module.js
            │   ├── controllers/filetransferController.js
            │   ├── services/filetransferService.js
            │   └── directives/
            │       ├── filetransferPanel.js
            │       └── filetransferDragDrop.js
            ├── templates/filetransferPanel.html
            └── translations/
                ├── fr.json
                └── en.json
```
