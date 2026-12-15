const crypto = require('crypto');
const { v4: uuidv4 } = require('uuid');

class TokenManager {
  constructor(secret = process.env.ANTIBOT_TOKEN_SECRET || 'dev-secret-change-in-prod') {
    this.secret = secret;
  }

  generate(payload = {}, expiresInSeconds = 86400) {
    const token = this.createSignedToken(payload, expiresInSeconds);
    return {
      token,
      expiresIn: expiresInSeconds,
      expiresAt: new Date(Date.now() + expiresInSeconds * 1000).toISOString()
    };
  }

  createSignedToken(payload, expiresInSeconds) {
    const header = {
      alg: 'HS256',
      typ: 'JWT'
    };

    const now = Math.floor(Date.now() / 1000);
    const claims = {
      ...payload,
      iat: now,
      exp: now + expiresInSeconds,
      jti: uuidv4()
    };

    const headerEncoded = Buffer.from(JSON.stringify(header)).toString('base64url');
    const claimsEncoded = Buffer.from(JSON.stringify(claims)).toString('base64url');
    const signature = this.sign(`${headerEncoded}.${claimsEncoded}`);

    return `${headerEncoded}.${claimsEncoded}.${signature}`;
  }

  verify(token) {
    try {
      const parts = token.split('.');
      if (parts.length !== 3) {
        return { valid: false, error: 'Invalid token format' };
      }

      const [headerEncoded, claimsEncoded, signature] = parts;
      const expectedSignature = this.sign(`${headerEncoded}.${claimsEncoded}`);

      if (!this.secureCompare(signature, expectedSignature)) {
        return { valid: false, error: 'Invalid signature' };
      }

      const claims = JSON.parse(Buffer.from(claimsEncoded, 'base64url').toString());
      const now = Math.floor(Date.now() / 1000);

      if (claims.exp < now) {
        return { valid: false, error: 'Token expired' };
      }

      return { valid: true, payload: claims };
    } catch (error) {
      return { valid: false, error: error.message };
    }
  }

  sign(message) {
    return crypto
      .createHmac('sha256', this.secret)
      .update(message)
      .digest('base64url');
  }

  secureCompare(a, b) {
    return crypto.timingSafeEqual(Buffer.from(a), Buffer.from(b));
  }

  createTestSessionToken(testId, expiresInSeconds = 300) {
    return this.generate(
      {
        type: 'test-session',
        testId,
        sub: 'antibot-test'
      },
      expiresInSeconds
    );
  }

  verifyTestSessionToken(token) {
    const result = this.verify(token);
    if (!result.valid) return result;
    if (result.payload.type !== 'test-session') {
      return { valid: false, error: 'Invalid token type' };
    }
    return result;
  }

  createSuccessToken(sourceIp, difficulty = 'easy', expiresInSeconds = 86400) {
    return this.generate(
      {
        type: 'antibot-success',
        sourceIp,
        difficulty,
        completedAt: new Date().toISOString()
      },
      expiresInSeconds
    );
  }

  verifySuccessToken(token) {
    const result = this.verify(token);
    if (!result.valid) return result;
    if (result.payload.type !== 'antibot-success') {
      return { valid: false, error: 'Invalid token type' };
    }
    return result;
  }
}

module.exports = TokenManager;
