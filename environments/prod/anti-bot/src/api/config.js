const express = require('express');
const router = express.Router();

// GET /api/config - Get current configuration
router.get('/', async (req, res) => {
  try {
    const storage = req.app.locals.storage;
    const plugins = req.app.locals.plugins;
    const config = req.app.locals.config;

    res.json({
      enabled: config.enabled !== false,
      mode: config.mode === 'monitor' ? 'monitor' : 'enforce',
      // Domaine racine (ex: example.com) : la page de test en a besoin pour
      // poser le cookie anti-bot-token domain-wide (.{{DOMAIN}}), lu par
      // HAProxy sur tous les hotes du perimetre (portail, guacamole, ...).
      domain: process.env.DOMAIN || '',
      rules: config.rules || [],
      plugins: Object.keys(plugins).map(id => ({
        id,
        name: plugins[id].name,
        description: plugins[id].description,
        difficulty: plugins[id].difficulty,
        timeout: plugins[id].timeout
      })),
      timestamp: new Date().toISOString()
    });
  } catch (error) {
    console.error('Error getting config:', error);
    res.status(500).json({
      error: 'Internal server error',
      message: error.message
    });
  }
});

module.exports = router;
