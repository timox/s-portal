# pomeguac_acme_client

Tient à jour, sur un hôte, des certificats de la PKI interne (OpenBao, rôle
`internal`) par ACME, défi **DNS-01** dans l'Active Directory. Remplace le rôle
`acme_client` (HTTP-01) de `ansible-toolbox`.

## Principe

```
_acme-challenge.monapp.example.com  CNAME  monapp.example.com.acme.example.lan   (posé une fois, depuis le contrôleur)
monapp.example.com.acme.example.lan   TXT    <valeur du défi>                   (écrit puis retiré par l'hôte)
```

| Étape | Où | Compte |
|---|---|---|
| CNAME de défi par nom (`pomeguac_dns_record`) | contrôleur | `svc-dns-update` (zones `example.com`, `example.lan`) |
| TXT du défi, à chaque émission (`pomeguac-acme-dns-hook`, fournisseur `exec` de `lego`) | hôte | `svc-acme-dns` : zone `pomeguac_acme_dns_zone` **seule** |
| Validation du TXT | OpenBao, sur le DC `pomeguac_dns_update_server_ip` (`dns_resolver`) | — |
| Inscription du compte ACME (EAB), premier passage | contrôleur, AppRole `acme-eab` lu sur `.84` | — |

Un hôte compromis ne peut écrire que des TXT de défi dans la zone ACME, jamais un
enregistrement réel (`kc.`, `pki.`, `portail.`). Un CNAME absent fait échouer le
défi : le script refuse tout nom hors de la zone ACME.

## Déclarer un certificat (`host_vars/<hôte>.yml`)

```yaml
pomeguac_acme_client_certs:
  - name: monapp
    domains: [monapp.example.com]          # zone de pomeguac_dns_update_zones ; wildcard accepté
    cert_dest: /data/monapp/tls/cert.crt
    key_dest: /data/monapp/tls/cert.key
    reload: docker compose -f /data/pomeguac/environments/prod/monapp/docker-compose.yml up -d --force-recreate monapp
```

`on_calendar` (facultatif, défaut `daily`) fixe l'heure du minuteur, pour un service
que le rechargement interrompt (JMX de Guacamole : `*-*-* 03:30`).

`reload` n'est lancé que si le certificat a changé. Un conteneur qui monte le
certificat **comme fichier** garde l'ancien contenu après `docker restart` : recréer.

## Sur l'hôte

| Élément | Emplacement |
|---|---|
| `lego` (archive vérifiée par SHA-256) | `/usr/local/bin/lego` |
| Keytab `svc-acme-dns`, configuration Kerberos | `/data/acme/.dns/` (0700) |
| État `lego` (clé de compte, clé privée, certificats) | `/data/acme/<name>/` (0700) |
| Script de défi / de renouvellement | `/usr/local/sbin/pomeguac-acme-dns-hook`, `/usr/local/sbin/acme-renew-<name>` |
| Minuteur quotidien | `acme-renew-<name>.timer` (journal : `journalctl -u acme-renew-<name>`) |

## Prérequis

1. AD : zone `pomeguac_acme_dns_zone`, compte `svc-acme-dns` avec écriture sur cette
   zone seule, keytab dans OpenBao `secret/apps/acme-dns` (`principal`, `keytab_b64`).
2. `BAO_TOKEN=<jeton admin> ansible-playbook deploy-openbao.yml --tags openbao_acme`
   (AppRole `acme-eab`, `pki/config/acme` avec `dns_resolver`).
3. Flux 86, 96, 97, 98 de `MATRICE-FLUX.md`.

```bash
cd ansible && ansible-playbook deploy-acme-client.yml --limit <hôte> --check --diff
cd ansible && ansible-playbook deploy-acme-client.yml --limit <hôte>
```

Guide détaillé : `environments/prod/docs/04-modules/openbao/ACME-CLIENTS-INTERNES.md`.
