# pomeguac_openbao

Déploie [OpenBao](https://openbao.org) (fork open-source de HashiCorp Vault,
gouverné par la Linux Foundation) comme **autorité centrale des secrets et des
clés** de la stack, via `docker_compose_v2`.

**Déploiement** : sur la VM satellite DÉDIÉE OpenBao
`portal-sat0.example.lan` (10.0.1.84, groupe `pomeguac_openbao`, réseau Docker
`pomeguac-net`).
**Hostname public** : `openbao.{{ pomeguac_domain }}` (UI/CLI humaine via
HAProxy + oauth2-proxy, gate groupe `GG-ADMIN-PORTAIL`).

Conception complète, bootstrap, seal/unseal, moteurs de secrets et phasage :
[`environments/prod/docs/05-securite/OPENBAO-SECRETS-VAULT.md`](../../../environments/prod/docs/05-securite/OPENBAO-SECRETS-VAULT.md).
Dossier d'architecture et d'exploitation (DAT et DEX, fiches réflexes) :
[`environments/prod/docs/04-modules/openbao/EXPLOITATION.md`](../../../environments/prod/docs/04-modules/openbao/EXPLOITATION.md).

## Stack Docker

| Container | Image | Port hôte | Rôle |
|-----------|-------|-----------|------|
| `openbao` | `openbao/openbao:2.7.0` | 8200 | API + UI (`/ui`), storage raft |

Storage : raft (integrated storage) sur `/data/openbao` (volume hôte) →
`/openbao/data` (conteneur). Backup par snapshot (`bao operator raft snapshot
save`).

Backend HAProxy sur le core (.85) :

```
openbao.<domain> ──HAProxy + oauth2-proxy (gate GG-ADMIN-PORTAIL)──▶ 10.0.1.84:8200
```

Auth UI : derrière oauth2-proxy (comme les apps sensibles), TLS interne
auto-géré (`ssl verify none` côté HAProxy). Les **services** (credentials-api,
Ansible) parlent à l'API **directement** sur `10.0.1.84:8200`, pas via le
hostname public.

## Variables principales

| Variable | Défaut | Description |
|----------|--------|-------------|
| `pomeguac_deploy_openbao` | — (non défini par le rôle ; inventaire : `true` global) | Active le déploiement |
| `pomeguac_openbao_version` | `2.7.0` | Image OpenBao (épinglée) |
| `pomeguac_openbao_port` | `8200` | Port API/UI exposé sur l'hôte |
| `pomeguac_openbao_hostname` | `""` (inventaire : `openbao.example.com`) | Hostname public |
| `pomeguac_openbao_data_dir` | `/data/openbao` | Storage raft (volume hôte) |
| `pomeguac_openbao_api_addr` | `https://10.0.1.84:8200` | `api_addr` HCL + accès interne |
| `pomeguac_openbao_cluster_addr` | `https://10.0.1.84:8201` | `cluster_addr` HCL (raft cluster/HA) |
| `pomeguac_openbao_recreate` | `auto` | `docker_compose_v2 recreate` |

### Répertoires et permissions

Posées par le rôle (`tasks/directories.yml`, `tasks/config.yml`).

| Chemin | Propriétaire, mode | Pourquoi |
|---|---|---|
| `pomeguac_openbao_data_dir` (`/data/openbao`) | uid `pomeguac_openbao_uid` (100), `0700` | le serveur tourne sous cet uid après que l'entrypoint a abandonné ses privilèges ; un dossier `root` donne `permission denied` sur `vault.db` à l'initialisation du raft |
| `environments/prod/openbao/config/openbao.hcl` | `root`, `0644` | doit être lisible par l'uid du serveur ; aucun secret inline |
| `{{ pomeguac_openbao_data_dir }}/tls/cert.key` | uid 100, `0400` | copie de la clé wildcard (`0600 root` dans `/data/certs`, illisible par le serveur) ; rejouée à chaque déploiement, à rafraîchir après un renouvellement du certificat |
| `/save/backups/openbao`, `/etc/pomeguac/openbao-backup.env` | `root`, `0700` / `0600` | snapshots et identifiants AppRole de sauvegarde |

Un répertoire de données recréé ou monté à la main doit appartenir à l'uid 100 : relancer `deploy-openbao.yml` suffit à le rétablir.

### Seal / unseal

| Variable | Défaut | Effet |
|----------|--------|-------|
| `pomeguac_openbao_seal_type` | `static` | `static` = auto-unseal Static Key ; `shamir` = unseal manuel au boot |
| `pomeguac_openbao_unseal_key_id` | `openbao-2026-06` | `current_key_id` du seal static |
| `pomeguac_openbao_unseal_key` (secrets.yml) | — | Clé 32 octets base64 (`openssl rand -base64 32`), injectée via `env://OPENBAO_UNSEAL_KEY` |

