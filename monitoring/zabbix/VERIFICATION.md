# Guide de Vérification - Sonde Internet Connectivity

## Statut Actuel

✅ **Script de vérification** - Fonctionnel et testé
✅ **Templates Zabbix** - YAML (7.0+) et XML (6.x) disponibles
✅ **Configuration UserParameter** - Prête pour Zabbix Agent 2
✅ **Documentation** - Complète et à jour

## Étapes de Vérification Finale

### 1. Vérifier l'installation du script

```bash
# Vérifier que le script est installé et exécutable
ls -l /usr/local/bin/check-internet-connectivity.sh

# Devrait afficher:
# -rwxr-xr-x 1 root root 5XXX ... /usr/local/bin/check-internet-connectivity.sh
```

### 2. Tester le script en tant qu'utilisateur zabbix

```bash
# Test standard (silencieux)
sudo -u zabbix /usr/local/bin/check-internet-connectivity.sh 5

# Devrait retourner: 1 (ou 0.5 ou 0)

# Test verbeux pour debug
sudo -u zabbix VERBOSE=1 /usr/local/bin/check-internet-connectivity.sh 5

# Devrait afficher tous les checks et retourner 1
```

### 3. Vérifier la configuration Zabbix Agent

```bash
# Vérifier que le UserParameter est chargé
grep -r "internet.connectivity" /etc/zabbix/zabbix_agent2.d/

# Devrait afficher:
# /etc/zabbix/zabbix_agent2.d/userparameter_internet.conf:UserParameter=internet.connectivity.check,/usr/local/bin/check-internet-connectivity.sh 5

# Vérifier que l'agent tourne
systemctl status zabbix-agent2

# Devrait afficher: active (running)
```

### 4. Tester depuis le serveur Zabbix

```bash
# Depuis le serveur Zabbix, tester la collecte
zabbix_get -s <IP_AGENT> -k internet.connectivity.check

# Devrait retourner: 1 (ou 0.5 ou 0)
# Si timeout ou erreur: vérifier firewall entre serveur et agent
```

### 5. Vérifier dans l'interface Zabbix

#### a. Import du template (si pas déjà fait)

1. **Interface Web Zabbix** → `Data collection` → `Templates`
2. Cliquer sur `Import`
3. Sélectionner le fichier:
   - **Zabbix 7.0+**: `monitoring/zabbix/templates/template_internet_connectivity.yaml`
   - **Zabbix 6.x**: `monitoring/zabbix/templates/template_internet_connectivity.xml`
4. Cliquer `Import`

#### b. Lier le template à l'host

1. `Data collection` → `Hosts`
2. Sélectionner votre host (ex: matrix)
3. Onglet `Templates`
4. `Select` → Chercher `Template Internet Connectivity`
5. `Add` puis `Update`

#### c. Vérifier la collecte de données

1. `Monitoring` → `Latest data`
2. Filtrer par votre host
3. Chercher l'item: **Internet Connectivity Status**
4. Vérifier que:
   - Une valeur apparaît (1, 0.5 ou 0)
   - Le timestamp est récent (< 1 minute)
   - La valeur mappée s'affiche: "OK - Full Connectivity" (pour 1)

### 6. Vérifier les triggers

```bash
# Monitoring → Problems
# Vérifier qu'il n'y a pas de problème si la connectivité est OK

# Pour tester un trigger (simulation):
# 1. Bloquer temporairement le trafic HTTPS sortant avec iptables
sudo iptables -A OUTPUT -p tcp --dport 443 -j DROP

# 2. Attendre 1-2 minutes (délai de collecte)
# 3. Vérifier que le trigger "Internet Connectivity: LOST" se déclenche

# 4. Restaurer
sudo iptables -D OUTPUT -p tcp --dport 443 -j DROP

# 5. Vérifier que le trigger passe à OK après 1-2 minutes
```

## Résultats Attendus

### Test Script Direct

```bash
root@matrix:~# /usr/local/bin/check-internet-connectivity.sh 5
1
```

### Test avec VERBOSE=1

