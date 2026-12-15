# Changelog - Internet Connectivity Monitoring

## Version 2.0 - 2025-11-23

### 🎯 Objectif
Amélioration majeure du monitoring de connectivité Internet avec ajout de métriques détaillées de performance (temps de réponse DNS et HTTP).

### ✨ Nouvelles Fonctionnalités

#### 1. Métriques de Performance

**Scripts ajoutés:**
- `check-dns-response-time.sh` - Mesure temps de réponse DNS en millisecondes
- `check-http-response-time.sh` - Mesure temps de réponse HTTP en millisecondes
- `check-internet-endpoints-stats.sh` - Statistiques complètes sur tous les endpoints

**Nouveaux UserParameters:**
```bash
internet.dns.response_time[server,domain]      # Temps DNS en ms
internet.http.response_time[url,timeout]       # Temps HTTP en ms
internet.endpoints.successful                  # Nombre endpoints OK
internet.endpoints.failed                      # Nombre endpoints KO
internet.endpoints.success_rate                # Taux de succès %
```

#### 2. Items Zabbix Ajoutés (5 nouveaux)

| Item | Key | Type | Unité | Trends |
|------|-----|------|-------|--------|
| Internet - DNS Response Time | `internet.dns.response_time[8.8.8.8,google.com]` | FLOAT | ms | 90d |
| Internet - HTTP Response Time (Cloudflare) | `internet.http.response_time[https://...]` | FLOAT | ms | 90d |
| Internet - Endpoints Successful Count | `internet.endpoints.successful` | UNSIGNED | - | 90d |
| Internet - Endpoints Failed Count | `internet.endpoints.failed` | UNSIGNED | - | 90d |
| Internet - Endpoints Success Rate | `internet.endpoints.success_rate` | FLOAT | % | 90d |

**Total items:** 8 (3 existants + 5 nouveaux)

#### 3. Triggers Ajoutés (3 nouveaux)

| Trigger | Priorité | Expression | Seuil |
|---------|----------|------------|-------|
| Internet DNS Response Time: HIGH | WARNING | `avg(5m)>200` | >200ms |
| Internet HTTP Response Time: HIGH | WARNING | `avg(5m)>500` | >500ms |
| Internet Endpoints Success Rate: LOW | WARNING | `last()<50` | <50% |

**Total triggers:** 8 (5 existants + 3 nouveaux)

### 🔧 Modifications Techniques

#### Script Principal (`check-internet-connectivity.sh`)
**Avant:**
```bash
# Arrêt après 2 succès (optimisation)
if [ "$SUCCESS_COUNT" -ge "$REQUIRED_SUCCESS" ]; then
    break
fi
```

**Après:**
```bash
# Teste TOUS les endpoints pour collecter les métriques
for endpoint in "${ENDPOINTS[@]}"; do
    if check_endpoint "$endpoint"; then
        ((SUCCESS_COUNT++))
    fi
done
```

**Raison:** Collecte complète des métriques de tous les endpoints pour statistiques précises.

#### Configuration UserParameter
**Avant:** 1 UserParameter (connectivité)
**Après:** 6 UserParameters (connectivité + 5 métriques)

### 📊 Valeurs Métriques Typiques

#### DNS Response Time
- **< 50ms** : Excellent
- **50-100ms** : Bon
- **100-200ms** : Acceptable
- **> 200ms** : Dégradé ⚠️
- **-1** : Erreur/Timeout

#### HTTP Response Time
- **< 100ms** : Excellent
- **100-300ms** : Bon
- **300-500ms** : Acceptable
- **> 500ms** : Dégradé ⚠️
- **-1** : Erreur/Timeout

#### Endpoints Success Rate
- **100%** : Tous OK (4/4)
- **75%** : Un échec (3/4)
- **50%** : Deux échecs (2/4) ⚠️
- **< 50%** : Critique 🔴

### 📦 Prérequis Ajoutés

**Obligatoires:**
- `bc` - Calculs en virgule flottante pour temps de réponse

**Optionnels (recommandés):**
- `dnsutils` (Debian/Ubuntu) ou `bind-utils` (RHEL/CentOS)
  - Fournit `dig` pour métriques DNS précises
  - Fallback sur `nslookup` ou `host` si indisponible

### 📝 Installation/Mise à Jour

```bash
# 1. Installer les nouveaux scripts
sudo cp scripts/check-dns-response-time.sh /usr/local/bin/
sudo cp scripts/check-http-response-time.sh /usr/local/bin/
sudo cp scripts/check-internet-endpoints-stats.sh /usr/local/bin/
sudo chmod +x /usr/local/bin/check-*.sh

# 2. Mettre à jour le script principal
sudo cp scripts/check-internet-connectivity.sh /usr/local/bin/
sudo chmod +x /usr/local/bin/check-internet-connectivity.sh

# 3. Mettre à jour UserParameter
sudo cp monitoring/zabbix/configs/userparameter_internet.conf \
    /etc/zabbix/zabbix_agent2.d/
sudo systemctl restart zabbix-agent2

# 4. Réimporter le template dans Zabbix
# Interface Web → Data collection → Templates → Import
# Fichier: monitoring/zabbix/templates/template_internet_connectivity.yaml
```

