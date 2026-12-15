# Anti-Bot Service - Tests Psychotechniques Modulaires

Service anti-bot modulaire et paramètrable pour protéger le portail centralisé contre les accès automatisés.

## 🎯 Caractéristiques

- ✅ **Modulaire** : Plugins de tests isolés et pluggables
- ✅ **Paramètrable** : Configuration via API du portail (pas de redeploy)
- ✅ **Intelligent** : Détection IP externe + utilisateur non-authentifié
- ✅ **Sécurisé** : Tokens signés (JWT HMAC-SHA256)
- ✅ **Performant** : Redis + SQLite support
- ✅ **Production-ready** : Logging, stats, health checks

## 🏗️ Architecture

```
Internet (IP externe)
    ↓
HAProxy (détection IP)
    ↓
Anti-Bot Service
    ├─ Vérifier règles (IP, état auth)
    ├─ Charger config depuis Portail API
    └─ Sélectionner plugin + difficulté
    ↓
Plugin Rendering (HTML/JavaScript)
    ├─ CAPTCHA Texte (easy)
    ├─ Puzzle Drag-Drop (medium)
    └─ Quiz Logique (hard)
    ↓
Token anti-bot signé ← Stocké dans Redis/SQLite
    ↓
Redirect oauth2-proxy + Portail
```

## 📦 Plugins Disponibles

### 1. **CAPTCHA Texte** (easy)
- Génération image CAPTCHA
- Timeout: 5 min
- Utilisateurs externes par défaut

### 2. **Puzzle Drag-Drop** (medium)
- Réorganiser les éléments
- Timeout: 3 min
- Pattern comportement détecté

### 3. **Quiz Logique** (hard)
- Questions de raisonnement
- Timeout: 10 min
- Comportement très suspect

## 🚀 Déploiement (production)

**Ansible est le seul point d'entrée.** Pas de `docker compose` à la main, pas de
`.env` à remplir : le compose est rendu par le rôle `pomeguac_antibot` depuis
l'inventaire, les secrets vivent dans OpenBao (`apps/antibot`), l'image est
construite par la CI (`release.yml`, matrice `antibot`).

```bash
# inventaire : pomeguac_deploy_antibot: true (group_vars/all/main.yml)
ansible-playbook ansible/deploy-antibot.yml                       # service (cœur)
ansible-playbook ansible/deploy-core.yml --tags config,haproxy,agent  # route API + agent (APP_PROXY) + api-v2
```

Pilotage au quotidien : *Administration › Anti-bot* du portail, par l'API
unifiée `/api/applications/antibot/api/*` (api-v2 → agent du cœur → service).
Cycle de vie : `ansible-playbook ansible/manage.yml --tags "<stop|restart|logs|clean|destroy>,antibot"`.
Détail : `ansible/roles/pomeguac_antibot/README.md`.

## 🧪 Démarrage local (développement uniquement)

```bash
cd environments/prod/anti-bot
npm install
ANTIBOT_STORAGE=memory ANTIBOT_CONFIG_SECRET=dev ANTIBOT_TOKEN_SECRET=dev node src/app.js
# UI de test : http://localhost:5000/  — API admin : -H "X-API-Key: dev"
```

## 📝 Configuration

### Variables Environnement

```bash
# Stockage
ANTIBOT_STORAGE=redis              # redis | sqlite | memory
ANTIBOT_REDIS_HOST=redis
ANTIBOT_REDIS_PORT=6379
ANTIBOT_SQLITE_PATH=/data/anti-bot/db.sqlite

# Secrets
ANTIBOT_TOKEN_SECRET=xxx           # JWT signing
ANTIBOT_CONFIG_SECRET=xxx          # Admin API auth

# Règles
ANTIBOT_INTERNAL_VLAN_CIDR=10.0.0.0/8,172.16.0.0/12
ANTIBOT_SESSION_DURATION=86400     # 24h

# Plugins
ANTIBOT_ENABLED_PLUGINS=captcha-text,puzzle-drag
```

