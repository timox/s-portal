/**
 * Fortinet Firewall Integration Plugin (Optional)
 * Enriches attack detection with firewall logs and blocked IPs
 *
 * Configuration (via environment variables):
 * - FORTINET_API_HOST: Fortinet API endpoint (e.g., https://10.10.1.10:8443)
 * - FORTINET_API_TOKEN: API authentication token
 * - FORTINET_ENABLED: Set to 'true' to enable
 *
 * Getting API Token:
 * 1. Login to Fortinet admin UI
 * 2. Admin → API → Create new token
 * 3. Set appropriate permissions (read-only for logs recommended)
 * 4. Copy token to FORTINET_API_TOKEN environment variable
 *
 * Expected API Response Format:
 * {
 *   "status": "ok",
 *   "data": {
 *     "entries": [
 *       {
 *         "srcip": "10.10.1.100",
 *         "dstip": "203.0.113.5",
 *         "action": "drop|accept",
 *         "severity": "critical|high|medium|low",
 *         "timestamp": "2026-09-24T10:30:00Z"
 *       }
 *     ]
 *   }
 * }
 */

const https = require('https');

class FortinetDetector {
  constructor() {
    this.enabled = process.env.FORTINET_ENABLED === 'true';
    this.apiHost = process.env.FORTINET_API_HOST;
    this.apiToken = process.env.FORTINET_API_TOKEN;
  }

  /**
   * Check if plugin is properly configured
   */
  isConfigured() {
    return this.enabled && this.apiHost && this.apiToken;
  }

  /**
   * Analyze IP against Fortinet firewall data
   */
  async analyze(sourceIp, baseAlert) {
    if (!this.isConfigured()) {
      return null;
    }

    try {
      const logs = await this.getFirewallLogs(sourceIp);

      return {
        firewall_logs: logs,
        threat_level: calculateThreatLevel(logs),
        blocked: hasBlockedTraffic(logs),
        first_seen: getFirstSeen(logs),
        last_seen: getLastSeen(logs)
      };
    } catch (error) {
      console.error('Fortinet API error:', error.message);
      return null; // Don't break detection if API fails
    }
  }

  /**
   * Query Fortinet firewall logs for source IP
   */
  async getFirewallLogs(sourceIp) {
    return new Promise((resolve, reject) => {
      const requestBody = JSON.stringify({
        filter: [
          ['srcip', '==', sourceIp]
        ],
        limit: 100,
        sort_by: 'timestamp',
        sort_order: 'desc'
      });

      const options = {
        hostname: this.apiHost.replace(/https?:\/\//, ''),
        port: 8443,
        path: '/api/v2/log/forward-traffic',
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(requestBody),
          'Authorization': `Bearer ${this.apiToken}`
        },
        rejectUnauthorized: false
      };

      const req = https.request(options, (res) => {
        let data = '';

        res.on('data', chunk => {
          data += chunk;
        });

        res.on('end', () => {
          try {
            const response = JSON.parse(data);
            resolve(response.data?.entries || []);
          } catch (error) {
            reject(new Error(`Failed to parse Fortinet response: ${error.message}`));
          }
        });
      });

      req.on('error', reject);
      req.write(requestBody);
      req.end();
    });
  }

  /**
   * Get metrics from Fortinet
   */
  async getMetrics() {
    if (!this.isConfigured()) {
      return { status: 'not_configured' };
    }

    try {
      const stats = await this.getFirewallStats();
      return {
        status: 'ok',
        connected: true,
        total_logs: stats.total,
        threat_ips: stats.threatIps,
        last_update: new Date().toISOString()
      };
    } catch (error) {
      return {
        status: 'error',
        connected: false,
        error: error.message
      };
    }
  }

  /**
   * Get firewall statistics (stub)
   */
  async getFirewallStats() {
    // Implementation depends on Fortinet API specifics
    return { total: 0, threatIps: [] };
  }
}

/**
 * Helper functions
 */
function calculateThreatLevel(logs) {
  if (!logs || logs.length === 0) return 'low';

  const criticalCount = logs.filter(l => l.severity === 'critical').length;
  const highCount = logs.filter(l => l.severity === 'high').length;

  if (criticalCount > 0) return 'critical';
  if (highCount > 3) return 'high';
  if (highCount > 0) return 'medium';
  return 'low';
}

function hasBlockedTraffic(logs) {
  return logs.some(l => l.action === 'drop');
}

function getFirstSeen(logs) {
  if (!logs || logs.length === 0) return null;
  return logs[logs.length - 1].timestamp;
}

function getLastSeen(logs) {
  if (!logs || logs.length === 0) return null;
  return logs[0].timestamp;
}

module.exports = FortinetDetector;
