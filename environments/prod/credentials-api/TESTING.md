# credentials-api — tests

Comment lancer les tests unitaires de `environments/prod/credentials-api/` et ce qu'ils
couvrent. État au 24/09/2026.

## Lancer

```bash
cd environments/prod/credentials-api
pip install -r requirements.txt -r requirements-dev.txt   # pytest ~=9.1, pytest-env ~=1.2
pytest -q                                                 # les deux fichiers
pytest test_routes.py -v                                  # un seul fichier
pytest test_routes.py -k TestLaunch -v                    # une classe
```

`pytest.ini` fait le nécessaire : `testpaths = .`, `python_files = test_*.py`,
`addopts = -v --tb=short`, et pose via `pytest-env` les variables
`CREDAPI_SKIP_BOOTSTRAP=1` (aucune base contactée au démarrage), `DB_PASS`,
`GUACAMOLE_DB_PASSWORD` et `ENCRYPTION_KEY` factices (sans elles `config.py`
ferait `sys.exit(1)` à l'import). Aucun PostgreSQL ni OpenBao n'est requis :
`credential_store`, `db` et les appels réseau sont mockés (`unittest.mock`).

Les tests ne tournent pas dans l'image de production (`requirements-dev.txt` n'y est pas
installé) ; ils se lancent depuis un checkout.

## Ce qui est couvert

| Fichier | Contenu | Nombre |
|---|---|---|
| `test_routes.py` | routes Flask via `app.test_client()`, en-têtes `X-Forwarded-User` (`jean.dupont`) et admin (`admin.sys`, `X-Forwarded-Groups: example-admin-portail`) | 119 fonctions de test, 21 classes |
| `test_credentials_api.py` | fonctions pures : `crypto` (aller-retour AES-GCM, nonce unique, rejet d'un IV non GCM, détection d'altération), `log_filter` (scrubber de secrets, paramétré), `responses.error_response`, `rdweb.parse_rdp_content` | 10 fonctions de test |

Classes de `test_routes.py` :

| Classe | Périmètre |
|---|---|
| `TestStoreHelpers` | labels `credential_store` (`connection-<id>`, `connection-<src>-<id>`, comptes nommés) |
| `TestGuacParamsSSHKeyExclusion` | les secrets (`private-key`, `sftp-private-key`, …) sont absents du catalogue `guac_params` |
| `TestAuth` | `401` sans en-tête utilisateur |
| `TestCredentialsList`, `TestDefaultCredential`, `TestNamedCredentials`, `TestCredentialAccounts`, `TestBinding` | `/api/users/me/credentials*` (liste, défaut, nommés admin, comptes v3, liaisons) |
| `TestDrives` | `/api/applications/guacamole-web/drives*` |
| `TestLaunchPayload`, `TestLaunch` | `build_launch_payload` et `POST /api/sessions` (résolution mockée, erreurs) |
| `TestRecording` | enregistrement de session par connexion |
| `TestPolicyManifest`, `TestPolicyProposal` | `/api/policy` (manifeste rendu par Ansible, propositions) |
| `TestTemplateSecurity`, `TestCloneInput`, `TestConnectionsCRUD` | modèles, clonage, CRUD connexions |
| `TestAuthMode` | bascule Kerberos/NTLM d'une connexion |
| `TestPortailUi`, `TestApplicationState`, `TestHaproxyConfigParse` | routes absorbées de portal-api |

## Ce qui n'est pas couvert

Pas de test d'intégration : ni base PostgreSQL réelle, ni OpenBao, ni Guacamole, ni
RDWeb, ni agents. Les modules `openbao_store`, `openbao_certs`, `openbao_pki`,
`rdweb_sync`, `bastion`, `session_lifecycle`, `correspondants`, `certs`, `content`,
`links` n'ont pas de test dédié dans ces deux fichiers.

## Sources

`pytest.ini`, `requirements-dev.txt`, `test_routes.py`, `test_credentials_api.py`,
`config.py` (vérification des secrets à l'import), `app.py` (`CREDAPI_SKIP_BOOTSTRAP`),
`Dockerfile`.