### Configuration Dynamique (API)

```http
GET /api/config
→ Charges config actuelle (plugins, règles)

POST /api/admin/config (Authorization: Bearer secret)
→ Mettre à jour config (sans redeploy)

PUT /api/admin/plugins/quiz-logic/enable
→ Activer un plugin

DELETE /api/admin/plugins/puzzle-drag
→ Désactiver un plugin
```

## 🔌 Endpoints API

### Public

| Endpoint | Méthode | Description |
|----------|---------|-------------|
| `/` | GET | Interface HTML de test |
| `/health` | GET | Health check |
| `/api/config` | GET | Config active |
| `/api/test` | POST | Valider réponse utilisateur |
| `/api/validate-token` | POST | Vérifier token anti-bot |

### Admin (authentification requise)

| Endpoint | Méthode | Description |
|----------|---------|-------------|
| `/api/admin/config` | GET | Récupérer config |
| `/api/admin/config` | POST | Mettre à jour config |
| `/api/admin/plugins/:id/enable` | POST | Activer plugin |
| `/api/admin/plugins/:id` | DELETE | Désactiver plugin |
| `/api/stats` | GET | Statistiques |
| `/api/stats/reset` | POST | Réinitialiser stats |

## 🔐 Flux de Vérification

### 1. Utilisateur Externe Accède au Portail

```
GET https://portail.example.com/
  ↓
[Token anti-bot valide?]
  NO → Anti-Bot Service
    GET /api/config
    Générer test (plugin + difficulté)
    Render /index.html?test=xxx
  ↓
[User complète le test]
  YES → POST /api/test
    Vérification plugin
    Token anti-bot signé
    Set cookie + localStorage
  ↓
oauth2-proxy (skip si token valide)
  ↓
Portail
```

### 2. Utilisateur Interne (IP VLAN)

```
GET https://portail.example.com/
  ↓
[IP interne?] → Bypass anti-bot
  ↓
oauth2-proxy
  ↓
Portail
```

## 📊 Stats et Monitoring

### Récupérer les Stats

```bash
GET /api/applications/antibot/api/stats   # API unifiée (en dev : curl http://localhost:5000/api/stats)
```

```json
{
  "period": "1d",
  "summary": {
    "totalTests": 42,
    "successCount": 38,
    "failedCount": 4,
    "successRate": "90%",
    "validTokens": 38,
    "invalidTokens": 3
  },
  "byPlugin": {
    "captcha-text": { "success": 30, "failed": 2 },
    "puzzle-drag": { "success": 6, "failed": 1 },
    "quiz-logic": { "success": 2, "failed": 1 }
  }
}
```

### Logs

```bash
# Logs en temps réel
docker logs antibot -f

# Fichier log (si configuré)
tail -f /var/log/antibot.log
```

## 🛠️ Développement

### Structure des Plugins

```javascript
// src/plugins/my-plugin.js
module.exports = {
  id: 'my-plugin',
  name: 'Mon Plugin',
  description: 'Description...',
  difficulty: 'easy',
  timeout: 300,

  generate: async (difficulty) => ({
    id: 'test-xxx',
    type: 'my-plugin',
    // données du test...
    expiresIn: 300
  }),

  verify: async (testId, userResponse, secret) => ({
    success: true/false,
    score: 0.0-1.0
  })
};
```

### Ajouter un Nouveau Plugin

1. Créer `src/plugins/new-plugin.js` avec la structure ci-dessus
2. Implémenter `generate()` et `verify()`
3. Tester: `GET /api/config` doit le lister
4. Déployer: `npm start`

Le plugin est auto-détecté et chargé.

### Tests Unitaires

```bash
npm test
npm run test:coverage
```

## 🔄 Intégration HAProxy

**Fichier** : `haproxy/haproxy.cfg.template`

