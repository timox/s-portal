const crypto = require('crypto');

// Authentification des operations d'administration (regles, plugins, alertes,
// purge, reset des statistiques). Le secret est celui du document OpenBao
// apps/antibot (cle `token`) : api-v2 le pose en X-API-Key sur le relais
// /api/applications/antibot/api/* ; Authorization: Bearer reste accepte pour
// un appel interne direct. Sans secret configure, l'API est fermee (503).
function extractToken(req) {
  const apiKey = req.headers['x-api-key'];
  if (apiKey) return String(apiKey);
  const authHeader = req.headers.authorization || '';
  if (authHeader.startsWith('Bearer ')) return authHeader.slice(7);
  return '';
}

module.exports = function verifyAdminAuth(req, res, next) {
  const expectedSecret = process.env.ANTIBOT_CONFIG_SECRET;
  if (!expectedSecret) {
    return res.status(503).json({ error: 'Admin API disabled: ANTIBOT_CONFIG_SECRET not set' });
  }

  const token = extractToken(req);
  if (!token) {
    return res.status(401).json({ error: 'Unauthorized' });
  }

  const provided = Buffer.from(token);
  const expected = Buffer.from(expectedSecret);
  if (provided.length !== expected.length || !crypto.timingSafeEqual(provided, expected)) {
    return res.status(403).json({ error: 'Forbidden' });
  }

  next();
};
