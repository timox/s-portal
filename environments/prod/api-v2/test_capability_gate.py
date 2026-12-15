"""Gate par capacité d'api-v2 (rôles de portail à périmètre, étape 4).

Lancer : cd environments/prod/api-v2 && python3 -m pytest -q
Aucun nom de rôle réel : les rôles de test sont déclarés ici, comme
PORTAL_ROLES les déclare en production.
"""
import importlib
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request

import pytest

ROLES = [
    {'id': 'ordinaire', 'group': 'G-ORDINAIRE',
     'capabilities': ['users.search', 'logs.read', 'fleet.view']},
    {'id': 'perimetre', 'group': 'G-PERIMETRE', 'capabilities': ['users.search'],
     'scope': {'only_groups': ['G-POP', 'G-PERIMETRE']}},
]
ADMIN = 'G-ADMIN'


@pytest.fixture(scope='module')
def api(tmp_path_factory):
    os.environ['PORTAL_ROLES'] = json.dumps(ROLES)
    os.environ['PORTAL_ADMIN_GROUP'] = ADMIN
    os.environ['AGENTS'] = ''
    os.environ['SYSLOG_DIR'] = str(tmp_path_factory.mktemp('syslog'))
    sys.path.insert(0, os.path.dirname(__file__))
    mod = importlib.import_module('api_v2')
    importlib.reload(mod)
    srv = mod.ThreadingHTTPServer(('127.0.0.1', 0), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield mod, 'http://127.0.0.1:%d' % srv.server_address[1]
    srv.shutdown()


def _get(base, path, groups):
    req = urllib.request.Request(base + path, headers={'X-Forwarded-Groups': groups})
    try:
        r = urllib.request.urlopen(req, timeout=5)
        return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_load_absent_or_invalid_fails(api):
    load_role_capabilities = api[0].load_role_capabilities
    for raw in (None, '', '{}', 'pas du json', '[{"id": "x"}]',
                '[{"id": "x", "group": "G", "capabilities": ["inconnue"]}]'):
        with pytest.raises((RuntimeError, ValueError)):
            load_role_capabilities(raw)


def test_has_capability(api):
    mod, _ = api
    assert mod.has_capability('logs.read', [ADMIN])
    assert mod.has_capability('fleet.view', ['G-ORDINAIRE'])
    assert not mod.has_capability('logs.read', ['G-PERIMETRE'])
    assert not mod.has_capability('logs.read', ['G-POP'])
    assert mod.has_capability('logs.read', ['G-PERIMETRE', 'G-ORDINAIRE'])
    with pytest.raises(ValueError):
        mod.has_capability('inconnue', [ADMIN])


@pytest.mark.parametrize('path,cap', [('/api/logs', 'logs.read'),
                                      ('/api/vms', 'fleet.view')])
def test_gate(api, path, cap):
    _, base = api
    assert _get(base, path, ADMIN)[0] == 200
    assert _get(base, path, 'X, G-ORDINAIRE')[0] == 200
    for groups in ('G-PERIMETRE', 'G-POP', ''):
        code, body = _get(base, path, groups)
        assert code == 403
        assert body == {'error': 'Capacité requise : %s' % cap,
                        'code': 'capability_required', 'capability': cap}


def test_logs_archive_gate(api):
    _, base = api
    code, body = _get(base, '/api/logs/archive', 'G-PERIMETRE')
    assert code == 403 and body['capability'] == 'logs.read'


def test_admin_only_routes_stay_admin(api):
    _, base = api
    assert _get(base, '/api/vms/fleet/capabilities', 'G-ORDINAIRE')[0] == 403
    assert _get(base, '/api/vms/fleet/capabilities', ADMIN)[0] == 200
