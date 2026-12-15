// Anti-Bot UI Main Script
class AntiBotUI {
  constructor() {
    this.client = window.antiBotClient;
    this.config = null;
    this.currentTest = null;
    this.redirectUrl = new URLSearchParams(window.location.search).get('rd');
  }

  async init() {
    try {
      // Check if already verified
      const token = this.client.getToken();
      if (token) {
        const validResult = await this.client.validateToken(token);
        if (validResult.valid) {
          this.showSuccess();
          return;
        } else {
          this.client.clearToken();
        }
      }

      // Load configuration
      this.config = await this.client.getConfig();
      console.log('Configuration loaded:', this.config);

      // Check if plugins available
      if (!this.config.plugins || this.config.plugins.length === 0) {
        this.showError('No anti-bot plugins available');
        return;
      }

      // Get plugins to display
      const requestedPlugins = new URLSearchParams(window.location.search).get('plugins');
      const pluginIds = requestedPlugins
        ? requestedPlugins.split(',')
        : this.config.plugins.map(p => p.id);

      // Show first test
      this.showTest(pluginIds[0]);
    } catch (error) {
      console.error('Initialization error:', error);
      this.showError(`Initialization failed: ${error.message}`);
    }
  }

  showLoading(message = 'Loading test...') {
    document.getElementById('loading').style.display = 'block';
    document.getElementById('test-container').style.display = 'none';
    document.getElementById('error').style.display = 'none';
    document.getElementById('success').style.display = 'none';

    if (message) {
      document.getElementById('message').textContent = message;
    }
  }

  showTest(pluginId) {
    this.showLoading();

    const plugin = this.config.plugins.find(p => p.id === pluginId);
    if (!plugin) {
      this.showError(`Plugin not found: ${pluginId}`);
      return;
    }

    // Dynamically load plugin renderer
    const scriptSrc = `/js/plugins/${pluginId}.js`;
    const script = document.createElement('script');
    script.src = scriptSrc;
    script.onload = () => {
      if (window.AntiBotPlugin) {
        const pluginUI = new window.AntiBotPlugin(this);
        pluginUI.render(plugin.difficulty);
      }
    };
    script.onerror = () => {
      this.showError(`Failed to load plugin: ${pluginId}`);
    };
    document.head.appendChild(script);
  }

  renderTestUI(html) {
    const testContainer = document.getElementById('test-container');
    testContainer.innerHTML = html;
    document.getElementById('loading').style.display = 'none';
    testContainer.style.display = 'block';
  }

  async submitTest(testId, response, pluginId, difficulty) {
    try {
      this.showLoading('Verifying response...');

      const result = await this.client.submitTest(testId, response, pluginId, difficulty);

      if (result.verified) {
        this.client.setToken(result.token, result.expiresIn, this.config && this.config.domain);
        this.showSuccess();
      } else {
        this.showError('Verification failed. Please try again.');
      }
    } catch (error) {
      console.error('Submission error:', error);
      this.showError(`Submission failed: ${error.message}`);
    }
  }

  showSuccess() {
    document.getElementById('loading').style.display = 'none';
    document.getElementById('test-container').style.display = 'none';
    document.getElementById('error').style.display = 'none';
    document.getElementById('success').style.display = 'block';

    if (this.redirectUrl) {
      document.getElementById('redirect-message').innerHTML =
        `Redirecting to <code>${this.redirectUrl}</code>...`;

      setTimeout(() => {
        window.location.href = this.redirectUrl;
      }, 2000);
    }
  }

  showError(message) {
    document.getElementById('loading').style.display = 'none';
    document.getElementById('test-container').style.display = 'none';
    document.getElementById('error').style.display = 'block';
    document.getElementById('error-message').textContent = message;
  }
}

// Initialize on DOM ready
document.addEventListener('DOMContentLoaded', () => {
  const ui = new AntiBotUI();
  ui.init();
  window.antiBotUI = ui;
});
