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
  acl demo_authorized req.hdr(X-Auth-Request-Groups) -m reg (^|,)[[:space:]]*example\\-admin\\-portail[[:space:]]*(,|$)
  acl demo_authorized req.hdr(X-Auth-Request-Groups) -m reg (^|,)[[:space:]]*example\\.app\\+admin[[:space:]]*(,|$)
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

assert_status 'example-admin-portail' 200
assert_status 'example-user, example-admin-portail ,example-x' 200
assert_status 'example.app+admin' 200
assert_status 'example-admin-portail-lecture' 403
assert_status 'AUTRE-example-admin-portail' 403
assert_status 'examplexappadmin' 403

echo "ACL de groupes HAProxy : tests d'intégration réussis"
