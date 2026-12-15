const express = require('express');
const router = express.Router();
const { v4: uuidv4 } = require('uuid');
const TokenManager = require('../utils/token-manager');

// GET /api/test - Generate new test session
router.get('/', async (req, res) => {
  try {
    const plugins = req.app.locals.plugins || {};
    const pluginId = req.query.plugin || 'captcha-text';
    const difficulty = req.query.difficulty || 'easy';

    const plugin = plugins[pluginId];
    if (!plugin) {
      return res.status(404).json({ error: 'Plugin not found' });
    }

    req.app.locals.attackDetector.trackRequest(req.ip);
    const testData = await plugin.generate(difficulty);
    await req.app.locals.storage.createTestSession(testData.id, {
      pluginId,
      difficulty,
      secret: testData.secret,
      expiresAt: Date.now() + (testData.expiresIn * 1000)
    });

    return res.json({
      testId: testData.id,
      type: testData.type,
      image: testData.image,
      placeholder: testData.placeholder,
      difficulty
    });
  } catch (error) {
    console.error('Test generation error:', error);
    res.status(500).json({ error: 'Failed to generate test' });
  }
});

// POST /api/test - Validate user response to antibot test
router.post('/', async (req, res) => {
  try {
    const { testId, response, pluginId, difficulty } = req.body;
    const sourceIp = req.ip || req.connection.remoteAddress;

    if (!testId || !response) {
      return res.status(400).json({
        error: 'Missing testId or response'
      });
    }

    const storage = req.app.locals.storage;
    const plugins = req.app.locals.plugins;

    if (!plugins[pluginId]) {
      return res.status(404).json({
        error: `Plugin not found: ${pluginId}`
      });
    }

    // Get test session
    const testSession = await storage.getTestSession(testId);
    if (!testSession) {
      // Increment stats
      await storage.incrementStat('antibot:test:expired');
      return res.status(401).json({
        error: 'Test session expired or not found'
      });
    }

    // Verify response
    const plugin = plugins[pluginId];
    const verifyResult = await plugin.verify(testId, response, testSession);

    // Increment stats + attack detection
    if (verifyResult.success) {
      await storage.incrementStat('antibot:test:success');
      await storage.incrementStat(`antibot:test:${pluginId}:success`);
      req.app.locals.attackDetector.trackSuccess(sourceIp);
    } else {
      await storage.incrementStat('antibot:test:failed');
      await storage.incrementStat(`antibot:test:${pluginId}:failed`);
      req.app.locals.attackDetector.trackFailure(sourceIp, testId);
    }

    if (!verifyResult.success) {
      await storage.deleteTestSession(testId);
      return res.status(403).json({
        error: 'Test verification failed',
        verified: false,
        score: verifyResult.score || 0
      });
    }

    // Create success token
    const tokenManager = new TokenManager();
    const sessionDuration = req.app.locals.config?.sessionDuration || 86400;
    const tokenResult = tokenManager.createSuccessToken(
      sourceIp,
      difficulty,
      sessionDuration
    );

    // Store token
    await storage.setToken(
      tokenResult.token,
      {
        sourceIp,
        difficulty,
        pluginId,
        testId,
        score: verifyResult.score,
        createdAt: new Date().toISOString()
      },
      sessionDuration
    );

    // Delete test session
    await storage.deleteTestSession(testId);

    // Return success with token
    res.json({
      verified: true,
      success: true,
      token: tokenResult.token,
      expiresIn: tokenResult.expiresIn,
      expiresAt: tokenResult.expiresAt,
      score: verifyResult.score || 1.0
    });
  } catch (error) {
    console.error('Error in test validation:', error);
    res.status(500).json({
      error: 'Internal server error',
      message: error.message
    });
  }
});

module.exports = router;
