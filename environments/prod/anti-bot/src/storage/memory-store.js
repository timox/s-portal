class MemoryStore {
  constructor() {
    this.type = 'memory';
    this.data = new Map();
    this.expiries = new Map();
    this.startCleanupInterval();
  }

  startCleanupInterval() {
    // Cleanup expired entries every 60 seconds
    this.cleanupInterval = setInterval(() => {
      const now = Date.now();
      for (const [key, expiryTime] of this.expiries.entries()) {
        if (expiryTime < now) {
          this.data.delete(key);
          this.expiries.delete(key);
        }
      }
    }, 60000);
  }

  async set(key, value, expiresInSeconds = null) {
    this.data.set(key, value);
    if (expiresInSeconds) {
      this.expiries.set(key, Date.now() + expiresInSeconds * 1000);
    } else {
      this.expiries.delete(key);
    }
  }

  async get(key) {
    const expiryTime = this.expiries.get(key);
    if (expiryTime && expiryTime < Date.now()) {
      this.data.delete(key);
      this.expiries.delete(key);
      return null;
    }
    return this.data.get(key) || null;
  }

  async del(key) {
    this.data.delete(key);
    this.expiries.delete(key);
  }

  async exists(key) {
    return this.data.has(key);
  }

  async ttl(key) {
    if (!this.data.has(key)) return -2;
    const expiryTime = this.expiries.get(key);
    if (!expiryTime) return -1;
    const ttl = Math.floor((expiryTime - Date.now()) / 1000);
    return ttl > 0 ? ttl : -2;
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
    const current = (await this.get(`antibot:stat:${key}`)) || 0;
    await this.set(`antibot:stat:${key}`, current + value);
  }

  async getStat(key) {
    const value = await this.get(`antibot:stat:${key}`);
    return value || 0;
  }

  async getStats(pattern) {
    const stats = {};
    for (const [key, value] of this.data.entries()) {
      if (key.startsWith('antibot:stat:')) {
        stats[key] = value;
      }
    }
    return stats;
  }

  close() {
    clearInterval(this.cleanupInterval);
  }
}

module.exports = MemoryStore;
