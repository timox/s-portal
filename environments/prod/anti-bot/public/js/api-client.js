class AntiBotClient {
  constructor(baseUrl = window.location.origin) {
    this.baseUrl = baseUrl;
  }

  async getConfig() {
    const response = await fetch(`${this.baseUrl}/api/config`);
    if (!response.ok) throw new Error('Failed to get config');
    return response.json();
  }

  async generateTest(pluginId, difficulty = 'easy') {
    // This would be called by the plugin renderer
    // The plugin would handle its own test generation
    return { pluginId, difficulty };
  }

  async submitTest(testId, response, pluginId, difficulty) {
    const apiResponse = await fetch(`${this.baseUrl}/api/test`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ testId, response, pluginId, difficulty })
    });

    if (!apiResponse.ok) {
      const error = await apiResponse.json();
      throw new Error(error.error || 'Test validation failed');
    }

    return apiResponse.json();
  }

  async validateToken(token) {
    const response = await fetch(`${this.baseUrl}/api/validate-token`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token })
    });

    if (!response.ok) {
      const error = await response.json();
      return { valid: false, error: error.error };
    }

    return response.json();
  }

  setToken(token, expiresIn, domain) {
    // Store token in localStorage (cache local a cette page) et en cookie
    // (ce que HAProxy lit, header Cookie forwarde a l'appel Lua
    // antibot-request -> /api/verify). Le nom DOIT correspondre a celui lu
    // cote serveur : req.cookies['anti-bot-token'] (verify-antibot.js).
    // domain-wide (.{{DOMAIN}}) pour que le cookie suive vers guacamole.,
    // vault., openbao., etc. — meme pattern que le cookie oauth2-proxy
    // (oauth2-proxy.cfg.j2, cookie_domains = .{{ pomeguac_domain }}).
    localStorage.setItem('anti-bot-token', token);

    const expiryDate = new Date(Date.now() + expiresIn * 1000);
    const domainAttr = domain ? `; domain=.${domain}` : '';
    document.cookie = `anti-bot-token=${token}; path=/${domainAttr}; expires=${expiryDate.toUTCString()}; SameSite=Lax; Secure`;
  }

  getToken() {
    return localStorage.getItem('anti-bot-token') || this.getCookie('anti-bot-token');
  }

  getCookie(name) {
    const value = `; ${document.cookie}`;
    const parts = value.split(`; ${name}=`);
    if (parts.length === 2) return parts.pop().split(';').shift();
    return null;
  }

  clearToken() {
    localStorage.removeItem('anti-bot-token');
    document.cookie = 'anti-bot-token=; path=/; expires=Thu, 01 Jan 1970 00:00:01 GMT;';
  }
}

// Global instance
window.antiBotClient = new AntiBotClient();
