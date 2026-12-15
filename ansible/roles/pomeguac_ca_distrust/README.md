# pomeguac_ca_distrust

Retire des autorités de certification de la confiance du magasin système d'un hôte
Debian, par la méthode du paquet `ca-certificates`.

| Élément | Fait |
|---|---|
| Mécanisme | ligne `!<certificat>` dans `/etc/ca-certificates.conf`, puis `update-ca-certificates --fresh` (handler) |
| Persistance | la ligne survit aux mises à jour de `ca-certificates` ; un `keytool -delete` ou un `rm` dans `/etc/ssl/certs` serait défait par la mise à jour suivante |
| Portée | magasin OpenSSL (`/etc/ssl/certs`, curl, Python…) et, si `ca-certificates-java` est installé, `/etc/ssl/certs/java/cacerts` |
| Hors portée | magasins embarqués dans les images Docker (JDK Temurin de `guacamole-web` : `Dockerfile.guacamole`) |
| Contrôle | `--check --diff` montre les lignes manquantes ; un nom absent de `/usr/share/ca-certificates` fait échouer le rôle |

## Variables

| Variable | Défaut | Rôle |
|---|---|---|
| `pomeguac_ca_distrust` | `[]` | chemins relatifs à `/usr/share/ca-certificates`, ex. `mozilla/emSign_Root_CA_-_G1.crt` ; valeur réelle dans `group_vars/all/main.yml` |

## Appel

Inclus par `pomeguac_host` (tag `ca_distrust`). Réutilisable seul :

```yaml
- hosts: all
  roles:
    - pomeguac_ca_distrust
```

## Historique

18/11/2026 : les quatre racines emSign (eMudhra), après la compromission de huit
autorités intermédiaires d'octobre 2026 (CVE-2026-91403).

## Références

- [ManageEngine – eMudhra CA Certificate Compromise (CVE-2026-91403) Workaround](https://pitstop.manageengine.com/portal/en/kb/articles/emudhra-ca-certificate-compromise-cve-2026-91403-workaround)
- [Organiser – alerte Oracle Java SE / GraalVM (21/10/2026)](https://organiser.org/2026/10/23/419695/bharat/oracle-alarms-security-flaw-on-emudhra-flags-weak-credentials-urges-java-update-for-digital-immunity/)
- [Tech Jack Solutions – huit clés d'autorités intermédiaires eMudhra compromises](https://techjacksolutions.com/scc-intel/eight-emudhra-intermediate-ca-private-keys-confirmed-compromised-emergency-fixes-across-browsers-go-and-trust-stores/)
- [Zoho – Security Advisory on the eMudhra Certificate Incident](https://help.zoho.com/portal/en/community/topic/security-advisory-on-the-emudhra-certificate-incident)
- [Inc42 – retrait de confiance par Google et Mozilla](https://inc42.com/buzz/emudhras-security-key-flaw-what-went-wrong-and-why-google-mozilla-stepped-in/)
- Méthode Debian : `man 5 ca-certificates.conf`, `man 8 update-ca-certificates`

Fiche officielle du CVE (NVD, MITRE) non trouvée le 18/11/2026 : les sources
divergent sur la portée exacte du numéro.
