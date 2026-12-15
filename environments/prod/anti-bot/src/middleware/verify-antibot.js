/**
 * Anti-Bot Verification Middleware
 * Validates that user has passed an anti-bot test based on configurable rules
 */

const TokenManager = require('../utils/token-manager');
const tokenManager = new TokenManager();

module.exports = async function verifyAntiBotMiddleware(req, res, next) {
  try {
    const config = req.app.locals.config || {};

    // Interrupteur maitre (Administration > Anti-bot, bouton
    // "Activer/Desactiver les tests"). Desactive = aucun test impose,
    // quelle que soit la regle.
    if (config.enabled === false) {
      return next();
    }

    const rules = config.rules || [];

    // Mode surveillance (Administration > Anti-bot) : les regles s'evaluent et
    // se journalisent normalement, mais aucun test n'est jamais impose — le
    // trafic passe toujours. Sert a mesurer l'impact reel avant d'appliquer.
    const monitorOnly = config.mode === 'monitor';

    // Get source IP
    const sourceIp = getSourceIP(req);

    // Check if token is already valid
    const token = req.cookies['anti-bot-token'] || req.headers['x-anti-bot-token'];
    if (token) {
      const result = tokenManager.verifySuccessToken(token);
      if (result.valid) {
        req.user = { antibot_token: token };
        return next();
      }
    }

    // Evaluate rules
    for (const rule of rules) {
      if (matchesRule(rule, sourceIp, req)) {
        if (rule.action === 'bypass') {
          return next();
        }
        if (rule.action === 'require-test') {
          if (monitorOnly) {
            console.log('Anti-bot [monitor]: would require test', { sourceIp, rule: rule.id });
            return next();
          }
          return res.status(401).json({
            error: 'anti-bot-required',
            testConfig: {
              plugins: rule.plugins || [],
              message: rule.name || 'Anti-bot verification required'
            }
          });
        }
      }
    }

    // Default: require test
    if (monitorOnly) {
      console.log('Anti-bot [monitor]: would require test (default rule)', { sourceIp });
      return next();
    }
    return res.status(401).json({
      error: 'anti-bot-required',
      testConfig: {
        plugins: [{ id: 'captcha-text', difficulty: 'easy' }],
        message: 'Verification required'
      }
    });
  } catch (error) {
    console.error('Anti-bot middleware error:', error);
    return res.status(500).json({ error: 'Verification error' });
  }
};

function getSourceIP(req) {
  return req.headers['x-forwarded-for']?.split(',')[0].trim() ||
         req.headers['cf-connecting-ip'] ||
         req.connection.remoteAddress ||
         req.socket.remoteAddress ||
         '0.0.0.0';
}

function matchesRule(rule, sourceIp, req) {
  const condition = rule.condition || {};

  if (condition.sourceIp) {
    const ipMatches = matchIPCondition(sourceIp, condition.sourceIp);
    if (!ipMatches) return false;
  }

  if (condition.authenticated !== undefined) {
    const isAuth = req.headers['x-forwarded-user'] || req.user;
    if (condition.authenticated !== !!isAuth) return false;
  }

  return true;
}

function matchIPCondition(sourceIp, condition) {
  const parts = condition.split(',');
  for (const part of parts) {
    const inverted = part.startsWith('!');
    const cidr = inverted ? part.substring(1) : part;

    try {
      const [ip, prefix] = cidr.split('/');
      const [a, b, c, d] = ip.split('.').map(Number);
      const [sa, sb, sc, sd] = sourceIp.split('.').map(Number);

      const prefixBits = parseInt(prefix) || 32;
      const bytesToCheck = Math.ceil(prefixBits / 8);

      let match = true;
      if (bytesToCheck >= 1 && a !== sa) match = false;
      if (bytesToCheck >= 2 && b !== sb) match = false;
      if (bytesToCheck >= 3 && c !== sc) match = false;

      if (inverted && !match) return true;
      if (!inverted && match) return true;
    } catch (e) {
      // Invalid IP/CIDR, skip
    }
  }

  return false;
}
