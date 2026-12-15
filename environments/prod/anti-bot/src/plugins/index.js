const fs = require('fs');
const path = require('path');

class PluginLoader {
  static async loadPlugins() {
    const plugins = {};
    const pluginDir = path.join(__dirname);
    const pluginFiles = fs.readdirSync(pluginDir)
      .filter(file => file !== 'index.js' && file.endsWith('.js'));

    for (const file of pluginFiles) {
      try {
        const pluginModule = require(path.join(pluginDir, file));
        const pluginId = pluginModule.id;
        plugins[pluginId] = pluginModule;
        console.log(`✓ Plugin loaded: ${pluginId} (${pluginModule.name})`);
      } catch (error) {
        console.error(`❌ Failed to load plugin ${file}: ${error.message}`);
      }
    }

    return plugins;
  }

  static validatePlugin(plugin) {
    const required = ['id', 'name', 'description', 'difficulty', 'timeout', 'generate', 'verify'];
    for (const field of required) {
      if (!(field in plugin)) {
        throw new Error(`Plugin missing required field: ${field}`);
      }
    }
    if (typeof plugin.generate !== 'function' || typeof plugin.verify !== 'function') {
      throw new Error('Plugin generate() and verify() must be functions');
    }
  }

  static async generateTest(plugin, difficulty = 'easy') {
    PluginLoader.validatePlugin(plugin);
    const testData = await plugin.generate(difficulty);
    return {
      ...testData,
      pluginId: plugin.id,
      difficulty: difficulty,
      createdAt: new Date().toISOString()
    };
  }

  static async verifyTest(plugin, testId, userResponse, secret) {
    PluginLoader.validatePlugin(plugin);
    const result = await plugin.verify(testId, userResponse, secret);
    return {
      ...result,
      pluginId: plugin.id,
      verifiedAt: new Date().toISOString()
    };
  }
}

async function loadPlugins() {
  return PluginLoader.loadPlugins();
}

module.exports = {
  loadPlugins,
  PluginLoader
};
