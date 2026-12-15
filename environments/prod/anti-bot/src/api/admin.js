const express = require('express');
const verifyAdminAuth = require('../middleware/admin-auth');
const router = express.Router();

router.use(verifyAdminAuth);

function pluginEnabled(config, pluginId) {
  return (config.rules || []).some(rule => (rule.plugins || []).some(p => p.id === pluginId));
}

async function persistConfig(req, config) {
  await req.app.locals.storage.setConfig(config);
  req.app.locals.config = config;
}

// GET /api/admin/config - Get current configuration
router.get('/config', async (req, res) => {
  try {
    const config = req.app.locals.config || {};
    res.json({
      enabled: config.enabled !== false,
      mode: config.mode === 'monitor' ? 'monitor' : 'enforce',
      rules: config.rules || [],
      sessionDuration: config.sessionDuration || 86400,
      validateIpMatch: config.validateIpMatch !== false,
      timestamp: new Date().toISOString()
    });
  } catch (error) {
    console.error('Error getting admin config:', error);
    res.status(500).json({ error: error.message });
  }
});

// POST /api/admin/config - Update configuration
router.post('/config', async (req, res) => {
  try {
    const { enabled, mode, rules, sessionDuration, validateIpMatch } = req.body;
    const current = req.app.locals.config || {};

    if (typeof enabled !== 'boolean' && enabled !== undefined) {
      return res.status(400).json({ error: 'enabled must be boolean' });
    }
    if (mode !== undefined && mode !== 'enforce' && mode !== 'monitor') {
      return res.status(400).json({ error: "mode must be 'enforce' or 'monitor'" });
    }
    if (!Array.isArray(rules) && rules !== undefined) {
      return res.status(400).json({ error: 'rules must be an array' });
    }
    if (sessionDuration !== undefined && !(Number.isInteger(sessionDuration) && sessionDuration > 0)) {
      return res.status(400).json({ error: 'sessionDuration must be a positive integer' });
    }

    const newConfig = {
      ...current,
      enabled: enabled !== undefined ? enabled : (current.enabled !== false),
      mode: mode !== undefined ? mode : (current.mode === 'monitor' ? 'monitor' : 'enforce'),
      rules: rules || current.rules || [],
      sessionDuration: sessionDuration || current.sessionDuration || 86400,
      validateIpMatch: validateIpMatch !== undefined ? validateIpMatch : (current.validateIpMatch !== false)
    };

    await persistConfig(req, newConfig);
    console.log('✓ Configuration updated via admin API');

    res.json({ message: 'Configuration updated', config: newConfig, timestamp: new Date().toISOString() });
  } catch (error) {
    console.error('Error updating admin config:', error);
    res.status(500).json({ error: error.message });
  }
});

// POST /api/admin/config/reload - Re-read configuration from storage
router.post('/config/reload', async (req, res) => {
  try {
    const stored = await req.app.locals.storage.getConfig();
    if (!stored) {
      return res.status(404).json({ error: 'No stored configuration to reload' });
    }
    req.app.locals.config = stored;
    applyAlertSettings(req.app, stored);
    res.json({ message: 'Configuration reloaded', rules: (stored.rules || []).length, timestamp: new Date().toISOString() });
  } catch (error) {
    console.error('Error reloading config:', error);
    res.status(500).json({ error: error.message });
  }
});

// GET /api/admin/plugins - Test plugins with their activation state
router.get('/plugins', (req, res) => {
  const plugins = req.app.locals.plugins || {};
  const config = req.app.locals.config || {};
  res.json({
    plugins: Object.keys(plugins).map(id => ({
      id,
      name: plugins[id].name,
      description: plugins[id].description,
      difficulty: plugins[id].difficulty,
      timeout: plugins[id].timeout,
      enabled: pluginEnabled(config, id)
    })),
    timestamp: new Date().toISOString()
  });
});

// POST /api/admin/plugins/:pluginId/enable
router.post('/plugins/:pluginId/enable', async (req, res) => {
  try {
    const { pluginId } = req.params;
    const plugins = req.app.locals.plugins || {};
    if (!plugins[pluginId]) {
      return res.status(404).json({ error: `Plugin not found: ${pluginId}` });
    }

    const config = req.app.locals.config || { rules: [] };
    const targets = (config.rules || []).filter(rule => rule.action === 'require-test');
    if (targets.length === 0) {
      return res.status(409).json({ error: 'No require-test rule to attach the plugin to' });
    }
    for (const rule of targets) {
      rule.plugins = rule.plugins || [];
      if (!rule.plugins.find(p => p.id === pluginId)) {
        rule.plugins.push({ id: pluginId, difficulty: plugins[pluginId].difficulty || 'easy', required: false, weight: 0.5 });
      }
    }
    await persistConfig(req, config);

    res.json({ message: `Plugin ${pluginId} enabled`, plugin: { id: pluginId, name: plugins[pluginId].name, enabled: true } });
  } catch (error) {
    console.error('Error enabling plugin:', error);
    res.status(500).json({ error: error.message });
  }
});