### ✅ Tests de Validation

```bash
# Test connectivité principale
zabbix_get -s <HOST> -k internet.connectivity.check
# Attendu: 1 ou 0.5 ou 0

# Test temps de réponse DNS
zabbix_get -s <HOST> -k 'internet.dns.response_time[8.8.8.8,google.com]'
# Attendu: 45.123 (ms) ou -1 si erreur

# Test temps de réponse HTTP
zabbix_get -s <HOST> -k 'internet.http.response_time[https://www.cloudflare.com/cdn-cgi/trace,5]'
# Attendu: 98.456 (ms) ou -1 si erreur

# Test statistiques
zabbix_get -s <HOST> -k internet.endpoints.successful
# Attendu: 0-4

zabbix_get -s <HOST> -k internet.endpoints.success_rate
# Attendu: 0.00-100.00
```

### 📈 Impact sur les Performances

**Charge CPU:**
- Avant: ~0.5s pour 2 endpoints (early-exit)
- Après: ~1.5s pour 4 endpoints (tous testés)
- Impact: +1s par collecte (toutes les 60s)

**Charge Réseau:**
- Avant: 2-4 requêtes HTTP par minute
- Après: 4 requêtes HTTP par minute (constant)
- Impact: Négligeable

**Stockage Zabbix:**
- Items supplémentaires: 5 items × 7 jours × 1440 collectes/jour
- Trends: 5 items × 90 jours
- Impact: ~40 MB par host sur 90 jours (estimé)

### 🔍 Cas d'Usage

#### Monitoring Standard
Utiliser tous les items pour une vision complète :
- État connectivité (OK/DEGRADED/LOST)
- Performance DNS et HTTP
- Taux de disponibilité endpoints

#### Troubleshooting
En cas d'alerte, consulter dans l'ordre :
1. `internet.connectivity.check` - État global
2. `internet.endpoints.success_rate` - Taux de succès
3. `internet.endpoints.successful/failed` - Détail succès/échecs
4. `internet.http.response_time` - Performance HTTP
5. `internet.dns.response_time` - Performance DNS

#### Graphiques Recommandés
- Graph 1: Connectivité (1/0.5/0) + Success Rate (%)
- Graph 2: HTTP Response Time (ms) + DNS Response Time (ms)
- Graph 3: Endpoints Successful vs Failed (stack)

### 🐛 Corrections de Bugs

**Issue:** Script retournait chaîne vide avec `set -eo pipefail`
**Fix:** Changé en `set -o pipefail` (ligne 12)
**Impact:** Script retourne toujours une valeur numérique

**Issue:** Early-exit empêchait collecte métriques complètes
**Fix:** Suppression du `break` après 2 succès (ligne 138)
**Impact:** Tous les endpoints sont maintenant testés

### 📖 Documentation

**Fichiers ajoutés:**
- `monitoring/zabbix/VERIFICATION.md` - Guide de vérification post-installation
- `monitoring/zabbix/CHANGELOG.md` - Ce fichier

**Fichiers mis à jour:**
- `monitoring/zabbix/README.md` - Architecture et installation
- `monitoring/zabbix/configs/userparameter_internet.conf` - 6 UserParameters
- `monitoring/zabbix/templates/template_internet_connectivity.yaml` - 5 items + 3 triggers

### 🔗 Commits Associés

- `e14d247` - Enhancement: Ajout métriques détaillées et temps de réponse
- `1e0d751` - Fix: Script retour valeur avec pipefail
- `702efff` - Fix: Documentation UserParameter pour Zabbix Agent 2
- `13b6b56` - Fix: Type d'item EXTERNAL → Agent passif

---

## Version 1.0 - 2025-11-21

### Fonctionnalités Initiales

- Script de vérification connectivité Internet sans ICMP/ping
- Test de 4 endpoints publics fiables
- Template Zabbix YAML et XML
- 3 items de base (connectivité, TCP perf, DNS test)
- 5 triggers de surveillance
- Documentation complète

**Commits:**
- `b41e6eb` - Fix: Simplification UserParameter - support Zabbix Agent 2
- `865f7f2` - Fix: Trends=0 pour item DNS de type CHAR
- `67bce95` - Fix: Suppression preprocessing TRIM avec paramètre vide

---

**Auteur:** Pomeguac Project
**License:** MIT
**Support:** Voir monitoring/zabbix/README.md
