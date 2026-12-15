#!/bin/bash
# inventory-from-phpipam.sh — DI-1 : Énumère VMs et adresses depuis phpIPAM
# Usage: PHPIPAM_PASS=xxxx ./inventory-from-phpipam.sh

PHPIPAM_URL="${PHPIPAM_URL:-http://phpipam.internal}"
PHPIPAM_APP="${PHPIPAM_APP:-portail}"
PHPIPAM_USER="${PHPIPAM_USER:-admin}"
PHPIPAM_PASS="${PHPIPAM_PASS}"

if [ -z "$PHPIPAM_PASS" ]; then
  echo "Usage: PHPIPAM_PASS=xxxx ./inventory-from-phpipam.sh"
  exit 1
fi

# Authentifier
TOKEN=$(curl -s -X POST "$PHPIPAM_URL/api/$PHPIPAM_APP/user/" \
  -H "Content-Type: application/json" \
  -d "{\"username\":\"$PHPIPAM_USER\",\"password\":\"$PHPIPAM_PASS\"}" \
  | jq -r '.data.token')

if [ -z "$TOKEN" ] || [ "$TOKEN" == "null" ]; then
  echo "❌ Authentification échouée"
  exit 1
fi

# Lister toutes les adresses utilisées (hostnames + IPs)
echo "VM|IP|VLAN|Subnet"
echo "---|---|---|---"

curl -s -X GET "$PHPIPAM_URL/api/$PHPIPAM_APP/addresses/" \
  -H "token: $TOKEN" | jq -r '.data[] | select(.hostname != null and .hostname != "") | "\(.hostname)|\(.ip_addr)|\(.vlanid)|\(.subnet)"' 2>/dev/null || echo "(Pas de données)"
