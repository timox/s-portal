const express = require('express');
const router = express.Router();
const TokenManager = require('../utils/token-manager');

// POST /api/validate-token - Validate antibot success token
router.post('/', async (req, res) => {
  try {
    const { token } = req.body;
    const sourceIp = req.ip || req.connection.remoteAddress;

    if (!token) {
      return res.status(400).json({
        valid: false,
        error: 'Missing token'
      });
    }

    const storage = req.app.locals.storage;
    const tokenManager = new TokenManager();

    // Verify token signature and expiry
    const verifyResult = tokenManager.verifySuccessToken(token);
    if (!verifyResult.valid) {
      await storage.incrementStat('antibot:token:invalid');
      return res.status(401).json({
        valid: false,
        error: verifyResult.error
      });
    }

    // Check if token exists in storage (double-check)
    const tokenData = await storage.getToken(token);
    if (!tokenData) {
      await storage.incrementStat('antibot:token:notfound');
      return res.status(401).json({
        valid: false,
        error: 'Token not found or expired'
      });
    }

    // Validate IP match (optional, depending on config)
    const requireIpMatch = req.app.locals.config?.validateIpMatch !== false;
    if (requireIpMatch && tokenData.sourceIp !== sourceIp) {
      await storage.incrementStat('antibot:token:ipmismatch');
      return res.status(401).json({
        valid: false,
        error: 'IP address mismatch'
      });
    }

    // Calculate remaining TTL
    const ttl = await storage.ttl(`antibot:token:${token}`);

    await storage.incrementStat('antibot:token:valid');

    res.json({
      valid: true,
      payload: verifyResult.payload,
      ttl: ttl > 0 ? ttl : 0,
      score: tokenData.score || 1.0,
      pluginId: tokenData.pluginId,
      difficulty: tokenData.difficulty
    });
  } catch (error) {
    console.error('Error validating token:', error);
    res.status(500).json({
      valid: false,
      error: 'Internal server error',
      message: error.message
    });
  }
});

// GET /api/validate-token - Query version
router.get('/', async (req, res) => {
  try {
    const { token } = req.query;
    req.body = { token };
    // Reuse POST handler
    return router._stack.find(r => r.route && r.route.methods.post).handle(req, res);
  } catch (error) {
    res.status(400).json({
      valid: false,
      error: 'Invalid request'
    });
  }
});

module.exports = router;
