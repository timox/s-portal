const Database = require('better-sqlite3');
const fs = require('fs');
const path = require('path');

class SqliteStore {
  constructor(options = {}) {
    this.type = 'sqlite';
    this.options = options;
    this.db = null;
  }

  async initialize() {
    const dbPath = this.options.path;
    const dbDir = path.dirname(dbPath);

    // Create directory if it doesn't exist
    if (!fs.existsSync(dbDir)) {
      fs.mkdirSync(dbDir, { recursive: true });
    }

    this.db = new Database(dbPath);
    this.db.pragma('journal_mode = WAL');
    this.db.pragma('foreign_keys = ON');

    this.createTables();
  }

  createTables() {
    this.db.exec(`
      CREATE TABLE IF NOT EXISTS kv_store (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        expires_at INTEGER
      );

      CREATE TABLE IF NOT EXISTS test_sessions (
        test_id TEXT PRIMARY KEY,
        data TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        expires_at INTEGER NOT NULL
      );

      CREATE TABLE IF NOT EXISTS tokens (
        token TEXT PRIMARY KEY,
        data TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        expires_at INTEGER NOT NULL
      );

      CREATE TABLE IF NOT EXISTS stats (
        key TEXT PRIMARY KEY,
        value INTEGER DEFAULT 0,
        updated_at INTEGER
      );

      CREATE INDEX IF NOT EXISTS idx_kv_expires ON kv_store(expires_at);
      CREATE INDEX IF NOT EXISTS idx_test_expires ON test_sessions(expires_at);
      CREATE INDEX IF NOT EXISTS idx_token_expires ON tokens(expires_at);
    `);

    // Cleanup expired records periodically
    this.cleanupExpired();
  }

  cleanupExpired() {
    const now = Math.floor(Date.now() / 1000);
    const stmt = this.db.prepare('DELETE FROM kv_store WHERE expires_at IS NOT NULL AND expires_at < ?');
    stmt.run(now);
  }

  async set(key, value, expiresInSeconds = null) {
    const expiresAt = expiresInSeconds ? Math.floor(Date.now() / 1000) + expiresInSeconds : null;
    const stmt = this.db.prepare(`
      INSERT OR REPLACE INTO kv_store (key, value, expires_at)
      VALUES (?, ?, ?)
    `);
    stmt.run(key, JSON.stringify(value), expiresAt);
  }

  async get(key) {
    const stmt = this.db.prepare('SELECT value FROM kv_store WHERE key = ?');
    const row = stmt.get(key);
    if (row) {
      const now = Math.floor(Date.now() / 1000);
      const expiresAt = this.db.prepare('SELECT expires_at FROM kv_store WHERE key = ?').get(key).expires_at;
      if (expiresAt && expiresAt < now) {
        await this.del(key);
        return null;
      }
      return JSON.parse(row.value);
    }
    return null;
  }

  async del(key) {
    const stmt = this.db.prepare('DELETE FROM kv_store WHERE key = ?');
    stmt.run(key);
  }

  async exists(key) {
    const stmt = this.db.prepare('SELECT 1 FROM kv_store WHERE key = ? LIMIT 1');
    return stmt.get(key) !== undefined;
  }

  async ttl(key) {
    const stmt = this.db.prepare('SELECT expires_at FROM kv_store WHERE key = ?');
    const row = stmt.get(key);
    if (!row) return -2;
    if (!row.expires_at) return -1;
    const ttl = Math.floor((row.expires_at * 1000 - Date.now()) / 1000);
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
    const now = Math.floor(Date.now() / 1000);
    const expiresAt = now + expiresInSeconds;
    const stmt = this.db.prepare(`
      INSERT INTO test_sessions (test_id, data, created_at, expires_at)
      VALUES (?, ?, ?, ?)
    `);
    stmt.run(testId, JSON.stringify(testData), now, expiresAt);
    return testId;
  }

  async getTestSession(testId) {
    const stmt = this.db.prepare('SELECT data FROM test_sessions WHERE test_id = ?');
    const row = stmt.get(testId);
    if (row) {
      return JSON.parse(row.data);
    }
    return null;
  }

  async deleteTestSession(testId) {
    const stmt = this.db.prepare('DELETE FROM test_sessions WHERE test_id = ?');
    stmt.run(testId);
  }

  // Token management
  async setToken(token, tokenData, expiresInSeconds) {
    const now = Math.floor(Date.now() / 1000);
    const expiresAt = now + expiresInSeconds;
    const stmt = this.db.prepare(`
      INSERT INTO tokens (token, data, created_at, expires_at)
      VALUES (?, ?, ?, ?)
    `);
    stmt.run(token, JSON.stringify(tokenData), now, expiresAt);
  }

  async getToken(token) {
    const stmt = this.db.prepare('SELECT data FROM tokens WHERE token = ?');
    const row = stmt.get(token);
    if (row) {
      return JSON.parse(row.data);
    }
    return null;
  }

  async deleteToken(token) {
    const stmt = this.db.prepare('DELETE FROM tokens WHERE token = ?');
    stmt.run(token);
  }

  // Stats
  async incrementStat(key, value = 1) {
    const now = Math.floor(Date.now() / 1000);
    const stmt = this.db.prepare(`
      INSERT INTO stats (key, value, updated_at)
      VALUES (?, ?, ?)
      ON CONFLICT(key) DO UPDATE SET value = value + ?, updated_at = ?
    `);
    stmt.run(key, value, now, value, now);
  }

  async getStat(key) {
    const stmt = this.db.prepare('SELECT value FROM stats WHERE key = ?');
    const row = stmt.get(key);
    return row ? row.value : 0;
  }

  async getStats(pattern) {
    // Simple pattern matching (SQLite doesn't have KEYS like Redis)
    const stmt = this.db.prepare('SELECT key, value FROM stats WHERE key LIKE ?');
    const rows = stmt.all(pattern.replace('%', '%'));
    const stats = {};
    for (const row of rows) {
      stats[row.key] = row.value;
    }
    return stats;
  }

  close() {
    if (this.db) {
      this.db.close();
    }
  }
}

module.exports = SqliteStore;