// DELETE /api/admin/plugins/:pluginId
router.delete('/plugins/:pluginId', async (req, res) => {
  try {
    const { pluginId } = req.params;
    const config = req.app.locals.config || { rules: [] };
    for (const rule of config.rules || []) {
      if (rule.plugins) {
        rule.plugins = rule.plugins.filter(p => p.id !== pluginId);
      }
    }
    await persistConfig(req, config);
    res.json({ message: `Plugin ${pluginId} disabled`, plugin: { id: pluginId, enabled: false }, timestamp: new Date().toISOString() });
  } catch (error) {
    console.error('Error disabling plugin:', error);
    res.status(500).json({ error: error.message });
  }
});

// GET /api/admin/integrations - External integrations (Fortinet, Kemp, Grafana)
router.get('/integrations', async (req, res) => {
  try {
    const manager = req.app.locals.integrations;
    const known = ['fortinet', 'kemp', 'grafana'];
    const loaded = manager ? manager.listPlugins() : [];
    const metrics = manager ? await manager.getMetrics() : { plugins: {} };
    res.json({
      integrations: known.map(name => ({
        name,
        configured: loaded.includes(name),
        metrics: metrics.plugins[name] || null
      })),
      timestamp: new Date().toISOString()
    });
  } catch (error) {
    console.error('Error getting integrations:', error);
    res.status(500).json({ error: error.message });
  }
});

// GET /api/admin/alerts - Detection thresholds and recipients
router.get('/alerts', (req, res) => {
  res.json({
    thresholds: req.app.locals.attackDetector.getThresholds(),
    recipients: req.app.locals.emailAlertService.getRecipients(),
    timestamp: new Date().toISOString()
  });
});

// PUT /api/admin/alerts - Update thresholds / recipients (persisted in config)
router.put('/alerts', async (req, res) => {
  try {
    const { thresholds, recipients } = req.body || {};
    if (thresholds !== undefined && (typeof thresholds !== 'object' || Array.isArray(thresholds))) {
      return res.status(400).json({ error: 'thresholds must be an object' });
    }
    if (recipients !== undefined && !Array.isArray(recipients)) {
      return res.status(400).json({ error: 'recipients must be an array of emails' });
    }

    const config = req.app.locals.config || {};
    config.alerts = {
      thresholds: { ...(config.alerts && config.alerts.thresholds), ...(thresholds || {}) },
      recipients: recipients !== undefined ? recipients : ((config.alerts && config.alerts.recipients) || req.app.locals.emailAlertService.getRecipients())
    };
    applyAlertSettings(req.app, config);
    await persistConfig(req, config);

    res.json({
      message: 'Alert settings updated',
      thresholds: req.app.locals.attackDetector.getThresholds(),
      recipients: req.app.locals.emailAlertService.getRecipients(),
      timestamp: new Date().toISOString()
    });
  } catch (error) {
    console.error('Error updating alerts:', error);
    res.status(500).json({ error: error.message });
  }
});

// GET /api/admin/alerts/recent?limit=50
router.get('/alerts/recent', (req, res) => {
  const limit = parseInt(req.query.limit, 10) || 50;
  res.json({ alerts: req.app.locals.attackDetector.getRecentAlerts(limit), timestamp: new Date().toISOString() });
});

// POST /api/admin/maintenance/purge - Drop expired sessions/tokens from storage
router.post('/maintenance/purge', async (req, res) => {
  try {
    const storage = req.app.locals.storage;
    if (typeof storage.cleanupExpired === 'function') {
      await storage.cleanupExpired();
      return res.json({ message: 'Expired entries purged', storage: storage.type, timestamp: new Date().toISOString() });
    }
    // Redis expire ses cles par TTL : rien a purger a la main.
    res.json({ message: 'Storage expires entries automatically (TTL)', storage: storage.type, timestamp: new Date().toISOString() });
  } catch (error) {
    console.error('Error purging storage:', error);
    res.status(500).json({ error: error.message });
  }
});

// Applique la section `alerts` de la configuration persistee au detecteur et
// au service courriel (au demarrage, au reload et a chaque mise a jour).
function applyAlertSettings(app, config) {
  const alerts = (config && config.alerts) || {};
  if (alerts.thresholds) app.locals.attackDetector.setThresholds(alerts.thresholds);
  if (alerts.recipients !== undefined) app.locals.emailAlertService.setRecipients(alerts.recipients);
}

module.exports = router;
module.exports.applyAlertSettings = applyAlertSettings;
