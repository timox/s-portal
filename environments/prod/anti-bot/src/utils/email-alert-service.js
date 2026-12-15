/**
 * Email Alert Service
 * Sends email notifications for attack detection events
 */

const nodemailer = require('nodemailer');

class EmailAlertService {
  constructor() {
    this.transporter = this.initializeTransporter();
    this.setRecipients(process.env.ANTIBOT_ALERT_EMAIL || '');
    this.serviceName = process.env.ANTIBOT_SERVICE_NAME || 'Anti-Bot Service';
    this.domain = process.env.DOMAIN || 'localhost';
  }

  getRecipients() {
    return [...this.alertRecipients];
  }

  // Destinataires modifiables a chaud depuis la vue admin. Liste vide = pas
  // d'envoi (l'alerte reste visible dans l'historique du detecteur).
  setRecipients(list) {
    const raw = Array.isArray(list) ? list : String(list || '').split(',');
    this.alertRecipients = raw.map(e => String(e).trim()).filter(e => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e));
    return this.getRecipients();
  }

  /**
   * Initialize email transporter
   */
  initializeTransporter() {
    const smtpHost = process.env.SMTP_HOST || 'localhost';
    const smtpPort = parseInt(process.env.SMTP_PORT || '25');
    const smtpUser = process.env.SMTP_USER;
    const smtpPass = process.env.SMTP_PASS;

    if (!smtpUser && !smtpPass) {
      return nodemailer.createTransport({
        host: smtpHost,
        port: smtpPort,
        secure: smtpPort === 465,
        tls: { rejectUnauthorized: false }
      });
    }

    return nodemailer.createTransport({
      host: smtpHost,
      port: smtpPort,
      secure: smtpPort === 465,
      auth: {
        user: smtpUser,
        pass: smtpPass
      },
      tls: { rejectUnauthorized: false }
    });
  }

  /**
   * Send alert email
   */
  async sendAlert(alert) {
    if (this.alertRecipients.length === 0) {
      return;
    }
    try {
      const subject = this.buildSubject(alert.type);
      const html = this.buildEmailBody(alert);
      const text = this.buildTextBody(alert);

      const mailOptions = {
        from: process.env.SMTP_FROM || 'noreply@example.com',
        to: this.alertRecipients.join(','),
        subject,
        html,
        text
      };

      await this.transporter.sendMail(mailOptions);
      console.log(`[ALERT EMAIL] Sent: ${subject}`);
    } catch (error) {
      console.error('[ALERT EMAIL] Failed to send:', error.message);
    }
  }

  /**
   * Build email subject
   */
  buildSubject(alertType) {
    const subjects = {
      'excessive_failures': `🚨 ${this.serviceName}: Excessive Failed Attempts Detected`,
      'rate_limit_exceeded': `🚨 ${this.serviceName}: Rate Limit Exceeded`
    };
    return subjects[alertType] || `🚨 ${this.serviceName}: Alert`;
  }

  /**
   * Build HTML email body
   */
  buildEmailBody(alert) {
    const { type, sourceIp, data, timestamp } = alert;

    const descriptions = {
      'excessive_failures': `
        <p>An IP address has made excessive failed anti-bot test attempts.</p>
        <ul>
          <li><strong>Failed Attempts:</strong> ${data.count}</li>
          <li><strong>Time Window:</strong> ${(data.timeWindow / 60000).toFixed(1)} minutes</li>
          <li><strong>Source IP:</strong> <code>${sourceIp}</code></li>
          <li><strong>Detection Time:</strong> ${timestamp}</li>
        </ul>
        <p><strong>Recommended Action:</strong> Review the pattern and consider manually activating anti-bot protection if suspicious.</p>
      `,
      'rate_limit_exceeded': `
        <p>An IP address has exceeded the request rate limit.</p>
        <ul>
          <li><strong>Requests Made:</strong> ${data.count}</li>
          <li><strong>Rate Limit:</strong> ${data.limit} requests per minute</li>
          <li><strong>Source IP:</strong> <code>${sourceIp}</code></li>
          <li><strong>Detection Time:</strong> ${timestamp}</li>
        </ul>
        <p><strong>Recommended Action:</strong> Monitor for continued suspicious activity. If the pattern persists, manually activate anti-bot protection.</p>
      `
    };

    const description = descriptions[type] || '<p>An alert has been triggered by the Anti-Bot service.</p>';

    return `
      <html>
        <head>
          <style>
            body { font-family: Arial, sans-serif; color: #333; line-height: 1.6; }
            .container { max-width: 600px; margin: 0 auto; }
            .header { background-color: #dc2626; color: white; padding: 20px; border-radius: 5px 5px 0 0; }
            .content { background-color: #f9fafb; padding: 20px; border: 1px solid #ddd; }
            .footer { background-color: #f0f0f0; padding: 10px; text-align: center; font-size: 12px; }
            code { background-color: #e5e7eb; padding: 2px 6px; border-radius: 3px; font-family: monospace; }
            a { color: #2563eb; text-decoration: none; }
            a:hover { text-decoration: underline; }
            .cta-button {
              display: inline-block;
              background-color: #2563eb;
              color: white;
              padding: 10px 20px;
              text-decoration: none;
              border-radius: 5px;
              margin-top: 15px;
            }
          </style>
        </head>
        <body>
          <div class="container">
            <div class="header">
              <h2>${this.buildSubject(type)}</h2>
            </div>
            <div class="content">
              ${description}
              <p><a href="http://${this.domain}/anti-bot/admin" class="cta-button">Go to Admin Dashboard</a></p>
            </div>
            <div class="footer">
              <p>This is an automated alert from ${this.serviceName}. Do not reply to this email.</p>
            </div>
          </div>
        </body>
      </html>
    `;
  }

  /**
   * Build plain text email body
   */
  buildTextBody(alert) {
    const { type, sourceIp, data, timestamp } = alert;

    let description = '';
    if (type === 'excessive_failures') {
      description = `
Failed Attempts: ${data.count}
Time Window: ${(data.timeWindow / 60000).toFixed(1)} minutes
Source IP: ${sourceIp}
Detection Time: ${timestamp}
      `;
    } else if (type === 'rate_limit_exceeded') {
      description = `
Requests Made: ${data.count}
Rate Limit: ${data.limit} requests per minute
Source IP: ${sourceIp}
Detection Time: ${timestamp}
      `;
    }

    return `
${this.buildSubject(type)}

${description}

Review the admin dashboard to manage the anti-bot protection:
http://${this.domain}/anti-bot/admin

This is an automated alert. Do not reply to this email.
    `.trim();
  }
}

module.exports = EmailAlertService;
