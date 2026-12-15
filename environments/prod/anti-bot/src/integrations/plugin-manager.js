/**
 * Integration Plugin Manager
 * Manages optional external integrations (Fortinet, Kemp, Grafana)
 * System works standalone without plugins
 */

class IntegrationPluginManager {
  constructor() {
    this.plugins = new Map();
    this.initialized = false;
  }

  /**
   * Load and register plugins
   * Each plugin is optional - system works fine without them
   */
  async loadPlugins() {
    const plugins = [
      { name: 'fortinet', path: './fortinet-detector' },
      { name: 'kemp', path: './kemp-detector' },
      { name: 'grafana', path: './grafana-metrics' }
    ];

    for (const plugin of plugins) {
      try {
        const PluginClass = require(plugin.path);
        const instance = new PluginClass();

        // Only register if properly configured
        if (instance.isConfigured()) {
          this.plugins.set(plugin.name, instance);
          console.log(`✓ Plugin loaded: ${plugin.name}`);
        } else {
          console.log(`⊘ Plugin available but not configured: ${plugin.name}`);
        }
      } catch (error) {
        console.log(`⊘ Plugin ${plugin.name} not available: ${error.message}`);
      }
    }

    this.initialized = true;
  }

  /**
   * Get plugin instance
   */
  getPlugin(name) {
    return this.plugins.get(name);
  }

  /**
   * List available plugins
   */
  listPlugins() {
    return Array.from(this.plugins.keys());
  }

  /**
   * Enrich detection with plugin data
   * Each plugin contributes additional context without blocking
   */
  async enrichDetection(sourceIp, baseAlert) {
    const enriched = { ...baseAlert };

    for (const [name, plugin] of this.plugins.entries()) {
      try {
        const pluginData = await plugin.analyze(sourceIp, baseAlert);
        if (pluginData) {
          enriched[name] = pluginData;
        }
      } catch (error) {
        console.error(`Error enriching data from ${name}:`, error.message);
        // Continue with other plugins, don't block
      }
    }

    return enriched;
  }

  /**
   * Get combined metrics from all plugins
   */
  async getMetrics() {
    const metrics = {
      timestamp: new Date().toISOString(),
      plugins: {}
    };

    for (const [name, plugin] of this.plugins.entries()) {
      try {
        metrics.plugins[name] = await plugin.getMetrics();
      } catch (error) {
        console.error(`Error getting metrics from ${name}:`, error.message);
      }
    }

    return metrics;
  }
}

module.exports = IntegrationPluginManager;