⚠️ La clé static d'unseal vit dans le `.env` (0600), **hors du volume raft**, et
fait partie du plan de DR : un snapshot raft est **inexploitable sans elle**.
Compromis at-rest documenté dans OPENBAO-SECRETS-VAULT.md §5.

### TLS

| Variable | Défaut |
|----------|--------|
| `pomeguac_openbao_tls_cert_file` | `pomeguac_tls_cert_path` (wildcard `/data/certs`). **Non consommée** : le compose lit `TLS_CERT_FILE` du `.env` (même valeur) |
| `pomeguac_openbao_tls_key_file` | `pomeguac_tls_key_path` (wildcard `/data/certs`). Source de la copie posée dans `<data_dir>/tls/cert.key` (0400, uid 100) |

## Activation

`pomeguac_deploy_openbao: true` au niveau global (`group_vars/all/main.yml`) ;
il n'existe plus de `group_vars/pomeguac_openbao.yml`. Le rôle n'est appliqué
qu'au groupe `pomeguac_openbao` (`deploy-openbao.yml`, `satellite.yml`).

```bash
ansible-playbook ansible/deploy-openbao.yml
```

## Bootstrap (chicken-egg)

OpenBao démarre **descellé** (static auto-unseal) mais **non initialisé** au
premier run : le conteneur tourne ≠ vault utilisable.

```
1. deploy-openbao.yml (1er run) → container up, descellé, NON initialisé.
2. SSH .84 : bao operator init → recovery keys + root token.
3. Activer moteurs + auth (KV v2, transit, approle, oidc) + policies.
4. Créer l'AppRole Ansible → role_id/secret_id hors repo (cred AWX).
5. Persister recovery keys + clé static HORS git.
```

Scripté dans `environments/prod/openbao/bootstrap-openbao.sh` (shell one-shot
interactif, cf. `feedback_ansible_no_oneshot`). Détail complet : OPENBAO-SECRETS-VAULT.md §9.

## Utilisation — cert wildcard Let's Encrypt

Architecture et rationale : OPENBAO-SECRETS-VAULT.md §9bis. OpenBao **n'émet
rien lui-même** (son moteur PKI ne fait que serveur ACME) — `lego` (conteneur
éphémère) parle à Let's Encrypt, OpenBao stocke le résultat.

### Première fois (après bootstrap-openbao.sh)

```
1. bootstrap-openbao.sh (section 5) a déjà créé la policy letsencrypt-writer
   + l'AppRole letsencrypt, et affiché role_id/secret_id une fois. Si pas
   encore fait : relancer bootstrap-openbao.sh (idempotent) sur .84.

2. SSH .84 : coller les identifiants affichés dans
   /root/.openbao-letsencrypt-approle (mode 600) :
     LE_ROLE_ID=...
     LE_SECRET_ID=...

3. Lancer l'émission :
     EMAIL=admin@example.com /data/pomeguac/environments/prod/openbao/renew-letsencrypt.sh

4. lego affiche une TXT record _acme-challenge.<domaine> à poser À LA MAIN
   dans l'UI PowerDNS (DNS-01 manuel — pas d'accès API confirmé). La poser,
   attendre la propagation, revenir au terminal et confirmer (Entrée). Se
   répète pour l'apex ET le wildcard (2 domaines dans la même commande).

5. Vérifier l'écriture dans le coffre :
     docker exec -e BAO_ADDR=https://127.0.0.1:8200 -e BAO_SKIP_VERIFY=true \
       -e BAO_TOKEN=<token ansible ou admin> openbao \
       bao kv get secret/certs/wildcard

6. Basculer UN hôte de test (jamais tous d'un coup) :
     pomeguac_tls_cert_source: openbao   # host_vars ou group_vars du test
     ansible-playbook ansible/deploy-<service>.yml --tags certs --check --diff
     ansible-playbook ansible/deploy-<service>.yml --tags certs
   Vérifier : openssl x509 -in /data/certs/wildcard.<domaine>.crt -noout -dates

7. Une fois validé, basculer les autres hôtes un par un (jamais le groupe
   pomeguac_openbao lui-même — reste sur `file`, cf. Bootstrap ci-dessus).
```

### Renouvellement suivant

Certs Let's Encrypt = 90 jours de validité ; renouveler avant, par exemple
tous les 60 jours. Même commande qu'à l'étape 3 (le script détecte un cert
existant sous `$LEGO_PATH` et bascule sur `renew`) — toujours **manuel**,
jamais en cron (DNS-01 manuel = confirmation humaine obligatoire à chaque
fois). Après écriture réussie, redéployer `pomeguac_certs` (tag `certs`) sur
chaque hôte en `pomeguac_tls_cert_source: openbao` : le KV ne pousse rien,
c'est un modèle pull.

## Utilisation — PKI interne

