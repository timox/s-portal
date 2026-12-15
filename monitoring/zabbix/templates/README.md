# Templates Zabbix - Internet Connectivity

Ce dossier contient les templates Zabbix pour le monitoring de la connectivité Internet sans ICMP/ping.

## Fichiers Disponibles

### Template YAML (Zabbix 7.0+) - **RECOMMANDÉ**

**Fichier:** `template_internet_connectivity.yaml`

**Utiliser si:**
- Vous utilisez Zabbix 7.0 ou version ultérieure
- Vous voulez le format moderne et maintenable
- Vous intégrez avec des outils DevOps (Ansible, GitOps)

**Avantages:**
- ✅ Format lisible et structuré
- ✅ Support des commentaires natifs
- ✅ Validation de schéma stricte
- ✅ Standard recommandé par Zabbix
- ✅ Compatible avec versioning Git
- ✅ Facilite les reviews et modifications

**Import:**
```
Data collection → Templates → Import → Sélectionner template_internet_connectivity.yaml
```

---

### Template XML (Zabbix 6.0-6.4) - Legacy

**Fichier:** `template_internet_connectivity.xml`

**Utiliser si:**
- Vous utilisez Zabbix 6.0, 6.2, 6.4
- Vous ne pouvez pas upgrader vers Zabbix 7.0+
- Vous devez maintenir la compatibilité avec anciennes versions

**Import:**
```
Configuration → Templates → Import → Sélectionner template_internet_connectivity.xml
```

---

## Contenu Identique

Les deux templates contiennent **exactement les mêmes éléments**:

### Items (3)
1. **Internet Connectivity Status** (EXTERNAL)
   - Key: `internet.connectivity.check`
   - Intervalle: 1 minute
   - Type: Float (1.0 = OK, 0.5 = DEGRADED, 0.0 = LOST)

2. **Internet Connectivity - Response Time** (SIMPLE)
   - Key: `net.tcp.service.perf[http,www.cloudflare.com,80]`
   - Intervalle: 1 minute
   - Type: Float (secondes)

3. **DNS Resolution Test** (SIMPLE)
   - Key: `net.dns.record[8.8.8.8,google.com,A,2,5]`
   - Intervalle: 2 minutes
   - Type: Character (adresse IP)

### Triggers (5)

| Nom | Priorité | Condition |
|-----|----------|-----------|
| Internet Connectivity: LOST | HIGH | `last()=0` |
| Internet Connectivity: DEGRADED | WARNING | `last()<1 and last()>0` |
| Internet Connectivity Check: No Data | WARNING | `nodata(5m)=1` |
| Internet Response Time: HIGH | WARNING | `avg(5m)>2` |
| Internet Connectivity: Status Degradation Detected | INFO | `change()<0` |

### Value Mappings (1)
- **Internet Connectivity Status Map**
  - 1 → "OK - Full Connectivity"
  - 0.5 → "DEGRADED - DNS Only"
  - 0 → "LOST - No Connectivity"

---

## Comparaison Format YAML vs XML

### Extrait YAML (lisible)
```yaml
items:
  - uuid: 2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e
    name: 'Internet Connectivity Status'
    type: EXTERNAL
    key: 'internet.connectivity.check'
    delay: 1m
    value_type: FLOAT
    description: |
      Vérifie la connectivité Internet via HTTP/HTTPS.
      Retourne: 1.0 (OK), 0.5 (DEGRADED), 0.0 (LOST)
```

### Extrait XML (verbeux)
```xml
<item>
  <uuid>2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e</uuid>
  <name>Internet Connectivity Status</name>
  <type>EXTERNAL</type>
  <key>internet.connectivity.check</key>
  <delay>1m</delay>
  <value_type>FLOAT</value_type>
  <description>Vérifie la connectivité Internet via HTTP/HTTPS.&#13;
Retourne: 1.0 (OK), 0.5 (DEGRADED), 0.0 (LOST)</description>
</item>
```

**Conclusion:** YAML est plus concis et lisible, XML est plus verbeux mais compatible avec anciennes versions.

---

## Quelle Version Choisir?

```
┌─────────────────────────────────────────────────────┐
│  Quelle version Zabbix utilisez-vous ?              │
└─────────────────┬───────────────────────────────────┘
                  │
        ┌─────────┴─────────┐
        │                   │
    >= 7.0            < 7.0
        │                   │
        ▼                   ▼
    ┌───────┐         ┌───────┐
    │ YAML  │         │  XML  │
    └───────┘         └───────┘
  ✅ Recommandé    ⚠️ Legacy
```

**Commande pour vérifier version Zabbix:**
```bash
zabbix_server --version
# ou depuis l'interface web: Help → About
```

---

## Migration XML → YAML

Si vous upgradeez Zabbix 6.x vers 7.0+:

1. **Exporter votre template actuel** (si modifications)
   ```
   Configuration → Templates → Sélectionner template → Export → Format: YAML
   ```

2. **Comparer avec le nouveau template**
   ```bash
   diff template_actuel_export.yaml template_internet_connectivity.yaml
   ```

3. **Importer le nouveau template YAML**
   - Zabbix détectera automatiquement les UUIDs identiques
   - Les données historiques seront préservées
   - Les triggers existants seront mis à jour

4. **Vérifier après import**
   - Monitoring → Latest data (vérifier collecte continue)
   - Monitoring → Problems (vérifier que triggers fonctionnent)

---

## Support

Pour toute question sur les templates:
- **Documentation complète:** `../README.md`
- **Script de vérification:** `../../scripts/check-internet-connectivity.sh`
- **Configuration agent:** `../configs/userparameter_internet.conf`

**Projet:** Pomeguac - Portail Sécurisé
**Version:** 1.0
**Date:** 2025-11-21
