# pomeguac_certs

Déploie le certificat TLS wildcard et la clé privée dans `/data/certs` sur l'hôte cible. Deux sources possibles, sélectionnées explicitement par `pomeguac_tls_cert_source` — **jamais de fallback automatique entre les deux** (invariant projet). Copie également les CA personnalisés dans `/data/certs/custom-ca/`.

## Sources

| `pomeguac_tls_cert_source` | Origine | Utilisé par |
|---|---|---|
| `file` (défaut) | Chemin controller (`pomeguac_tls_cert_src_path`) ou PEM inline (`pomeguac_tls_cert_content`) — cred AWX aujourd'hui | Tout hôte non migré, et **toujours** le groupe `pomeguac_openbao` (son propre listener TLS ne peut pas dépendre du KV qu'il sert — dépendance circulaire) |
| `openbao` | Lecture KV v2 OpenBao (`pomeguac_openbao_certs_kv_path`, défaut `certs/wildcard`) via l'AppRole `ansible` (`ansible-read`, déjà utilisé par `dot_env.j2:138`) | Hôtes basculés une fois le KV peuplé par `environments/prod/openbao/renew-letsencrypt.sh` (émission Let's Encrypt via `lego --dns manual`) |

La bascule `file` → `openbao` se fait **hôte par hôte / groupe par groupe**, jamais globalement d'un coup — même discipline que la migration `secrets.yml` → OpenBao (principe 7 du CLAUDE.md). Voir `environments/prod/docs/05-securite/OPENBAO-SECRETS-VAULT.md`.

## Variables principales

| Variable | Défaut | Description |
|----------|--------|-------------|
| `pomeguac_tls_cert_source` | `file` | Sélecteur de source — `file` ou `openbao` |
| `pomeguac_tls_cert_filename` | — | Nom du fichier certificat déposé dans `/data/certs` — **obligatoire** |
| `pomeguac_tls_key_filename` | — | Nom du fichier clé privée déposé dans `/data/certs` — **obligatoire** |
| `pomeguac_tls_cert_src_path` | `""` | (source `file`) Chemin vers le certificat PEM sur le controller (exclusif avec `_content`) |
| `pomeguac_tls_key_src_path` | `""` | (source `file`) Chemin vers la clé PEM sur le controller (exclusif avec `_content`) |
| `pomeguac_tls_cert_content` | `""` | (source `file`) Contenu PEM inline du certificat (stocker dans vault) |
| `pomeguac_tls_key_content` | `""` | (source `file`) Contenu PEM inline de la clé privée (stocker dans vault) |
| `pomeguac_openbao_certs_kv_path` | `certs/wildcard` | (source `openbao`) Chemin KV v2 (mount `secret/`), champs `cert`/`key` |
| `pomeguac_custom_ca_certs` | `[]` | Liste de CA à copier : `[{src: "chemin/ca.crt", dest: "ca.crt"}]` |
| `pomeguac_certs_dest_dir` | `/data/certs` | Répertoire de destination sur l'hôte |

En source `file`, au moins une origine doit être définie pour le certificat et pour la clé, sinon le rôle échoue avec une assertion explicite. La clé est déposée avec les permissions `0600` dans les deux sources.

## Tags

| Tag | Description |
|-----|-------------|
| `certs` | Toutes les tâches : création des répertoires, dépôt du certificat, de la clé et des CA personnalisés |

## Utilisation

Pour les commandes CLI, voir la section [Index des playbooks](../../README.md#index-des-playbooks) du README central.

Les chemins ou contenus PEM des certificats sont definis dans l'inventaire (`all/main.yml` ou `all/secrets.yml`). Voir la section [Configuration initiale](../../README.md#configuration-initiale) du README central.
