# Monitoring Zabbix - Vérification Connectivité Internet

## Vue d'Ensemble

Cette solution permet de monitorer la connectivité Internet **sans utiliser ICMP/ping**, en utilisant des vérifications HTTP/HTTPS vers des endpoints publics fiables.

### Avantages

- ✅ **Pas de dépendance ICMP** - Fonctionne même si ping est bloqué par firewall
- ✅ **Vérification applicative réelle** - Teste HTTP/HTTPS comme les applications
- ✅ **Multi-endpoints** - Teste plusieurs services pour éviter faux positifs
- ✅ **Détection dégradation** - Distingue perte totale vs connectivité partielle
- ✅ **Métriques de performance** - Mesure temps de réponse et latence

### Endpoints Testés

Le script vérifie plusieurs endpoints publics fiables:

| Endpoint | Type | Description |
|----------|------|-------------|
| `https://www.cloudflare.com/cdn-cgi/trace` | HTTPS | CDN Cloudflare - Très fiable |
| `https://dns.google/resolve?name=google.com&type=A` | HTTPS | API Google DNS |
| `https://1.1.1.1` | HTTPS | DNS Cloudflare |
| `http://detectportal.firefox.com/success.txt` | HTTP | Détection portail captif Firefox |

### États de Connectivité

| Valeur | État | Description |
|--------|------|-------------|
| `1.0` | **OK** | Au moins 2 endpoints HTTP/HTTPS accessibles |
| `0.5` | **DEGRADED** | DNS fonctionne mais pas HTTP/HTTPS |
| `0.0` | **LOST** | Aucune connectivité (ni HTTP ni DNS) |

### Templates et Compatibilité

Cette solution fournit **deux formats de templates** pour assurer la compatibilité avec toutes les versions Zabbix:

| Fichier | Format | Zabbix Version | Recommandation |
|---------|--------|----------------|----------------|
| `template_internet_connectivity.yaml` | YAML | **7.0+** | ✅ **Recommandé** - Format officiel moderne |
| `template_internet_connectivity.xml` | XML | 6.0 - 6.4 | ⚠️ Compatibilité anciennes versions |

**Pourquoi YAML est préférable (Zabbix 7.0+):**
- Format plus lisible et maintenable
- Support natif des commentaires
- Validation de schéma plus stricte
- Standard recommandé par Zabbix pour les nouvelles installations
- Meilleure intégration avec les outils DevOps (Ansible, GitOps)

**Les deux templates contiennent exactement:**
- 3 items de monitoring (connectivité, performance, DNS)
- 5 triggers avec severités appropriées
- Value mappings pour les états de connectivité
- Documentation complète dans chaque élément
- UUIDs uniques pour éviter les conflits

## Architecture

```
┌─────────────────┐
│  Zabbix Server  │
└────────┬────────┘
         │ Item: internet.connectivity.check
         │ Interval: 60s
         │
┌────────▼────────────────────────────────────┐
│         Zabbix Agent (Host)                 │
│  ┌──────────────────────────────────────┐   │
│  │ UserParameter Configuration          │   │
│  │ /etc/zabbix/zabbix_agentd.d/         │   │
│  │   userparameter_internet.conf        │   │
│  └────────────────┬─────────────────────┘   │
│                   │                          │
│  ┌────────────────▼─────────────────────┐   │
│  │ Script de Vérification               │   │
│  │ /usr/local/bin/                      │   │
│  │   check-internet-connectivity.sh     │   │
│  └────────────────┬─────────────────────┘   │
│                   │                          │
└───────────────────┼──────────────────────────┘
                    │
     ┌──────────────┼──────────────┐
     │              │              │
     ▼              ▼              ▼
┌─────────┐  ┌──────────┐  ┌──────────┐
│Cloudflare│  │Google DNS│  │ Firefox  │
│   CDN    │  │   API    │  │  Portal  │
└─────────┘  └──────────┘  └──────────┘
```

## Architecture Monitoring

### Items Collectés

Le template collecte **8 items** au total :