```haproxy
# ACL détection utilisateur externe
acl is_external_ip  src  !${ANTIBOT_INTERNAL_VLAN_CIDR}
acl no_antibot_token cookie_cnt(anti-bot-token) eq 0

# Route vers anti-bot si externe
use_backend bk_antibot if is_external_ip no_antibot_token

# Backend anti-bot
backend bk_antibot
    server antibot antibot:5000
    timeout server 5s
```

### Token Validation (oauth2-proxy)

```lua
-- Lua script dans HAProxy pour vérifier token
local function verify_antibot_token(token)
  local r = http.request{
    method = "POST",
    path = "/api/validate-token",
    host = "antibot",
    port = 5000,
    body = '{"token":"' .. token .. '"}'
  }
  return r.status == 200
end
```

## 🔌 Intégrations Optionnelles

Le système fonctionne **complètement autonome** sans dépendances externes. Des intégrations optionnelles avec Fortinet, Kemp et Grafana peuvent enrichir la détection d'attaques en corrélant avec les données d'infrastructure.

### Système Autonome (Sans Plugins)

L'anti-bot fonctionne sans aucune intégration externe : par défaut aucun hôte
d'intégration n'est renseigné dans l'inventaire et les trois plugins restent
« disponibles mais non configurés » (visible dans *Administration › Anti-bot ›
Intégrations*).

### Activer les Intégrations Progressivement

Une intégration s'active en renseignant son hôte dans l'inventaire et son jeton
dans le document OpenBao `apps/antibot`, puis en redéployant :

```yaml
# ansible/inventory/group_vars/all/main.yml
pomeguac_antibot_kemp_host: "https://kemp.example.com:8443"   # WAF OWASP amont
pomeguac_antibot_kemp_user: "antibot-monitor"
pomeguac_antibot_fortinet_host: "https://fortigate.example.com"
pomeguac_antibot_grafana_url: "https://monitoring.example.com"
```

```bash
# OpenBao apps/antibot : ajouter kemp_password / fortinet_token / grafana_token
# (à la main, jamais engendrés), puis :
ansible-playbook ansible/deploy-antibot.yml
```

### Vérifier les Intégrations

Onglet *Intégrations* de la vue admin, ou par l'API unifiée :

```bash
GET /api/applications/antibot/api/admin/integrations

# Exemple réponse avec intégrations actives:
{
  "fortinet": {
    "status": "ok",
    "connected": true,
    "threat_ips": 12,
    "last_update": "2026-09-24T10:30:00Z"
  },
  "kemp": {
    "status": "ok",
    "connected": true,
    "virtual_services": 5,
    "total_connections": 2500
  },
  "grafana": {
    "status": "error",
    "connected": false,
    "error": "Unauthorized"
  }
}
```

### Documentation Complète des Intégrations

Voir [INTEGRATIONS.md](./INTEGRATIONS.md) pour :
- Configuration détaillée de chaque intégration
- Format des paramètres API
- Dépannage des connexions externes
- Procédures d'authentification (Bearer token, Basic auth)

## ✅ Vérification du Système Autonome

Avant d'ajouter des intégrations externes, vérifiez que le système fonctionne correctement en mode autonome :

```bash
# Lancer le script de vérification
cd environments/prod/anti-bot
./scripts/verify-autonomous-system.sh

# Ou contre une instance Docker
./scripts/verify-autonomous-system.sh --docker --verbose
```

Le script vérifie :
- ✅ Endpoint `/health` opérationnel
- ✅ Configuration chargée correctement
- ✅ Soumission de tests fonctionnelle
- ✅ Gestion des tokens invalides
- ✅ Requêtes concurrentes supportées
- ✅ Pas de plugins externes requis

Si tous les tests passent : **système autonome validé**. Vous pouvez alors progressivement ajouter les intégrations.

## 🐛 Dépannage (production)

