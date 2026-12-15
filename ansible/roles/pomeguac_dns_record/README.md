# pomeguac_dns_record

Écrit dans les zones DNS internes de l'Active Directory (`example.com`, `example.lan`)
par `nsupdate -g`, signé en GSS-TSIG (Kerberos). Les zones AD refusent toute mise à
jour non signée ; le module `community.general.nsupdate` ne sait signer qu'en TSIG
(HMAC), d'où l'appel direct à `nsupdate`.

## Deux points d'entrée

| Fichier | S'exécute | Rôle |
|---|---|---|
| `tasks/main.yml` | sur le **contrôleur** (délégué à `localhost`) | Tient `pomeguac_dns_records` : lit l'état sur le DC d'écriture (`dig`), puis, seulement s'il y a un écart et hors `--check`, lit le keytab de `svc-dns-update` dans OpenBao, écrit, efface le keytab (`shred`). Appelé par `deploy-dns-records.yml` et par `pomeguac_acme_client` (CNAME de défi). |
| `tasks/client.yml` | sur **l'hôte** du play | Pose `krb5-user`, `bind9-dnsutils`, une configuration Kerberos propre (`pomeguac_dns_record_krb5_conf`) et `/usr/local/sbin/pomeguac-dns-update`. Pas de keytab : il dépend du compte, donc du consommateur. |

`files/pomeguac-dns-update` fait une seule mise à jour (`set`, `delete`, `add`,
`remove` ; types A, CNAME, TXT). Il refuse un nom hors de la zone avant tout contact
avec l'AD, et garde le ticket Kerberos dans un cache temporaire détruit en sortie.

## Variables (inventaire, `group_vars/all/main.yml`)

| Variable | Sens |
|---|---|
| `pomeguac_dns_records` | Liste `{ zone, name, type, value, ttl?, state? }` (`state: absent` supprime l'ensemble) |
| `pomeguac_dns_update_server` / `_ip` | Le DC qui reçoit toutes les écritures, et qu'interroge le validateur ACME d'OpenBao |
| `pomeguac_dns_update_zones` | Zones que `svc-dns-update` peut écrire |
| `pomeguac_dns_update_openbao_app` | Entrée OpenBao du compte (`principal`, `keytab_b64`) |
| `pomeguac_ad_realm`, `pomeguac_ad_kdcs` | Royaume et KDC épinglés (aucune découverte DNS) |

## Pièges

- **Réplication entre DC** : une écriture sur `example-04` met environ 100 s à
  atteindre `example-01` pour `example.lan`, plus de 3 min pour `example.com` (mesuré le
  17/11/2026). Toute lecture de contrôle se fait sur le DC d'écriture.
- **Horloge** : Kerberos refuse un écart de plus de 5 min avec le KDC.
- **Droits** : `svc-dns-update` peut réécrire toute la zone interne. Son keytab ne
  quitte jamais le contrôleur ; les clients ACME ont leur propre compte, limité à la
  zone de défi (cf. `pomeguac_acme_client`).

Flux : 95 et 96 de `MATRICE-FLUX.md`.