| Item | Type | Description | Intervalle |
|------|------|-------------|------------|
| **Internet Connectivity Status** | Agent | État connectivité (1/0.5/0) | 60s |
| **DNS Response Time** | Agent | Temps réponse DNS (ms) | 60s |
| **HTTP Response Time (Cloudflare)** | Agent | Temps réponse HTTP (ms) | 60s |
| **Endpoints Successful Count** | Agent | Nombre endpoints OK | 60s |
| **Endpoints Failed Count** | Agent | Nombre endpoints KO | 60s |
| **Endpoints Success Rate** | Agent | Taux de succès (%) | 60s |
| **Response Time (Cloudflare)** | Simple | Temps connexion TCP (s) | 60s |
| **DNS Resolution Test** | Simple | Test résolution DNS | 120s |

### Triggers Configurés

| Nom | Priorité | Condition | Description |
|-----|----------|-----------|-------------|
| Internet Connectivity: LOST | HIGH | `last()=0` | Aucune connectivité |
| Internet Connectivity: DEGRADED | WARNING | `last()<1 and last()>0` | Connectivité partielle |
| Internet Response Time: HIGH | WARNING | `avg(5m)>2s` | Latence TCP élevée |
| DNS Response Time: HIGH | WARNING | `avg(5m)>200ms` | Latence DNS élevée |
| HTTP Response Time: HIGH | WARNING | `avg(5m)>500ms` | Latence HTTP élevée |
| Endpoints Success Rate: LOW | WARNING | `last()<50%` | Moins de 50% endpoints OK |
| No Data | WARNING | `nodata(5m)=1` | Collecte interrompue |
| Status Degradation Detected | INFO | `change()<0` | Changement d'état négatif |

## Installation

### Prérequis

```bash
# Sur le serveur à monitorer
apt-get update
apt-get install -y curl zabbix-agent2 bc

# Optionnel mais recommandé pour métriques DNS complètes
apt-get install -y dnsutils  # Pour dig (Debian/Ubuntu)
# OU
yum install -y bind-utils    # Pour dig (RHEL/CentOS)
```

### Étape 1: Installation des Scripts

```bash
# Copier tous les scripts de vérification
sudo cp scripts/check-internet-connectivity.sh /usr/local/bin/
sudo cp scripts/check-dns-response-time.sh /usr/local/bin/
sudo cp scripts/check-http-response-time.sh /usr/local/bin/
sudo cp scripts/check-internet-endpoints-stats.sh /usr/local/bin/

# Rendre tous les scripts exécutables
sudo chmod +x /usr/local/bin/check-*.sh

# Tester le script principal
VERBOSE=1 /usr/local/bin/check-internet-connectivity.sh 5

# Tester le script de métriques DNS
/usr/local/bin/check-dns-response-time.sh 8.8.8.8 google.com

# Tester le script de métriques HTTP
/usr/local/bin/check-http-response-time.sh "https://www.cloudflare.com/cdn-cgi/trace" 5

# Tester les statistiques endpoints
OUTPUT_FORMAT=json /usr/local/bin/check-internet-endpoints-stats.sh 5
```

**Sortie attendue:**
```
Démarrage vérification connectivité Internet...
Timeout: 5s, Endpoints: 4, Requis: 2

Vérification: https://www.cloudflare.com/cdn-cgi/trace
✓ https://www.cloudflare.com/cdn-cgi/trace - HTTP 200
Vérification: https://dns.google/resolve?name=google.com&type=A
✓ https://dns.google/resolve?name=google.com&type=A - HTTP 200

Résultat: 2/4 endpoints accessibles
✓ Connectivité Internet: OK
1
```

### Étape 2: Configuration Zabbix Agent

```bash
# Copier la configuration UserParameter
sudo cp monitoring/zabbix/configs/userparameter_internet.conf \
    /etc/zabbix/zabbix_agentd.d/

# Vérifier les permissions
sudo chown root:root /etc/zabbix/zabbix_agentd.d/userparameter_internet.conf
sudo chmod 644 /etc/zabbix/zabbix_agentd.d/userparameter_internet.conf

# Redémarrer Zabbix Agent
sudo systemctl restart zabbix-agent

# Vérifier le statut
sudo systemctl status zabbix-agent
```

