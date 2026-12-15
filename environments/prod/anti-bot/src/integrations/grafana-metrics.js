/**
 * Grafana Metrics Integration Plugin (Optional)
 * Correlates attack detection with system metrics via Grafana InfluxDB
 *
 * Configuration (via environment variables):
 * - GRAFANA_API_URL: Grafana API endpoint (e.g., https://monitoring.internal:3000)
 * - GRAFANA_API_TOKEN: API service account token (not user token)
 * - GRAFANA_ENABLED: Set to 'true' to enable
 * - GRAFANA_DATASOURCE_ID: InfluxDB datasource ID (optional, default 1)
 *
 * Getting API Token:
 * 1. Login to Grafana Admin UI
 * 2. Configuration → Service Accounts → Create new service account
 * 3. Add Token with Editor role (read metrics only)
 * 4. Copy token to GRAFANA_API_TOKEN environment variable
 *
 * Expected API Response Format (Query results):
 * {
 *   "results": [
 *     {
 *       "series": [
 *         {
 *           "name": "http_requests",
 *           "columns": ["time", "value"],
 *           "values": [
 *             ["2026-09-24T10:30:00Z", 1500],
 *             ["2026-09-24T10:31:00Z", 2000]
 *           ]
 *         }
 *       ]
 *     }
 *   ]
 * }
 */

const https = require('https');

class GrafanaMetrics {
  constructor() {
    this.enabled = process.env.GRAFANA_ENABLED === 'true';
    this.apiUrl = process.env.GRAFANA_API_URL;
    this.apiToken = process.env.GRAFANA_API_TOKEN;
    this.datasourceId = process.env.GRAFANA_DATASOURCE_ID || 1;
  }

  /**
   * Check if plugin is properly configured
   */
  isConfigured() {
    return this.enabled && this.apiUrl && this.apiToken;
  }

  /**
   * Analyze metrics during attack detection
   */
  async analyze(sourceIp, baseAlert) {
    if (!this.isConfigured()) {
      return null;
    }

    try {
      const metrics = await this.queryMetrics();

      return {
        request_rate: metrics.requestRate,
        error_rate: metrics.errorRate,
        response_time_p99: metrics.responseTimeP99,
        cpu_usage: metrics.cpuUsage,
        memory_usage: metrics.memoryUsage,
        disk_io: metrics.diskIO,
        correlation: correlateMetricsWithAttack(metrics, baseAlert)
      };
    } catch (error) {
      console.error('Grafana API error:', error.message);
      return null; // Don't break detection
    }
  }

  /**
   * Query metrics from Grafana/InfluxDB
   * Fetches last hour of metrics
   */
  async queryMetrics() {
    return new Promise((resolve, reject) => {
      const now = Math.floor(Date.now() / 1000);
      const oneHourAgo = now - 3600;

      const influxQuery = `
        SELECT
          mean("value") as mean_requests,
          max("value") as max_requests
        FROM "http_requests"
        WHERE time > ${oneHourAgo}s AND time <= ${now}s
        GROUP BY time(5m)
      `;

      const requestBody = JSON.stringify({
        datasourceId: this.datasourceId,
        queries: [
          {
            refId: 'A',
            query: influxQuery,
            format: 'json',
            intervalFactor: 1,
            maxDataPoints: 43200
          }
        ],
        from: `${oneHourAgo}000`,
        to: `${now}000`
      });

      const urlObj = new URL(this.apiUrl);
      const options = {
        hostname: urlObj.hostname,
        port: urlObj.port || 443,
        path: '/api/ds/query',
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(requestBody),
          'Authorization': `Bearer ${this.apiToken}`,
          'X-GF-From-Now': '1h',
          'X-GF-To': 'now'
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
            const metrics = parseMetricsResponse(response);
            resolve(metrics);
          } catch (error) {
            reject(new Error(`Failed to parse Grafana response: ${error.message}`));
          }
        });
      });

      req.on('error', reject);
      req.write(requestBody);
      req.end();
    });
  }

  /**
   * Get metrics dashboard health
   */
  async getMetrics() {
    if (!this.isConfigured()) {
      return { status: 'not_configured' };
    }

    try {
      const metrics = await this.queryMetrics();
      return {
        status: 'ok',
        connected: true,
        request_rate_mean: metrics.requestRate?.mean || 0,
        request_rate_max: metrics.requestRate?.max || 0,
        error_rate: metrics.errorRate || 0,
        response_time_p99: metrics.responseTimeP99 || 0,
        cpu_usage: metrics.cpuUsage || 0,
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

/**
 * Parse InfluxDB query response into metrics object
 */
function parseMetricsResponse(response) {
  const metrics = {
    requestRate: { mean: 0, max: 0 },
    errorRate: 0,
    responseTimeP99: 0,
    cpuUsage: 0,
    memoryUsage: 0,
    diskIO: 0
  };

  if (!response.results || response.results.length === 0) {
    return metrics;
  }

  const result = response.results[0];
  if (!result.series || result.series.length === 0) {
    return metrics;
  }

  const series = result.series[0];
  if (!series.values || series.values.length === 0) {
    return metrics;
  }

  // Last value in series
  const lastValue = series.values[series.values.length - 1];
  if (lastValue && lastValue.length >= 2) {
    metrics.requestRate.max = parseFloat(lastValue[1]) || 0;
  }

  // Calculate mean from all values
  if (series.values.length > 0) {
    const sum = series.values.reduce((acc, val) => acc + (parseFloat(val[1]) || 0), 0);
    metrics.requestRate.mean = Math.round(sum / series.values.length);
  }

  return metrics;
}

/**
 * Correlate metrics with attack indicators
 */
function correlateMetricsWithAttack(metrics, baseAlert) {
  const correlations = [];

  if (metrics.requestRate.max > 1000) {
    correlations.push({
      metric: 'request_rate',
      value: metrics.requestRate.max,
      severity: 'high',
      description: 'Request rate spike detected during attack window'
    });
  }

  if (metrics.errorRate > 10) {
    correlations.push({
      metric: 'error_rate',
      value: metrics.errorRate,
      severity: 'medium',
      description: 'Elevated error rate correlates with attack timeframe'
    });
  }

  if (metrics.cpuUsage > 80) {
    correlations.push({
      metric: 'cpu_usage',
      value: metrics.cpuUsage,
      severity: 'high',
      description: 'CPU spike during attack detection'
    });
  }

  return {
    count: correlations.length,
    indicators: correlations,
    likely_systemic: correlations.length > 0 ? true : false
  };
}

module.exports = GrafanaMetrics;
