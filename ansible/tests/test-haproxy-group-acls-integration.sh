#!/usr/bin/env bash
# Valide avec le vrai parseur HAProxy la sémantique produite par
# exact_group_acls. Ce test requiert haproxy et curl ; il échoue explicitement si
# l'un manque afin de ne pas transformer une absence de dépendance en faux succès.
set -euo pipefail

command -v haproxy >/dev/null || { echo "haproxy est requis" >&2; exit 2; }
command -v curl >/dev/null || { echo "curl est requis" >&2; exit 2; }

tmpdir=$(mktemp -d)
port=${HAPROXY_TEST_PORT:-18080}
pidfile="$tmpdir/haproxy.pid"
config="$tmpdir/haproxy.cfg"

cleanup() {
  if [[ -f "$pidfile" ]]; then
    kill "$(cat "$pidfile")" 2>/dev/null || true
  fi
  rm -rf "$tmpdir"
}
trap cleanup EXIT

cat >"$config" <<EOF
global
  log stdout format raw local0
defaults
  mode http
  timeout connect 1s
  timeout client 1s
  timeout server 1s
frontend test
  bind 127.0.0.1:${port}
  acl demo_authorized req.hdr(X-Auth-Request-Groups) -m reg (^|,)[[:space:]]*GG\\-ADMIN\\-PORTAIL[[:space:]]*(,|$)
  acl demo_authorized req.hdr(X-Auth-Request-Groups) -m reg (^|,)[[:space:]]*GG\\.APP\\+ADMIN[[:space:]]*(,|$)
  http-request return status 200 if demo_authorized
  http-request return status 403
EOF

haproxy -c -f "$config"
haproxy -f "$config" -D -p "$pidfile"

for _ in $(seq 1 20); do
  if curl --silent --output /dev/null "http://127.0.0.1:${port}/"; then
    break
  fi
  sleep 0.05
done

assert_status() {
  local claim=$1 expected=$2 actual
  actual=$(curl --silent --output /dev/null --write-out '%{http_code}' \
    --header "X-Auth-Request-Groups: $claim" "http://127.0.0.1:${port}/")
  if [[ "$actual" != "$expected" ]]; then
    printf 'claim %q: attendu %s, obtenu %s\n' "$claim" "$expected" "$actual" >&2
    return 1
  fi
}

assert_status 'GG-ADMIN-PORTAIL' 200
assert_status 'GG-USER, GG-ADMIN-PORTAIL ,GG-X' 200
assert_status 'GG.APP+ADMIN' 200
assert_status 'GG-ADMIN-PORTAIL-LECTURE' 403
assert_status 'AUTRE-GG-ADMIN-PORTAIL' 403
assert_status 'GGxAPPADMIN' 403

echo "ACL de groupes HAProxy : tests d'intégration réussis"
