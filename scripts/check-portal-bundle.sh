#!/usr/bin/env bash
# Anti-régression du bundle design-system du portail (§9 du plan de remédiation).
# Empêche que _ds_bundle.js ne se recontamine (écrans dupliqués, window.PORTAL,
# appli audio étrangère) et garantit les 13 composants DS. À câbler en CI / pre-commit.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUNDLE="$ROOT/environments/prod/portal/www/_ds_bundle.js"

[ -f "$BUNDLE" ] || { echo "Bundle introuvable: $BUNDLE" >&2; exit 1; }

required=(Badge Button Card IconButton StatusDot Banner Dialog Checkbox Field Input Select Menu Tabs)
for c in "${required[@]}"; do
  grep -qE "__ds_ns\.${c} *=" "$BUNDLE" || { echo "Composant DS absent du bundle: $c" >&2; exit 1; }
done

# Interdits : écrans dupliqués, mock PORTAL, libs audio/waveform étrangères.
forbidden=(
  'window\.PORTAL *='
  'window\.(AppsHome|RemoteConnections|PolicyEngine|RequestInspector|Sidebar|ConfigConsole|ApiReference|VpnAdmin|PageHeader) *='
  'wavesurfer' 'waveform' 'wave-image-cache' 'local-wave-inspector' 'bank-slots' 'uploads/webapp/lib'
)
for p in "${forbidden[@]}"; do
  if grep -qE "$p" "$BUNDLE"; then echo "Contenu interdit dans le bundle: $p" >&2; exit 1; fi
done

bytes="$(wc -c < "$BUNDLE")"
if [ "$bytes" -gt 100000 ]; then echo "Bundle anormalement volumineux: ${bytes} octets (>100000)" >&2; exit 1; fi

echo "Bundle du portail valide: ${bytes} octets, 13 composants DS, aucun contenu interdit."
