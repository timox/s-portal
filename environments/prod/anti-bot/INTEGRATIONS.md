# Optional Integration Plugins

The anti-bot system works autonomously without external dependencies. Optional integrations with Fortinet, Kemp, and Grafana can be added to enrich attack detection and correlate with infrastructure metrics.

**Core Principle**: The system functions normally even if all optional plugins are disabled or unavailable. Integrations gracefully degrade — failures do not affect core anti-bot functionality.

---

## Overview

| Integration | Purpose | Status | Environment Variables |
|---|---|---|---|
| **Fortinet 200G** | Enrich detection with firewall logs & threat intelligence | Optional | `FORTINET_ENABLED`, `FORTINET_API_HOST`, `FORTINET_API_TOKEN` |
| **Kemp LoadMaster** | Analyze reverse proxy traffic patterns & DDoS detection | Optional | `KEMP_ENABLED`, `KEMP_API_HOST`, `KEMP_API_USER`, `KEMP_API_PASS` |
| **Grafana/InfluxDB** | Correlate attacks with system metrics (CPU, requests, errors) | Optional | `GRAFANA_ENABLED`, `GRAFANA_API_URL`, `GRAFANA_API_TOKEN`, `GRAFANA_DATASOURCE_ID` |

---

## 1. Fortinet 200G Firewall

### What It Does

Queries Fortinet firewall logs to enrich attack detection:
- Identifies if source IP has been blocked at firewall level
- Calculates threat severity (critical/high/medium/low)
- Shows first/last time IP was seen in firewall logs
- Tracks specific firewall actions (drop, accept)

### Setup Steps

#### Step 1: Create API User on Fortinet Admin UI

1. **Access Fortinet Admin UI** → `https://<fortinet-ip>:8443`
2. **Administration → API → Create New API User**
3. **Settings**:
   - Username: `antibot-api` (or similar)
   - Password: Generate strong password
   - Permissions: **Read-Only** (no write access needed)

#### Step 2: Configure Environment Variables

```bash
# Inventaire (pomeguac_antibot_*) + OpenBao apps/antibot — rendu par Ansible, pas de .env
FORTINET_ENABLED=true
FORTINET_API_HOST=https://10.10.1.10:8443
FORTINET_API_TOKEN=<bearer-token-from-api-admin>
```

**Finding the API Token**:
- If using API key authentication: Copy the API key as Bearer token
- If using username/password: Fortinet generates a temporary session token (not suitable for long-running services)
- **Recommended**: Use Fortinet API token/key mode with `Authorization: Bearer <token>`

#### Step 3: Verify Connection

```bash
docker logs antibot 2>&1 | grep -i "fortinet"
# Expected: "✓ Plugin loaded: fortinet"
# Or: "⊘ Plugin available but not configured: fortinet"
```

### API Endpoint Reference

**Endpoint**: `POST /api/v2/log/forward-traffic`

**Request Body**:
```json
{
  "filter": [
    ["srcip", "==", "<source-ip>"]
  ],
  "limit": 100,
  "sort_by": "timestamp",
  "sort_order": "desc"
}
```

**Response Format**:
```json
{
  "status": "ok",
  "data": {
    "entries": [
      {
        "srcip": "10.10.1.100",
        "dstip": "203.0.113.5",
        "action": "drop|accept",
        "severity": "critical|high|medium|low",
        "timestamp": "2026-09-24T10:30:00Z"
      }
    ]
  }
}
```

### Detection Integration

When attack detected on source IP, system queries:
```
Fortinet → Logs for srcip=<attack-ip> → Returns:
  - Threat level (critical/high/medium/low)
  - Whether traffic was blocked (action=drop)
  - First seen / Last seen timestamps
```

This enriches the alert email with firewall context.

### Troubleshooting

| Issue | Cause | Solution |
|-------|-------|----------|
| "Plugin not configured" | Missing env vars | Set `FORTINET_ENABLED=true` + URL + token |
| 401 Unauthorized | Invalid token | Verify API token in Fortinet admin → API |
| No logs returned | Source IP not in logs | Try manually in Fortinet UI to verify IP is logged |
| Certificate error | Self-signed HTTPS | Docker container uses `rejectUnauthorized: false` |

---

## 2. Kemp LoadMaster

### What It Does

Analyzes reverse proxy traffic from Kemp to detect infrastructure-level anomalies:
- DDoS detection status per virtual service
- Traffic spike detection (active connections > 80% of total)
- Bandwidth usage patterns
- Virtual services affected by anomalies

### Setup Steps

#### Step 1: Create API User on Kemp Admin UI

