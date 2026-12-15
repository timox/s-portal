const express = require('express');
const verifyAdminAuth = require('../middleware/admin-auth');
const router = express.Router();

// GET /api/stats - Get antibot statistics
router.get('/', async (req, res) => {
  try {
    const storage = req.app.locals.storage;
    const period = req.query.period || '1d';  // 1d, 7d, 30d

    const stats = await storage.getStats('antibot:*');

    // Calculate summary
    const totalTests = (stats['antibot:test:success'] || 0) + (stats['antibot:test:failed'] || 0) + (stats['antibot:test:expired'] || 0);
    const successRate = totalTests > 0
      ? Math.round(((stats['antibot:test:success'] || 0) / totalTests) * 100)
      : 0;

    res.json({
      period,
      summary: {
        totalTests,
        successCount: stats['antibot:test:success'] || 0,
        failedCount: stats['antibot:test:failed'] || 0,
        expiredCount: stats['antibot:test:expired'] || 0,
        successRate: `${successRate}%`,
        validTokens: stats['antibot:token:valid'] || 0,
        invalidTokens: stats['antibot:token:invalid'] || 0,
        expiredTokens: stats['antibot:token:expired'] || 0
      },
      byPlugin: extractPluginStats(stats),
      rawStats: stats,
      timestamp: new Date().toISOString()
    });
  } catch (error) {
    console.error('Error getting stats:', error);
    res.status(500).json({
      error: 'Internal server error',
      message: error.message
    });
  }
});

// POST /api/stats/reset - Reset statistics (admin only)
router.post('/reset', verifyAdminAuth, async (req, res) => {
  try {
    const storage = req.app.locals.storage;
    const stats = await storage.getStats('antibot:*');

    // Reset all stats
    for (const key of Object.keys(stats)) {
      await storage.del(key);
    }

    res.json({
      message: 'Statistics reset',
      resetCount: Object.keys(stats).length,
      timestamp: new Date().toISOString()
    });
  } catch (error) {
    console.error('Error resetting stats:', error);
    res.status(500).json({
      error: 'Internal server error',
      message: error.message
    });
  }
});

function extractPluginStats(stats) {
  const pluginStats = {};
  for (const [key, value] of Object.entries(stats)) {
    const match = key.match(/antibot:test:(\w+):(success|failed)/);
    if (match) {
      const [, pluginId, status] = match;
      if (!pluginStats[pluginId]) {
        pluginStats[pluginId] = { success: 0, failed: 0 };
      }
      pluginStats[pluginId][status] = value;
    }
  }
  return pluginStats;
}

module.exports = router;