| Symptôme | Où regarder | Correctif |
|---|---|---|
| `deploy-antibot.yml` échoue sur « Ouvrir une session OpenBao » | AppRole d'écriture du contrôleur (`pomeguac_openbao_write_approle_*`) | Renseigner secrets.yml du contrôleur ; le coffre doit être joignable depuis le contrôleur |
| Conteneur `antibot` jamais `healthy` | `manage.yml --tags "logs,antibot"` ou `docker logs antibot` / `antibot-redis` sur le cœur | Redis absent → mot de passe OpenBao ; image absente → release non taguée/construite |
| Vue admin : « Application inconnue du relais » | agent du cœur sans `app:antibot`, ou registre api-v2 | `deploy-core.yml --tags config,agent` (APP_PROXY + API_V2_AGENTS) |
| Vue admin : « secret indisponible (OpenBao) » | AppRole de lecture d'api-v2 sans droit sur `apps/antibot` | Politique OpenBao du rôle api-v2 |
| Vue admin : 403 | groupe de l'utilisateur | Réservé à `GG-ADMIN-PORTAIL` (gate api-v2) |
| Alertes jamais envoyées | onglet Alertes : destinataires vides ? SMTP (`pomeguac_smtp_*`) | Renseigner les destinataires ; les alertes restent listées même sans envoi |
| Rotation du secret d'administration | document OpenBao `apps/antibot` | Supprimer la clé `token`, relancer `deploy-antibot.yml` |

## 📈 Performance & Scaling

### Recommandations

| Métrique | Valeur | Notes |
|----------|--------|-------|
| **QPS** | < 100 req/s | Par instance |
| **Latence** | < 500ms | Test inclusion |
| **Memory** | ~150MB | Memory store |
| **Stockage** | ~1MB/jour | Redis/SQLite |
| **Pool Redis** | 10 connexions | Défaut Node.js |

### Optimisations

1. **Redis Clustering** : Plusieurs nœuds pour haute dispo
2. **Load Balancing** : Nginx/HAProxy devant plusieurs instances anti-bot
3. **Cache Plugin** : Cache config 1h (au lieu de chaque request)
4. **Stats Batch** : Aggréger stats par minute

## 📋 Checklist Déploiement

### Avant de Déployer

- [ ] Release taguée, images `antibot` et `portal-web` publiées par `release.yml`
- [ ] `pomeguac_deploy_antibot: true` dans l'inventaire
- [ ] OpenBao joignable depuis le contrôleur avec l'AppRole d'écriture
- [ ] `pomeguac_host_agent_app_proxy` du cœur contient `antibot=...` ; `pomeguac_api_v2_agents` contient `antibot=`

### Après `deploy-antibot.yml`

- [ ] `antibot` et `antibot-redis` `healthy` (`manage.yml --tags status`)
- [ ] `deploy-core.yml --tags config,haproxy,agent` passé (route API, APP_PROXY, api-v2)
- [ ] *Administration › Anti-bot* : « En ligne », 3 plugins de test listés
- [ ] Une règle « Exiger un test » existe pour les sources externes

### Ensuite (optionnel)

- [ ] Intégrations (inventaire + jetons OpenBao) visibles « Configurée »
- [ ] Destinataires d'alertes renseignés et courriel de test reçu

## 📚 Références

- [JWT RFC 7519](https://tools.ietf.org/html/rfc7519)
- [Express.js](https://expressjs.com/)
- [Redis Node.js](https://github.com/luin/ioredis)
- [SQLite better-sqlite3](https://github.com/WiseLibs/better-sqlite3)

## 📄 License

MIT

---

**Status** : ✅ Autonomous system complete
- ✅ Core anti-bot service (Express.js)
- ✅ Attack detection without auto-triggering (EventEmitter alerts)
- ✅ Email alerting (SMTP)
- ✅ Storage layer (Redis, SQLite, Memory)
- ✅ Test plugins (CAPTCHA, Puzzle, Quiz)
- ✅ Optional integrations (Fortinet, Kemp, Grafana)
- ✅ Plugin manager (graceful degradation)
- ✅ Autonomous system verification script

**Déploiement** : rôle `pomeguac_antibot` (Ansible), secrets OpenBao, vue admin
du portail par l'API unifiée — cf. section « Déploiement (production) ».