### Étape 3: Test depuis Zabbix Server

```bash
# Depuis le serveur Zabbix, tester la collecte

# Test connectivité principale
zabbix_get -s <IP_AGENT> -k internet.connectivity.check
# Sortie attendue: 1 (ou 0.5 ou 0)

# Test temps de réponse DNS
zabbix_get -s <IP_AGENT> -k 'internet.dns.response_time[8.8.8.8,google.com]'
# Sortie attendue: nombre en ms (ex: 45.123) ou -1 si erreur

# Test temps de réponse HTTP
zabbix_get -s <IP_AGENT> -k 'internet.http.response_time[https://www.cloudflare.com/cdn-cgi/trace,5]'
# Sortie attendue: nombre en ms (ex: 98.456) ou -1 si erreur

# Test nombre d'endpoints OK
zabbix_get -s <IP_AGENT> -k internet.endpoints.successful
# Sortie attendue: 0-4

# Test taux de succès
zabbix_get -s <IP_AGENT> -k internet.endpoints.success_rate
# Sortie attendue: 0.00-100.00
```

### Étape 4: Import du Template Zabbix

#### Templates Disponibles

Deux formats sont fournis selon votre version Zabbix:

| Version Zabbix | Format | Fichier |
|----------------|--------|---------|
| **7.0+** (recommandé) | YAML | `template_internet_connectivity.yaml` |
| 6.0 - 6.4 | XML | `template_internet_connectivity.xml` |

**Note:** Le template YAML est la version officielle pour Zabbix 7.0 et versions ultérieures. Utilisez le XML uniquement si vous êtes sur une version antérieure (6.x).

#### Import du Template

1. **Interface Web Zabbix**
   - Aller dans: `Data collection` → `Templates` (ou `Configuration` → `Templates` sur anciennes versions)
   - Cliquer sur: `Import`
   - Sélectionner le fichier selon votre version:
     - **Zabbix 7.0+:** `monitoring/zabbix/templates/template_internet_connectivity.yaml`
     - **Zabbix 6.x:** `monitoring/zabbix/templates/template_internet_connectivity.xml`
   - Cliquer sur: `Import`

2. **Lier le Template à un Host**
   - Aller dans: `Data collection` → `Hosts` (ou `Configuration` → `Hosts`)
   - Sélectionner votre host
   - Onglet `Templates`
   - Cliquer `Select` et choisir: `Template Internet Connectivity`
   - Cliquer `Update`

3. **Vérifier la Collecte**
   - Aller dans: `Monitoring` → `Latest data`
   - Filtrer par votre host
   - Vérifier l'item: `Internet Connectivity Status`
   - La première valeur devrait apparaître dans ~1 minute

## Configuration

### Variables d'Environnement

Le script supporte ces variables d'environnement:

```bash
# Timeout en secondes (défaut: 5)
export TIMEOUT=10

# Mode verbeux (défaut: 0)
export VERBOSE=1

# Exemple d'exécution avec variables
TIMEOUT=10 VERBOSE=1 /usr/local/bin/check-internet-connectivity.sh
```

### Personnalisation des Endpoints

Éditer le script `/usr/local/bin/check-internet-connectivity.sh`:

```bash
# Modifier les endpoints testés
declare -a ENDPOINTS=(
    "https://www.cloudflare.com/cdn-cgi/trace"
    "https://dns.google/resolve?name=google.com&type=A"
    "https://1.1.1.1"
    "http://detectportal.firefox.com/success.txt"
    # Ajouter vos propres endpoints
    "https://votre-service-interne.example.com/health"
)

# Modifier le nombre de succès requis (défaut: 2)
REQUIRED_SUCCESS=3
```

### Ajustement de l'Intervalle de Collecte

Dans Zabbix:
1. `Configuration` → `Templates` → `Template Internet Connectivity`
2. Items → `Internet Connectivity Status`
3. Modifier `Update interval` (défaut: `60s`)
4. Valeurs recommandées: `30s` à `300s`

