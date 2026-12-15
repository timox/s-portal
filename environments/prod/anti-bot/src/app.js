const express = require('express');
const cookieParser = require('cookie-parser');
const cors = require('cors');
const helmet = require('helmet');
const pinoHttp = require('pino-http');
const path = require('path');
require('dotenv').config();

const { initializeStorage } = require('./storage');
const { loadPlugins } = require('./plugins');
const verifyAntiBotMiddleware = require('./middleware/verify-antibot');
const testRouter = require('./api/test');
const configRouter = require('./api/config');
const adminRouter = require('./api/admin');
const statsRouter = require('./api/stats');
const validateRouter = require('./api/validate-token');
const AttackDetector = require('./utils/attack-detector');
const EmailAlertService = require('./utils/email-alert-service');
const IntegrationPluginManager = require('./integrations/plugin-manager');

const app = express();
const PORT = process.env.ANTIBOT_PORT || 5000;

// Logger : JSON brut en production (relais syslog -> Loki), pino-pretty
// (devDependency) uniquement en developpement.
const logger = pinoHttp({
  level: process.env.LOG_LEVEL || 'info',
  transport: process.env.NODE_ENV === 'production' ? undefined : {
    target: 'pino-pretty',
    options: {
      colorize: true,
      translateTime: 'SYS:standard',
      ignore: 'pid,hostname'
    }
  }
});

// Security
app.use(helmet());
app.use(cors({
  origin: process.env.CORS_ORIGINS?.split(',') || '*',
  credentials: true
}));
app.use(logger);

// Parsing
app.use(express.json({ limit: '10mb' }));
app.use(express.urlencoded({ limit: '10mb', extended: true }));
app.use(cookieParser(process.env.COOKIE_SECRET || 'dev-secret'));

// Static files (UI tests)
app.use(express.static(path.join(__dirname, '../public')));

// Shared context
app.locals.storage = null;
app.locals.plugins = null;
app.locals.config = null;
app.locals.attackDetector = new AttackDetector();
app.locals.emailAlertService = new EmailAlertService();
app.locals.integrations = new IntegrationPluginManager();

// Setup attack detection listener for email alerts
app.locals.attackDetector.on('alert', async (alert) => {
  console.log(`🚨 ATTACK DETECTED: ${alert.type} from ${alert.sourceIp}`);
  try {
    const enriched = await app.locals.integrations.enrichDetection(alert.sourceIp, alert);
    await app.locals.emailAlertService.sendAlert(enriched);
  } catch (err) {
    console.error('Failed to send alert email:', err.message);
  }
});

// Apply anti-bot middleware to protected routes
app.use((req, res, next) => {
  // Skip middleware for public endpoints. /api/admin porte sa propre
  // authentification (Bearer ANTIBOT_CONFIG_SECRET) : le soumettre au test
  // anti-bot permettrait a une regle mal saisie de verrouiller l'administration.
  if (req.path === '/health' || req.path === '/api/health' || req.path === '/api/config' || req.path === '/api/stats' ||
      req.path === '/api/test' || req.path === '/api/validate-token' || req.path === '/' ||
      req.path.startsWith('/api/admin') || req.path === '/api/stats/reset' ||
      req.path.startsWith('/public') || req.path.startsWith('/js') || req.path.startsWith('/css')) {
    return next();
  }
  verifyAntiBotMiddleware(req, res, next);
});

// Routes. /health sert le healthcheck Docker ; /api/health est le meme objet
// vu depuis le relais api-v2 (APP_PROXY cible .../api, comme Etherpad).
function health(req, res) {
  res.json({
    status: 'ok',
    timestamp: new Date().toISOString(),
    uptime: process.uptime(),
    storage: app.locals.storage?.type || 'uninitialized',
    plugins: Object.keys(app.locals.plugins || {}).length,
    integrations: app.locals.integrations ? app.locals.integrations.listPlugins() : []
  });
}
app.get('/health', health);
app.get('/api/health', health);

// Point d'entree appele par HAProxy (lua.antibot-request, haproxy.cfg.j2) :
// n'est PAS dans la liste d'exemption du middleware global (ligne ~74), donc
// une requete y passe deja par verifyAntiBotMiddleware avant d'atteindre ce
// handler. 204 = cookie/valide ou interrupteur "enabled" a false ; le
// middleware repond lui-meme 401 dans les autres cas.
app.get('/api/verify', (req, res) => res.sendStatus(204));

// API Routes - mount routers with app.use()
app.use('/api/config', configRouter);
app.use('/api/test', testRouter);
app.use('/api/validate-token', validateRouter);
app.use('/api/admin', adminRouter);
app.use('/api/stats', statsRouter);

// Catch-all for SPA
app.get('/', (req, res) => {
  res.sendFile(path.join(__dirname, '../public/index.html'));
});

// Error handling
app.use((err, req, res, next) => {
  console.error('Error:', err);
  res.status(err.status || 500).json({
    error: err.message,
    requestId: req.id
  });
});

// Initialization
async function start() {
  try {
    // Storage
    app.locals.storage = await initializeStorage();
    console.log(`✓ Storage initialized: ${app.locals.storage.type}`);

    // Load configuration. Sur un stockage neuf, la configuration par defaut
    // est persistee tout de suite : l'administration (reload, regles, plugins)
    // part ainsi d'une base stockee et non d'un objet en memoire seulement.
    let storedConfig = await app.locals.storage.getConfig();
    if (!storedConfig) {
      storedConfig = getDefaultConfig();
      await app.locals.storage.setConfig(storedConfig);
    }
    app.locals.config = storedConfig;
    adminRouter.applyAlertSettings(app, app.locals.config);
    console.log(`✓ Configuration loaded (${(app.locals.config.rules || []).length} rules)`);

    // Load plugins
    app.locals.plugins = await loadPlugins();
    console.log(`✓ Plugins loaded: ${Object.keys(app.locals.plugins).join(', ')}`);

    // Optional external integrations (Fortinet, Kemp, Grafana)
    await app.locals.integrations.loadPlugins();

    // Start server
    app.listen(PORT, () => {
      console.log(`🤖 Anti-Bot service running on port ${PORT}`);
      console.log(`📊 Health check: http://localhost:${PORT}/health`);
      console.log(`📝 Config endpoint: http://localhost:${PORT}/api/config`);
      console.log(`🧪 Test UI: http://localhost:${PORT}/`);
    });
  } catch (error) {
    console.error('❌ Startup failed:', error);
    process.exit(1);
  }
}

function getDefaultConfig() {
  return {
    enabled: true,
    rules: [
      {
        id: 'external-users',
        name: 'External users',
        condition: {
          sourceIp: '!10.0.0.0/8,!172.16.0.0/12',
          authenticated: false
        },
        action: 'require-test',
        plugins: [
          {
            id: 'captcha-text',
            difficulty: 'easy',
            required: true,
            weight: 1.0
          }
        ],
        persistence: {
          duration: 86400,
          cookie: 'anti-bot-token',
          storage: 'redis'
        }
      },
      {
        id: 'internal-users',
        name: 'Internal users - bypass',
        condition: {
          sourceIp: '10.0.0.0/8,172.16.0.0/12'
        },
        action: 'bypass'
      }
    ]
  };
}

start().catch(error => {
  console.error('Fatal error:', error);
  process.exit(1);
});

module.exports = app;
