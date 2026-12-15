# Guide - Monitoring Sites Personnalisés

## Vue d'Ensemble

Ce guide explique comment monitorer les temps de réponse de **vos propres sites** (intranet, applications internes, APIs) en plus des endpoints publics par défaut.

## Méthode Rapide - Items Individuels

### 1. Créer un Item dans Zabbix

**Interface Web → Configuration → Hosts → [Votre Host] → Items → Create item**

**Configuration:**
```
Name: Mon Site - Temps de Réponse
Type: Zabbix agent
Key: custom.http.response_time[https://mon-site.com,5]
Type of information: Numeric (float)
Units: ms
Update interval: 1m
History storage period: 7d
Trend storage period: 90d
```

**Trigger associé (optionnel):**
```
Name: Mon Site - Response Time HIGH
Expression: avg(/[Host]/custom.http.response_time[https://mon-site.com,5],5m)>500
Severity: Warning
```

### 2. Exemples d'URLs à Monitorer

#### Services Internes
```bash
# Portail principal
custom.http.response_time[https://portail.example.com,5]

# GLPI
custom.http.response_time[https://glpi.example.com,5]

# Nextcloud
custom.http.response_time[https://nextcloud.example.com,5]

# Wiki
custom.http.response_time[https://wiki.example.com,5]

# Zabbix (auto-monitoring)
custom.http.response_time[https://zabbix.example.com,5]
```

#### APIs et Services Externes
```bash
# API REST interne
custom.http.response_time[https://api.example.com/health,5]

# Service cloud critique
custom.http.response_time[https://service-cloud.provider.com/status,5]

# Load balancer health check
custom.http.response_time[https://lb.example.com/_health,5]
```

#### Endpoints de Santé (Health Checks)
```bash
# Format courant pour APIs modernes
custom.http.response_time[https://api.example.com/v1/health,5]
custom.http.response_time[https://api.example.com/healthz,5]
custom.http.response_time[https://api.example.com/ping,5]
```

## Méthode Avancée - Raccourcis UserParameter

Si vous monitorez **les mêmes sites sur plusieurs serveurs**, créez des raccourcis.

### 1. Éditer la Configuration Agent

**Fichier:** `/etc/zabbix/zabbix_agent2.d/userparameter_custom_sites.conf`

```bash
# Site 1: Portail
UserParameter=site.portail.response_time,/usr/local/bin/check-http-response-time.sh "https://portail.example.com" 5

# Site 2: GLPI
UserParameter=site.glpi.response_time,/usr/local/bin/check-http-response-time.sh "https://glpi.example.com" 5

# Site 3: API principale
UserParameter=site.api.response_time,/usr/local/bin/check-http-response-time.sh "https://api.example.com/health" 5
```

**Redémarrer l'agent:**
```bash
sudo systemctl restart zabbix-agent2
```

### 2. Tester depuis le Serveur Zabbix

```bash
zabbix_get -s <IP_AGENT> -k site.portail.response_time
zabbix_get -s <IP_AGENT> -k site.glpi.response_time
zabbix_get -s <IP_AGENT> -k site.api.response_time
```

### 3. Créer Items avec les Raccourcis

**Configuration Item:**
```
Name: Portail - Temps de Réponse
Key: site.portail.response_time
Type: Zabbix agent
Type of information: Numeric (float)
Units: ms
```

## Script de Test Multi-Sites

Pour tester plusieurs sites rapidement avant de créer les items Zabbix :

### Utilisation

```bash
# Éditer la liste des sites
nano /home/user/pomeguac/scripts/test-multiple-sites.sh

# Modifier la section SITES
declare -A SITES=(
    ["Portail"]="https://portail.example.com"
    ["GLPI"]="https://glpi.example.com"
    ["Nextcloud"]="https://nextcloud.example.com"
    ["API"]="https://api.example.com/health"
)

# Exécuter
./scripts/test-multiple-sites.sh
```

### Sortie Exemple

```
========================================
Test Temps de Réponse HTTP - Multiple Sites
Timeout: 5s
========================================

Testing Portail... 85.234 ms (excellent)
Testing GLPI... 123.456 ms (bon)
Testing Nextcloud... 287.654 ms (bon)
Testing API... 432.123 ms (acceptable)

========================================
Test terminé
========================================
```

## Template Zabbix pour Services Internes

Pour monitorer un ensemble standard de services sur plusieurs hosts :

### 1. Créer un Template

**Data collection → Templates → Create template**

```
Template name: Template Internal Services Monitoring
Groups: Templates/Applications
```

### 2. Ajouter les Items

**Template → Items → Create item**

**Item 1 - Portail:**
```
Name: Service - Portail Response Time
Type: Zabbix agent
Key: custom.http.response_time[https://portail.{HOST.DNS},5]
Type of information: Numeric (float)
Units: ms
Update interval: 1m
```

**Item 2 - GLPI:**
```
Name: Service - GLPI Response Time
Key: custom.http.response_time[https://glpi.{HOST.DNS},5]
Type of information: Numeric (float)
Units: ms
```

**Note:** `{HOST.DNS}` sera remplacé automatiquement par le DNS du host.

### 3. Ajouter les Triggers

**Trigger 1 - Portail Slow:**
```
Name: Service Portail - Response Time HIGH
Expression: avg(/Template Internal Services Monitoring/custom.http.response_time[https://portail.{HOST.DNS},5],5m)>500
Priority: Warning
```

