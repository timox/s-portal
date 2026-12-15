/**
 * Attack Detection Module
 * Monitors suspicious patterns without automatic triggering
 * Emits alerts to email when thresholds are crossed
 */

const EventEmitter = require('events');

const DEFAULT_THRESHOLDS = {
  failedAttempts: 5,
  failureWindowSeconds: 300,
  requestsPerMinute: 30,
  alertCooldownSeconds: 3600
};

const RECENT_ALERTS_MAX = 200;

class AttackDetector extends EventEmitter {
  constructor(thresholds = {}) {
    super();
    this.ipAttempts = new Map();
    this.alertSent = new Map();
    this.recentAlerts = [];
    this.setThresholds(thresholds);
  }

  getThresholds() {
    return { ...this.thresholds };
  }

  // Seuils modifiables a chaud depuis la vue admin ; valeurs hors bornes
  // ignorees (on garde la precedente) plutot que de desactiver la detection.
  setThresholds(next = {}) {
    const current = this.thresholds || { ...DEFAULT_THRESHOLDS };
    const pick = (key) => {
      const v = Number(next[key]);
      return Number.isFinite(v) && v > 0 ? Math.floor(v) : current[key];
    };
    this.thresholds = {
      failedAttempts: pick('failedAttempts'),
      failureWindowSeconds: pick('failureWindowSeconds'),
      requestsPerMinute: pick('requestsPerMinute'),
      alertCooldownSeconds: pick('alertCooldownSeconds')
    };
    return this.getThresholds();
  }

  getRecentAlerts(limit = 50) {
    return this.recentAlerts.slice(-Math.max(1, Math.min(limit, RECENT_ALERTS_MAX))).reverse();
  }

  trackFailure(sourceIp, testId) {
    const now = Date.now();
    const attempts = this._attempts(sourceIp);
    attempts.push({ timestamp: now, testId, type: 'failure' });
    this.cleanOldAttempts(sourceIp, now);

    const windowMs = this.thresholds.failureWindowSeconds * 1000;
    const recentFailures = attempts.filter(a => a.type === 'failure' && now - a.timestamp < windowMs);
    if (recentFailures.length >= this.thresholds.failedAttempts) {
      this.sendAlert('excessive_failures', sourceIp, {
        count: recentFailures.length,
        timeWindow: windowMs
      });
    }
  }

  trackSuccess(sourceIp) {
    const now = Date.now();
    this._attempts(sourceIp).push({ timestamp: now, type: 'success' });
    this.cleanOldAttempts(sourceIp, now);
  }

  trackRequest(sourceIp) {
    const now = Date.now();
    const attempts = this._attempts(sourceIp);
    attempts.push({ timestamp: now, type: 'request' });
    this.cleanOldAttempts(sourceIp, now);

    const recentRequests = attempts.filter(a => now - a.timestamp < 60000).length;
    if (recentRequests > this.thresholds.requestsPerMinute) {
      this.sendAlert('rate_limit_exceeded', sourceIp, {
        count: recentRequests,
        limit: this.thresholds.requestsPerMinute,
        timeWindow: 60000
      });
    }
  }

  _attempts(sourceIp) {
    if (!this.ipAttempts.has(sourceIp)) {
      this.ipAttempts.set(sourceIp, []);
    }
    return this.ipAttempts.get(sourceIp);
  }

  cleanOldAttempts(sourceIp, now) {
    const attempts = this.ipAttempts.get(sourceIp);
    if (!attempts) return;

    const maxWindow = Math.max(this.thresholds.failureWindowSeconds * 1000, 60000);
    const filtered = attempts.filter(a => now - a.timestamp < maxWindow);

    if (filtered.length === 0) {
      this.ipAttempts.delete(sourceIp);
    } else {
      this.ipAttempts.set(sourceIp, filtered);
    }
  }

  sendAlert(type, sourceIp, data) {
    const alertKey = `${type}:${sourceIp}`;
    const lastAlert = this.alertSent.get(alertKey);
    const now = Date.now();

    if (lastAlert && now - lastAlert < this.thresholds.alertCooldownSeconds * 1000) {
      return;
    }

    this.alertSent.set(alertKey, now);

    const alert = { type, sourceIp, data, timestamp: new Date(now).toISOString() };
    this.recentAlerts.push(alert);
    if (this.recentAlerts.length > RECENT_ALERTS_MAX) {
      this.recentAlerts.splice(0, this.recentAlerts.length - RECENT_ALERTS_MAX);
    }
    this.emit('alert', alert);
  }

  getStats(sourceIp) {
    if (!this.ipAttempts.has(sourceIp)) {
      return { attempts: 0, failures: 0, successes: 0, requests: 0 };
    }

    const attempts = this.ipAttempts.get(sourceIp);
    return {
      attempts: attempts.length,
      failures: attempts.filter(a => a.type === 'failure').length,
      successes: attempts.filter(a => a.type === 'success').length,
      requests: attempts.filter(a => a.type === 'request').length
    };
  }
}

AttackDetector.DEFAULT_THRESHOLDS = DEFAULT_THRESHOLDS;

module.exports = AttackDetector;