## Triggers Configurés

### 1. Internet Connectivity LOST (HIGH)

**Condition:** `last()=0`

Aucune connectivité Internet détectée.

**Actions recommandées:**
- Vérifier le lien WAN/Internet physique
- Vérifier la configuration réseau (`ip route`, `ip addr`)
- Vérifier les règles firewall sortantes
- Vérifier la passerelle par défaut

### 2. Internet Connectivity DEGRADED (WARNING)

**Condition:** `last()<1 and last()>0`

Connectivité partielle (DNS OK mais pas HTTP).

**Actions recommandées:**
- Vérifier filtrage HTTP/HTTPS sortant
- Vérifier configuration proxy si utilisé
- Vérifier la bande passante disponible
- Analyser les logs firewall

### 3. Internet Connectivity Check - No Data (WARNING)

**Condition:** `nodata(5m)=1`

Aucune donnée reçue depuis 5 minutes.

**Actions recommandées:**
- Vérifier que Zabbix Agent tourne: `systemctl status zabbix-agent`
- Vérifier les logs: `journalctl -u zabbix-agent -n 50`
- Tester manuellement: `sudo -u zabbix /usr/local/bin/check-internet-connectivity.sh`
- Vérifier permissions du script

### 4. Internet Response Time High (WARNING)

**Condition:** `avg(5m)>2`

Latence élevée (moyenne > 2 secondes sur 5 minutes).

**Actions recommandées:**
- Vérifier la charge du lien Internet
- Analyser le trafic réseau (`iftop`, `nethogs`)
- Vérifier QoS et priorités
- Contacter le provider si persistant

## Troubleshooting

### Le script retourne toujours 0

**Diagnostic:**
```bash
# Test manuel en mode verbeux
sudo -u zabbix VERBOSE=1 /usr/local/bin/check-internet-connectivity.sh 10
```

**Causes possibles:**
1. Firewall bloque HTTP/HTTPS sortant
   ```bash
   # Tester manuellement
   curl -v https://www.cloudflare.com/cdn-cgi/trace
   ```

2. Proxy requis mais non configuré
   ```bash
   # Définir proxy si nécessaire
   export http_proxy=http://proxy.example.com:8080
   export https_proxy=http://proxy.example.com:8080
   ```

3. Résolution DNS échoue
   ```bash
   # Tester DNS
   dig google.com @8.8.8.8
   nslookup google.com 8.8.8.8
   ```

### Zabbix Agent ne récupère pas la valeur

**Diagnostic:**
```bash
# Vérifier configuration agent
grep -r "internet.connectivity" /etc/zabbix/zabbix_agentd.d/

# Tester depuis serveur Zabbix
zabbix_get -s <IP_AGENT> -k internet.connectivity.check

# Vérifier logs agent
tail -f /var/log/zabbix/zabbix_agentd.log
```

**Solutions:**
```bash
# Vérifier que UserParameter est chargé
zabbix_agentd -t internet.connectivity.check

# Redémarrer agent après changement config
systemctl restart zabbix-agent
```

### Permissions refusées

**Diagnostic:**
```bash
# Vérifier permissions script
ls -l /usr/local/bin/check-internet-connectivity.sh

# Tester en tant qu'utilisateur zabbix
sudo -u zabbix /usr/local/bin/check-internet-connectivity.sh
```

**Solutions:**
```bash
# Corriger permissions
sudo chmod +x /usr/local/bin/check-internet-connectivity.sh
sudo chown root:root /usr/local/bin/check-internet-connectivity.sh

# Si problème SELinux
sudo chcon -t bin_t /usr/local/bin/check-internet-connectivity.sh
```

### Curl non trouvé

**Solution:**
```bash
# Installer curl
apt-get install -y curl     # Debian/Ubuntu
yum install -y curl         # RHEL/CentOS
```

## Monitoring Avancé

### Dashboard Grafana

Créer un dashboard avec ces requêtes Zabbix:

```sql
-- État connectivité (gauge)
SELECT
  $__timeGroup(clock, $__interval),
  AVG(value) as "Connectivité"
FROM history
WHERE
  itemid = (SELECT itemid FROM items WHERE key_ = 'internet.connectivity.check')
  AND $__timeFilter(clock)
GROUP BY 1
ORDER BY 1

-- Temps de réponse (graph)
SELECT
  $__timeGroup(clock, $__interval),
  AVG(value) as "Latence (s)"
FROM history
WHERE
  itemid = (SELECT itemid FROM items WHERE key_ = 'net.tcp.service.perf[http,www.cloudflare.com,80]')
  AND $__timeFilter(clock)
GROUP BY 1
ORDER BY 1
```

### Alertes Email/SMS

Configuration dans Zabbix:

1. `Administration` → `Media types`
2. Configurer Email ou SMS
3. `Configuration` → `Actions` → `Trigger actions`
4. Créer action pour triggers "Internet Connectivity"

### Intégration avec Autres Services

**Webhook vers Slack:**
```json
{
  "text": "🔴 Alerte Zabbix: {TRIGGER.NAME}",
  "attachments": [{
    "color": "danger",
    "fields": [
      {"title": "Host", "value": "{HOST.NAME}", "short": true},
      {"title": "Severity", "value": "{TRIGGER.SEVERITY}", "short": true},
      {"title": "Status", "value": "{TRIGGER.STATUS}", "short": true},
      {"title": "Time", "value": "{EVENT.DATE} {EVENT.TIME}", "short": true}
    ]
  }]
}
```

## Métriques et SLA

### Calcul SLA Mensuel

```sql
-- Disponibilité Internet sur 30 jours
SELECT
  (SUM(CASE WHEN value = 1 THEN 1 ELSE 0 END) * 100.0 / COUNT(*)) as uptime_percent
FROM history
WHERE
  itemid = (SELECT itemid FROM items WHERE key_ = 'internet.connectivity.check')
  AND clock > UNIX_TIMESTAMP(DATE_SUB(NOW(), INTERVAL 30 DAY))
```

### Reporting Automatique

Script bash pour rapport hebdomadaire:

```bash
#!/bin/bash
# weekly-internet-report.sh

WEEK_AGO=$(date -d '7 days ago' +%s)
NOW=$(date +%s)

# Requête vers API Zabbix
curl -X POST https://zabbix.example.com/api_jsonrpc.php \
  -H "Content-Type: application/json" \
  -d "{
    \"jsonrpc\": \"2.0\",
    \"method\": \"history.get\",
    \"params\": {
      \"itemids\": \"12345\",
      \"time_from\": \"$WEEK_AGO\",
      \"time_till\": \"$NOW\"
    },
    \"id\": 1,
    \"auth\": \"YOUR_AUTH_TOKEN\"
  }" | jq '.result'
```

## Références

### Documentation Officielle

- [Zabbix UserParameters](https://www.zabbix.com/documentation/current/en/manual/config/items/userparameters)
- [Zabbix External Checks](https://www.zabbix.com/documentation/current/en/manual/config/items/itemtypes/external)
- [Zabbix Triggers](https://www.zabbix.com/documentation/current/en/manual/config/triggers)

### Endpoints Publics Utilisés

- [Cloudflare CDN Trace](https://www.cloudflare.com/cdn-cgi/trace) - Service de diagnostic Cloudflare
- [Google DNS API](https://developers.google.com/speed/public-dns/docs/doh) - API DNS over HTTPS
- [Firefox Captive Portal](https://support.mozilla.org/en-US/kb/captive-portal) - Détection portail captif

## Support

Pour toute question ou problème:

1. Vérifier ce README
2. Consulter les logs: `/var/log/zabbix/zabbix_agentd.log`
3. Tester manuellement le script en mode verbeux
4. Ouvrir une issue sur le projet GitHub

---

**Version:** 1.0
**Date:** 2025-11-21
**Auteur:** Pomeguac Project
**Licence:** MIT