```bash
root@matrix:~# VERBOSE=1 /usr/local/bin/check-internet-connectivity.sh 5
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

### Test zabbix_get

```bash
[zabbix-server]$ zabbix_get -s 10.0.1.50 -k internet.connectivity.check
1
```

### Interface Zabbix - Latest Data

```
Item Name: Internet Connectivity Status
Last Value: 1
Last Check: 2025-11-23 14:30:00
Mapped Value: OK - Full Connectivity
Graph: [Montrant 1.0 constant si stable]
```

## Troubleshooting

### Problème: Script retourne chaîne vide

**Diagnostic:**
```bash
sudo -u zabbix bash -x /usr/local/bin/check-internet-connectivity.sh 5
```

**Solutions possibles:**
- Vérifier que curl est installé: `which curl`
- Vérifier firewall sortant (ports 80, 443)
- Vérifier résolution DNS: `dig google.com`

### Problème: zabbix_get timeout

**Diagnostic:**
```bash
# Depuis le serveur Zabbix
telnet <IP_AGENT> 10050

# Si connexion refusée:
```

**Solutions:**
- Vérifier firewall agent: autoriser 10050/tcp depuis IP serveur Zabbix
- Vérifier configuration agent: `Server=<IP_SERVEUR_ZABBIX>`
- Vérifier que l'agent écoute: `netstat -tlnp | grep 10050`

### Problème: Item en état "Not supported"

**Diagnostic:**
```bash
# Logs agent
journalctl -u zabbix-agent2 -n 50

# Ou
tail -f /var/log/zabbix/zabbix_agent2.log
```

**Solutions courantes:**
- UserParameter mal configuré: vérifier syntaxe dans userparameter_internet.conf
- Script non exécutable: `chmod +x /usr/local/bin/check-internet-connectivity.sh`
- Permissions: `chown root:root /usr/local/bin/check-internet-connectivity.sh`

### Problème: Valeur collectée mais trigger ne se déclenche pas

**Vérifier expression trigger:**
```
last(/Template Internet Connectivity/internet.connectivity.check)=0
```

**Dans Zabbix:**
1. `Configuration` → `Templates` → `Template Internet Connectivity`
2. `Triggers` → Vérifier que les expressions sont correctes
3. `Monitoring` → `Latest data` → Vérifier que la fonction `last()` retourne bien la valeur

## Validation Complète

Checklist de validation:

- [ ] Script installé dans `/usr/local/bin/` et exécutable
- [ ] Test manuel du script retourne `1` (ou `0.5`/`0` selon situation)
- [ ] UserParameter configuré dans `/etc/zabbix/zabbix_agent2.d/`
- [ ] Zabbix Agent 2 redémarré et actif
- [ ] `zabbix_get` depuis serveur retourne une valeur
- [ ] Template importé dans Zabbix (YAML ou XML selon version)
- [ ] Template lié à l'host cible
- [ ] Item collecte des données (visible dans Latest data)
- [ ] Valeur mappée s'affiche correctement ("OK - Full Connectivity")
- [ ] Triggers configurés et fonctionnels
- [ ] Graphique disponible et affiche l'historique

## Prochaines Étapes

Une fois la validation complète:

1. **Configurer les alertes**
   - `Administration` → `Media types` → Configurer Email/SMS
   - `Configuration` → `Actions` → Créer action pour triggers Internet Connectivity

2. **Ajouter à d'autres hosts**
   - Lier le template à tous les serveurs nécessitant ce monitoring
   - Vérifier que chaque host collecte correctement

3. **Créer un dashboard**
   - `Monitoring` → `Dashboards` → Create dashboard
   - Ajouter widgets:
     - Gauge pour connectivité actuelle
     - Graph pour historique 7 jours
     - Top hosts en problème

4. **Reporting**
   - Configurer rapports hebdomadaires de disponibilité
   - SLA tracking (voir README.md section "Métriques et SLA")

## Support

En cas de problème persistant:

1. Consulter `/monitoring/zabbix/README.md` (documentation complète)
2. Vérifier logs: `journalctl -u zabbix-agent2 -f`
3. Tester script en mode verbeux: `VERBOSE=1 /usr/local/bin/check-internet-connectivity.sh`
4. Contacter le support avec les logs et résultats des tests ci-dessus

---

**Version:** 1.0
**Date:** 2025-11-23
**Projet:** Pomeguac - Monitoring Internet Connectivity