1. **Access Kemp Admin UI** → `https://<kemp-ip>:8443`
2. **System → Users → Create New API User**
3. **Settings**:
   - Username: `antibot-monitor` (or similar)
   - Password: Generate strong password
   - Permissions: **Read-Only** (DDoS detection only)

#### Step 2: Configure Environment Variables

```bash
# Inventaire (pomeguac_antibot_*) + OpenBao apps/antibot — rendu par Ansible, pas de .env
KEMP_ENABLED=true
KEMP_API_HOST=https://10.10.1.20:8443
KEMP_API_USER=antibot-monitor
KEMP_API_PASS=<strong-password>
```

#### Step 3: Verify Connection

```bash
docker logs antibot 2>&1 | grep -i "kemp"
# Expected: "✓ Plugin loaded: kemp"
```

### API Endpoint Reference

**Endpoint**: `GET /api/vs/stats`

**Authentication**: Basic Auth (base64 username:password)

**Request Headers**:
```
Authorization: Basic <base64(username:password)>
Content-Type: application/json
```

**Response Format**:
```json
{
  "VirtualServices": [
    {
      "Index": 1,
      "Nickname": "portal-ssl",
      "IpAddress": "203.0.113.10",
      "Port": 443,
      "Stats": {
        "TotalConnections": 10000,
        "ActiveConnections": 150,
        "IncomingBitsPerSec": 5000000,
        "OutgoingBitsPerSec": 2000000
      },
      "DDoSDetection": {
        "Status": "active|inactive",
        "BlockedIPs": ["10.10.1.100", "10.10.1.101"],
        "Threshold": 1000
      }
    }
  ]
}
```

### Detection Integration

When attack detected on source IP, system queries:
```
Kemp → Virtual Service Stats → Analyzes:
  1. Is IP in DDoS BlockedIPs list?
  2. What services are affected?
  3. Are there traffic spikes during attack window?
```

### Troubleshooting

| Issue | Cause | Solution |
|-------|-------|----------|
| "Plugin not configured" | Missing env vars | Set `KEMP_ENABLED=true` + host + user + pass |
| 401 Unauthorized | Wrong credentials | Verify username/password in Kemp admin → Users |
| 403 Forbidden | User lacks permissions | Ensure user has "Read-Only" or better permission |
| No DDoS data | DDoS detection disabled on VS | Enable DDoS detection in Kemp virtual service settings |

---

## 3. Grafana / InfluxDB Metrics

### What It Does

Correlates attack detection with system-level metrics:
- Request rate during attack window
- Error rate spike
- Response time (p99 percentile)
- CPU/Memory/Disk IO usage
- Identifies whether attack is systemic or targeted

### Setup Steps

#### Step 1: Create Service Account Token

1. **Access Grafana Admin UI** → `https://<grafana-ip>:3000`
2. **Administration → Service Accounts → Create New Service Account**
3. **Settings**:
   - Name: `antibot-monitor`
   - Role: **Editor** (needs read access to data sources & queries)
4. **Add Token**:
   - Click "Add token"
   - Copy token immediately (not shown again)

#### Step 2: Identify InfluxDB Datasource ID

1. **Configuration → Data Sources**
2. Find your InfluxDB datasource
3. Note the datasource ID from URL: `/d/<datasource-id>`

Or query via API:
```bash
curl -H "Authorization: Bearer <token>" \
  https://grafana.example.com/api/datasources | jq '.[] | select(.name=="InfluxDB")'
```

#### Step 3: Configure Environment Variables

```bash
# Inventaire (pomeguac_antibot_*) + OpenBao apps/antibot — rendu par Ansible, pas de .env
GRAFANA_ENABLED=true
GRAFANA_API_URL=https://monitoring.internal:3000
GRAFANA_API_TOKEN=<service-account-token>
GRAFANA_DATASOURCE_ID=1  # Default is often 1, may differ in your setup
```

#### Step 4: Verify Connection

```bash
docker logs antibot 2>&1 | grep -i "grafana"
# Expected: "✓ Plugin loaded: grafana"
```

### API Endpoint Reference

**Endpoint**: `POST /api/ds/query`

**Request Headers**:
```
Authorization: Bearer <service-account-token>
Content-Type: application/json
X-GF-From-Now: 1h
X-GF-To: now
```

**Request Body**:
```json
{
  "datasourceId": 1,
  "queries": [
    {
      "refId": "A",
      "query": "SELECT mean(\"value\") FROM \"http_requests\" WHERE time > 1695556200s AND time <= 1695559800s GROUP BY time(5m)",
      "format": "json",
      "intervalFactor": 1,
      "maxDataPoints": 43200
    }
  ],
  "from": "1695556200000",
  "to": "1695559800000"
}
```

