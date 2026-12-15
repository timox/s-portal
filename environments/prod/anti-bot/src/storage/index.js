const RedisStore = require('./redis-store');
const SqliteStore = require('./sqlite-store');
const MemoryStore = require('./memory-store');

async function initializeStorage() {
  const storageType = (process.env.ANTIBOT_STORAGE || 'redis').toLowerCase();

  try {
    switch (storageType) {
      case 'redis':
        console.log('📍 Initializing Redis storage...');
        const redisStore = new RedisStore({
          host: process.env.ANTIBOT_REDIS_HOST || 'redis',
          port: parseInt(process.env.ANTIBOT_REDIS_PORT || '6379'),
          db: parseInt(process.env.ANTIBOT_REDIS_DB || '0'),
          password: process.env.ANTIBOT_REDIS_PASSWORD
        });
        await redisStore.connect();
        return redisStore;

      case 'sqlite':
        console.log('📍 Initializing SQLite storage...');
        const sqliteStore = new SqliteStore({
          path: process.env.ANTIBOT_SQLITE_PATH || '/data/anti-bot/db.sqlite'
        });
        await sqliteStore.initialize();
        return sqliteStore;

      case 'memory':
        console.log('📍 Initializing Memory storage (dev only)...');
        return new MemoryStore();

      default:
        throw new Error(`Unknown storage type: ${storageType}`);
    }
  } catch (error) {
    console.error(`❌ Storage initialization failed: ${error.message}`);
    console.log('⚠️  Falling back to Memory store');
    return new MemoryStore();
  }
}

module.exports = {
  initializeStorage,
  RedisStore,
  SqliteStore,
  MemoryStore
};
