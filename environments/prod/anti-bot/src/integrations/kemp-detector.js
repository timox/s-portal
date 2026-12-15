/**
 * Kemp LoadMaster Integration Plugin (Optional)
 * Monitors reverse proxy traffic patterns and DDoS detection
 *
 * Configuration (via environment variables):
 * - KEMP_API_HOST: Kemp API endpoint (e.g., https://10.10.1.20)
 * - KEMP_API_USER: API username
 * - KEMP_API_PASS: API password
 * - KEMP_ENABLED: Set to 'true' to enable
 *
 * Getting API Credentials:
 * 1. Login to Kemp admin UI (port 8443)
 * 2. System → Users → Create new API user
 * 3. Grant "Read-Only" or "Read/Write" permissions
 * 4. Set username and password in environment variables
 *
 * Expected API Response Format (Virtual Service Stats):
 * {
 *   "VirtualServices": [
 *     {
 *       "Index": 1,
 *       "Nickname": "portal-ssl",
 *       "IpAddress": "203.0.113.10",
 *       "Port": 443,
 *       "Stats": {
 *         "TotalConnections": 10000,
 *         "ActiveConnections": 150,
 *         "IncomingBitsPerSec": 5000000,
 *         "OutgoingBitsPerSec": 2000000
 *       },
 *       "DDoSDetection": {
 *         "Status": "active|inactive",
 *         "BlockedIPs": ["10.10.1.100", "10.10.1.101"],
 *         "Threshold": 1000
 *       }
 *     }
 *   ]
 * }
 */

const https = require('https');
const { promisify } = require('util');

class KempDetector {
  constructor() {
    this.enabled = process.env.KEMP_ENABLED === 'true';
    this.apiHost = process.env.KEMP_API_HOST;
    this.apiUser = process.env.KEMP_API_USER;
    this.apiPass = process.env.KEMP_API_PASS;
  }

  /**
   * Check if plugin is properly configured
   */
  isConfigured() {
    return this.enabled && this.apiHost && this.apiUser && this.apiPass;
  }

  /**
   * Analyze traffic patterns from Kemp
   */
  async analyze(sourceIp, baseAlert) {
    if (!this.isConfigured()) {
      return null;
    }

    try {
      const vsStats = await this.getVirtualServiceStats();
      const ddosStatus = this.analyzeForDDoS(vsStats, sourceIp);
      const trafficPattern = this.analyzeTrafficPattern(vsStats);

      return {
        ddos_detected: ddosStatus.detected,
        blocked_at_lb: ddosStatus.blocked,
        traffic_spike: trafficPattern.spike,
        concurrent_connections: trafficPattern.activeConnections,
        bandwidth_usage: trafficPattern.bandwidth,
        vs_affected: ddosStatus.affectedServices
      };
    } catch (error) {
      console.error('Kemp API error:', error.message);
      return null; // Don't break detection
    }
  }

  /**
   * Get virtual service statistics from Kemp
   */
  async getVirtualServiceStats() {
    return new Promise((resolve, reject) => {
      const options = {
        hostname: this.apiHost.replace(/https?:\/\//, ''),
        port: 8443,
        path: '/api/vs/stats',
        method: 'GET',
        headers: {
          'Authorization': `Basic ${Buffer.from(`${this.apiUser}:${this.apiPass}`).toString('base64')}`,
          'Content-Type': 'application/json'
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
            resolve(response.VirtualServices || []);
          } catch (error) {
            reject(new Error(`Failed to parse Kemp response: ${error.message}`));
          }
        });
      });

      req.on('error', reject);
      req.end();
    });
  }

  /**
   * Analyze DDoS detection status
   */
  analyzeForDDoS(vsStats, sourceIp) {
    const detected = false;
    const blocked = false;
    const affectedServices = [];

    for (const vs of vsStats) {
      if (vs.DDoSDetection?.Status === 'active') {
        if (vs.DDoSDetection.BlockedIPs?.includes(sourceIp)) {
          affectedServices.push({
            name: vs.Nickname,
            port: vs.Port,
            reason: 'DDoS threshold exceeded'
          });
        }
      }
    }

    return {
      detected: affectedServices.length > 0,
      blocked: affectedServices.length > 0,
      affectedServices
    };
  }

  /**
   * Analyze traffic patterns for spikes
   */
  analyzeTrafficPattern(vsStats) {
    let totalConnections = 0;
    let totalBandwidth = 0;
    let maxConnections = 0;

    for (const vs of vsStats) {
      const active = vs.Stats?.ActiveConnections || 0;
      const bandwidth = vs.Stats?.IncomingBitsPerSec || 0;

      totalConnections += active;
      totalBandwidth += bandwidth;
      maxConnections = Math.max(maxConnections, active);
    }

    // Simple spike detection: if active connections > 80% of total
    const spikeThreshold = 0.8;
    const connectionRatio = totalConnections > 0 ? maxConnections / totalConnections : 0;
    const spike = connectionRatio > spikeThreshold;

    return {
      spike,
      activeConnections: totalConnections,
      bandwidth: totalBandwidth
    };
  }

  /**
   * Get metrics from Kemp
   */
  async getMetrics() {
    if (!this.isConfigured()) {
      return { status: 'not_configured' };
    }

    try {
      const stats = await this.getVirtualServiceStats();
      const totalConnections = stats.reduce((sum, vs) =>
        sum + (vs.Stats?.ActiveConnections || 0), 0
      );
      const totalBandwidth = stats.reduce((sum, vs) =>
        sum + (vs.Stats?.IncomingBitsPerSec || 0), 0
      );

      return {
        status: 'ok',
        connected: true,
        virtual_services: stats.length,
        total_connections: totalConnections,
        total_bandwidth_bps: totalBandwidth,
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
}

module.exports = KempDetector;