**Response Format**:
```json
{
  "results": [
    {
      "series": [
        {
          "name": "http_requests",
          "columns": ["time", "value"],
          "values": [
            ["2026-09-24T10:30:00Z", 1500],
            ["2026-09-24T10:31:00Z", 2000]
          ]
        }
      ]
    }
  ]
}
```

### Detection Integration

When attack detected, system queries last hour of metrics and correlates:
```
Attack at 10:30 UTC
  ↓
Query Grafana metrics (09:30-10:30 UTC window)
  ↓
If request_rate spike → "Likely volumetric attack"
If error_rate spike → "Likely application-layer attack"
If CPU spike → "Likely resource exhaustion"
```

### Troubleshooting

| Issue | Cause | Solution |
|-------|-------|----------|
| "Plugin not configured" | Missing env vars | Set `GRAFANA_ENABLED=true` + URL + token |
| 401 Unauthorized | Invalid token | Verify service account token in Grafana admin |
| 403 Forbidden | Token lacks permissions | Ensure service account has "Editor" role |
| Empty metrics | InfluxDB datasource ID incorrect | Verify datasource ID via `/api/datasources` |
| Query timeout | InfluxDB slow query | Check InfluxDB performance or reduce time window |

---

## Configuration Validation

### Check All Plugins

```bash
# View plugin loading status
docker logs antibot 2>&1 | grep "Plugin"

# Expected output:
# ✓ Plugin loaded: fortinet
# ⊘ Plugin available but not configured: kemp
# ✓ Plugin loaded: grafana
```

### Test Individual Plugins via Metrics Endpoint

```bash
# Get all plugin metrics
GET /api/applications/antibot/api/stats   # API unifiée (en dev : curl http://localhost:5000/api/stats)

# Response includes:
{
  "timestamp": "2026-09-24T10:30:00Z",
  "plugins": {
    "fortinet": {
      "status": "ok",
      "connected": true,
      "total_logs": 2541,
      "threat_ips": 15,
      "last_update": "2026-09-24T10:29:45Z"
    },
    "kemp": {
      "status": "ok",
      "connected": true,
      "virtual_services": 5,
      "total_connections": 2500,
      "total_bandwidth_bps": 52000000
    },
    "grafana": {
      "status": "error",
      "connected": false,
      "error": "Unauthorized"
    }
  }
}
```

---

## Deployment (production : Ansible + OpenBao)

The compose file is **rendered by Ansible** (`roles/pomeguac_antibot/templates/
docker-compose.yml.j2`); nothing is edited by hand and no `.env` is involved.
An integration is enabled when its host is set in the inventory; its token
lives in the OpenBao document `apps/antibot` (set by hand, never generated).

| Integration | Inventory (`group_vars/all/main.yml`) | OpenBao `apps/antibot` key |
|---|---|---|
| Fortinet | `pomeguac_antibot_fortinet_host` | `fortinet_token` |
| Kemp (upstream OWASP WAF) | `pomeguac_antibot_kemp_host`, `pomeguac_antibot_kemp_user` | `kemp_password` |
| Grafana | `pomeguac_antibot_grafana_url`, `pomeguac_antibot_grafana_datasource_id` | `grafana_token` |

```bash
ansible-playbook ansible/deploy-antibot.yml
```

Empty host = plugin not loaded; the service keeps working without it.

### Verification

*Administration › Anti-bot › Intégrations* in the portal, or through the unified
API: `GET /api/applications/antibot/api/admin/integrations` returns
`{ integrations: [{ name, configured, metrics }] }`.

---

## Support & Troubleshooting

### Debug Individual Plugin

```bash
# From the controller
ansible-playbook ansible/manage.yml --tags "logs,antibot"
# Or on the core VM
docker logs antibot 2>&1 | grep -i "plugin"
```

### Disable a Problematic Plugin

Empty its host variable in the inventory and redeploy:

```bash
ansible-playbook ansible/deploy-antibot.yml
```

The core system continues unaffected (`GET /api/applications/antibot/api/health`).

### Verify API Token Formats

Each integration expects specific authentication format:

| Integration | Auth Format | How to Get |
|---|---|---|
| **Fortinet** | Bearer Token (HTTP header) | Fortinet Admin → API → Generate Token |
| **Kemp** | Basic Auth (username:password) | Kemp Admin → Users → View Password |
| **Grafana** | Bearer Token (Service Account) | Grafana Admin → Service Accounts → Add Token |

---

**Last Updated**: 2026-09-24
**Maintained By**: Anti-Bot Development Team
