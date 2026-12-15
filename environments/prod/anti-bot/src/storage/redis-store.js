const { createClient } = require('redis');

class RedisStore {
  constructor(options = {}) {
    this.type = 'redis';
    this.options = options;
    this.client = null;
  }

  async connect() {
    this.client = createClient({
      socket: {
        host: this.options.host,
        port: this.options.port,
        reconnectStrategy: (retries) => Math.min(retries * 50, 500)
      },
      database: this.options.db,
      password: this.options.password
    });

    this.client.on('error', (err) => console.error('❌ Redis error:', err));
    this.client.on('connect', () => console.log('✓ Redis connected'));

    await this.client.connect();
  }

  async disconnect() {
    if (this.client) {
      await this.client.quit();
    }
  }

  async set(key, value, expiresInSeconds = null) {
    const options = {};
    if (expiresInSeconds) {
      options.EX = expiresInSeconds;
    }
    await this.client.set(key, JSON.stringify(value), options);
  }

  async get(key) {
    const value = await this.client.get(key);
    return value ? JSON.parse(value) : null;
  }

  async del(key) {
    await this.client.del(key);
  }

  async exists(key) {
    return (await this.client.exists(key)) === 1;
  }

  async ttl(key) {
    return await this.client.ttl(key);
  }

  // Configuration management
  async getConfig() {
    return this.get('antibot:config');
  }

  async setConfig(config) {
    await this.set('antibot:config', config);
  }

  // Test session management
  async createTestSession(testId, testData, expiresInSeconds = 300) {
    await this.set(`antibot:test:${testId}`, testData, expiresInSeconds);
    return testId;
  }

  async getTestSession(testId) {
    return this.get(`antibot:test:${testId}`);
  }

  async deleteTestSession(testId) {
    await this.del(`antibot:test:${testId}`);
  }

  // Token management
  async setToken(token, tokenData, expiresInSeconds) {
    await this.set(`antibot:token:${token}`, tokenData, expiresInSeconds);
  }

  async getToken(token) {
    return this.get(`antibot:token:${token}`);
  }

  async deleteToken(token) {
    await this.del(`antibot:token:${token}`);
  }

  // Stats
  async incrementStat(key, value = 1) {
    await this.client.incrBy(key, value);
    // Set expiry for daily stats (reset at midnight UTC)
    const now = new Date();
    const tomorrow = new Date(now);
    tomorrow.setUTCHours(24, 0, 0, 0);
    const secondsUntilMidnight = Math.floor((tomorrow - now) / 1000);
    await this.client.expire(key, secondsUntilMidnight);
  }

  async getStat(key) {
    const value = await this.client.get(key);
    return value ? parseInt(value) : 0;
  }

  async getStats(pattern) {
    const keys = await this.client.keys(pattern);
    const stats = {};
    for (const key of keys) {
      stats[key] = await this.getStat(key);
    }
    return stats;
  }
}

module.exports = RedisStore;