La section 6 de `bootstrap-openbao.sh` pose la PKI interne : rôle `internal` restreint (`allowed_domains`, pas
`allow_any_name`) et une AppRole `pki-issuer` dédiée à l'émission
self-service. Mode d'emploi orienté usage (émettre/suivre/révoquer depuis la
page admin Certificats) :
`environments/prod/docs/04-modules/openbao/GESTION-CERTIFICATS.md`. Rationale
d'architecture : `OPENBAO-SECRETS-VAULT.md` §9ter.

```
1. (Re)bootstrap sur .84 (idempotent) :
     ssh root@10.0.1.84
     /data/pomeguac/environments/prod/openbao/bootstrap-openbao.sh
   Ne génère aucune racine : elle vit hors ligne (GESTION-CERTIFICATS.md §2.6).
   Sans intermédiaire signé, le script écrit la CSR dans
   /data/openbao/pki/intermediate.csr et s'arrête en erreur (attendu) ; une fois
   l'intermédiaire importé (`pki/intermediate/set-signed`), le rejeu pose les URLs (propres à chaque intermédiaire),
   le rôle internal (allowed_domains=example.com,example.lan par défaut, TTL 90j),
   le rôle infra (équipements d'infrastructure, example.lan, TTL 2 ans, hors ACME),
   ACME, l'AppRole pki-issuer, et exporte la chaîne dans /data/openbao/pki/ca-chain.crt.
   Remplacer l'intermédiaire : GESTION-CERTIFICATS.md §2.5.

2. Ajuster si besoin avant le rejeu :
     PKI_ALLOWED_DOMAINS="example.com,example.lan,autredomaine.local" \
     PKI_ROLE_TTL=4320h \
     PKI_INFRA_TTL=17520h PKI_INFRA_ALLOWED_DOMAINS="example.lan" \
     /data/pomeguac/environments/prod/openbao/bootstrap-openbao.sh

3. Émission/révocation en usage normal : page admin Certificats (portail),
   pas la ligne de commande — cf. GESTION-CERTIFICATS.md. La ligne de
   commande reste utile pour du debug :
     docker exec -e BAO_ADDR=https://127.0.0.1:8200 -e BAO_SKIP_VERIFY=true \
       -e BAO_TOKEN=<token> openbao \
       bao write pki/issue/internal common_name=test.example.lan

4. Diffuser la confiance à un hôte : ajouter la racine root.crt à
   pomeguac_custom_ca_certs, déployer avec le tag certs (pomeguac_certs →
   rebuild ca bundle).
```

## AppRole `dns-reader` (capability `dns` de l'agent)

Lecture seule de `secret/apps/altinea-dns`. Posée par Ansible, pas par le script de bootstrap :

```
cd ansible
BAO_TOKEN=<jeton admin> ansible-playbook deploy-openbao.yml --tags openbao_dns
```

`BAO_TOKEN` vient de l'environnement du contrôleur (jamais l'inventaire, jamais `-e`). Le rôle écrit la policy et l'AppRole, vérifie que la clé existe (sans l'afficher), puis crée `pomeguac_agent_dns_approle_file` (0600) une seule fois. Rotation : supprimer le fichier, rejouer. Tag `never` : n'a lieu que sur demande. Policy et rôle sont réécrits à chaque passage (2 tâches « changed »).

## AppRole `acme-eab` (`openbao_acme`)

Permet à `pomeguac_acme_client` d'inscrire un client ACME de la PKI interne (`eab_policy=always-required`)
sans jeton d'administration : la policy n'autorise que `update` sur `pki/acme/new-eab`.

```
cd ansible
BAO_TOKEN=<jeton admin> ansible-playbook deploy-openbao.yml --tags openbao_acme
```

Écrit `role_id` puis `secret_id` dans `pomeguac_openbao_acme_approle_file` (0600, chemin dans l'inventaire) sur `.84`, une seule fois.

Le même tag écrit `pki/config/acme` depuis l'inventaire (seul écrivain ; `bootstrap-openbao.sh`
n'y touche pas) : `enabled`, rôle `pomeguac_openbao_pki_role`,
`eab_policy=always-required` et `dns_resolver=pomeguac_openbao_acme_dns_resolver` — le DC qui reçoit
les écritures DNS, pour que le défi DNS-01 soit validé sans attendre la réplication entre DC.
Rotation : supprimer le fichier, rejouer.

## Tags

| Tag | Description |
|-----|-------------|
| `openbao` | Toutes les tâches |
| `deploy` | Étape `docker_compose_v2` + assert Running |
| `openbao_dns` | AppRole `dns-reader` (jamais lancé sans ce tag) |
| `openbao_acme` | AppRole `acme-eab` et `pki/config/acme` (jamais lancé sans ce tag) |

## Références

- OpenBao : https://openbao.org
- Static Key auto-unseal : https://openbao.org/docs/configuration/seal/static/
- Storage raft : https://openbao.org/docs/configuration/storage/raft/