**Trigger 2 - Portail Down:**
```
Name: Service Portail - UNREACHABLE
Expression: last(/Template Internal Services Monitoring/custom.http.response_time[https://portail.{HOST.DNS},5])=-1
Priority: High
```

### 4. Lier aux Hosts

**Configuration → Hosts → [Votre Host] → Templates → Add**

Sélectionner: `Template Internal Services Monitoring`

## Bonnes Pratiques

### Choix des Endpoints

✅ **Bon:**
- Pages de santé dédiées (`/health`, `/healthz`, `/ping`)
- Endpoints légers et rapides
- URLs stables (pas de redirections multiples)
- Chemins racine ou pages simples

❌ **À Éviter:**
- Pages lourdes avec beaucoup de ressources
- Endpoints nécessitant authentification complexe
- URLs qui changent fréquemment
- Requêtes POST avec données

### Intervalles de Collecte

| Type de Service | Intervalle Recommandé | Justification |
|-----------------|----------------------|---------------|
| Services critiques | 30s - 1m | Détection rapide |
| Services standards | 1m - 2m | Équilibre perf/coût |
| Services non-critiques | 5m - 10m | Réduit la charge |
| Services externes | 2m - 5m | Évite rate limiting |

### Timeouts

| Latence Attendue | Timeout Recommandé |
|------------------|-------------------|
| < 100ms (LAN) | 5s |
| 100-300ms (WAN) | 10s |
| > 300ms (International) | 15s |
| Sites lents connus | 20-30s |

### Seuils d'Alerte

**Triggers suggérés:**

```bash
# WARNING - Latence élevée
avg(5m) > 500ms      # Services internes
avg(5m) > 1000ms     # Services externes

# HIGH - Service inaccessible
last() = -1          # Timeout ou erreur

# INFO - Dégradation détectée
change() > 200       # Augmentation soudaine de 200ms
```

## Monitoring Multi-Datacenter

Si vous avez plusieurs datacenters ou sites distants :

### Créer des Hosts par Localisation

```
Host: Proxy-Paris
  Item: custom.http.response_time[https://api.example.com,5]

Host: Proxy-Lyon
  Item: custom.http.response_time[https://api.example.com,5]

Host: Proxy-Marseille
  Item: custom.http.response_time[https://api.example.com,5]
```

### Dashboard Comparatif

**Graph "Latence API par Site":**
- Ligne 1: Proxy-Paris → API
- Ligne 2: Proxy-Lyon → API
- Ligne 3: Proxy-Marseille → API

Permet de détecter:
- Problèmes réseau locaux vs globaux
- Différences de performance géographique
- Impact des changements d'infrastructure

## Troubleshooting

### Item retourne toujours -1

**Causes possibles:**
1. Firewall bloque connexions sortantes HTTPS (port 443)
2. Résolution DNS échoue
3. Certificat SSL invalide
4. Timeout trop court

**Tests:**
```bash
# Test manuel depuis l'agent
curl -v https://votre-site.com

# Test DNS
dig votre-site.com

# Test UserParameter
sudo -u zabbix /usr/local/bin/check-http-response-time.sh "https://votre-site.com" 5

# Test depuis Zabbix server
zabbix_get -s <IP_AGENT> -k 'custom.http.response_time[https://votre-site.com,5]'
```

### Valeurs incohérentes

**Si les temps varient énormément:**
- Augmenter l'intervalle de collecte
- Utiliser `avg(5m)` dans les triggers au lieu de `last()`
- Vérifier la charge du serveur cible
- Analyser les patterns (heure de pointe, batch jobs)

### SSL/TLS Issues

**Si erreur certificat:**
```bash
# Option 1: Utiliser HTTP (si possible)
custom.http.response_time[http://site-interne.local,5]

# Option 2: Le script curl accepte par défaut les certificats auto-signés
# Mais vérifier que curl est configuré correctement
```

## Exemples Complets

### Exemple 1: Monitoring Portail Intranet

**UserParameter:**
```bash
UserParameter=portail.response_time,/usr/local/bin/check-http-response-time.sh "https://intranet.example.com" 5
```

**Item Zabbix:**
```
Name: Intranet - Response Time
Key: portail.response_time
Units: ms
Update interval: 1m
```

**Triggers:**
```
1. Response Time > 500ms (WARNING)
2. Response Time > 1000ms (AVERAGE)
3. Not Responding / -1 (HIGH)
```

### Exemple 2: Monitoring API REST

**UserParameter:**
```bash
UserParameter=api.health.response_time,/usr/local/bin/check-http-response-time.sh "https://api.example.com/v1/health" 5
```

**Item + Dependent Items:**
```
Main Item: api.health.response_time
  → Trigger 1: Response > 200ms (WARNING)
  → Trigger 2: Response > 500ms (HIGH)
  → Trigger 3: Not Responding (DISASTER)
```

### Exemple 3: Monitoring SaaS Externe

**Item:**
```
Name: Office 365 - Response Time
Key: custom.http.response_time[https://portal.office.com,10]
Units: ms
Update interval: 5m
```

**Note:** Intervalle plus long pour éviter rate limiting.

---

**Fichiers de configuration:**
- `monitoring/zabbix/configs/userparameter_custom_sites.conf`
- `scripts/test-multiple-sites.sh`

**Support:** Voir `monitoring/zabbix/README.md`
