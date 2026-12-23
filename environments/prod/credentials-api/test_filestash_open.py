"""GET /api/applications/filestash/open : ouverture de session Filestash par le portail
(contrat : openapi.yaml, openFilestashSession). Stockage des credentials et agent mockes."""
import os
from unittest.mock import MagicMock, patch

os.environ.setdefault('ENCRYPTION_KEY', 'unit-test-encryption-key-0123456789')
os.environ.setdefault('DB_PASS', 'unit-test')
os.environ.setdefault('GUACAMOLE_DB_PASSWORD', 'unit-test')
os.environ.setdefault('JSON_SECRET_KEY', '0123456789abcdef0123456789abcdef')
os.environ['CREDAPI_SKIP_BOOTSTRAP'] = '1'

import pytest  # noqa: E402
from app import app as flask_app  # noqa: E402
from routes import session_lifecycle as sl  # noqa: E402

USER = {'X-Forwarded-User': 'jean.dupont'}
AGENT = 'http://10.0.1.89:9099'


@pytest.fixture
def client():
    flask_app.config['TESTING'] = True
    with flask_app.test_client() as c:
        yield c


def _agent_ok(token='T' * 10):
    r = MagicMock(status_code=200)
    r.json.return_value = {'status': 'ok', 'result': {'authorization': token, 'home': '/'}}
    return r


def _open(client, query, creds=('jdupont', 'secret'), post=None):
    post = post or MagicMock(return_value=_agent_ok())
    with patch.object(sl, 'FILESTASH_AGENT_URL', AGENT), \
         patch.object(sl.credential_store, 'get_default_decrypted', return_value=creds), \
         patch.object(sl.http_requests, 'post', post), \
         patch.object(sl.session_trace, 'record'):
        return client.get('/api/applications/filestash/open' + query, headers=USER), post


def test_opens_session_sets_cookie_and_redirects(client):
    resp, post = _open(client, '/NAS/Compta/2026')
    assert resp.status_code == 302
    assert resp.headers['Location'] == '/filestash/files/Compta/2026/'
    cookie = resp.headers.get('Set-Cookie')
    assert cookie.startswith('auth=TTTTTTTTTT') and 'Path=/filestash/api/' in cookie
    assert 'HttpOnly' in cookie and 'Secure' in cookie and 'SameSite=Strict' in cookie and 'Max-Age=1800' in cookie
    sent = post.call_args.kwargs['json']
    assert post.call_args.args[0] == AGENT + '/api/applications/filestash/api/internal/open'
    assert sent == {'connection': 'NAS', 'username': 'jdupont', 'password': 'secret', 'path': '/Compta/2026/'}


def test_long_token_is_split_in_chunks_like_filestash(client):
    token = 'A' * 3800 + 'B' * 3800 + 'C' * 10
    resp, _ = _open(client, '/NAS', post=MagicMock(return_value=_agent_ok(token)))
    names = [c.split('=')[0] for c in resp.headers.getlist('Set-Cookie')]
    assert names == ['auth', 'auth1', 'auth2']


def test_domain_prefix_and_suffix_are_stripped_from_the_login(client):
    for stored in ('EXAMPLE\\jdupont', 'jdupont@example.lan'):
        _, post = _open(client, '/NAS', creds=(stored, 'secret'))
        assert post.call_args.kwargs['json']['username'] == 'jdupont'


@pytest.mark.parametrize('query', [
    '/NAS;rm', '/NAS/a/../b', '/NAS/a%5Cb', '/' + 'x' * 41, '/N%20A$',
])
def test_invalid_label_or_path_is_400_and_calls_nothing(client, query):
    resp, post = _open(client, query)
    assert resp.status_code == 400
    post.assert_not_called()


@pytest.mark.parametrize('raw,expected', [
    ('.', '/'), ('./', '/'), ('Service/', '/Service/'), ('Service', '/Service/'),
    ('a//b/./c', '/a/b/c/'), ('Mes documents/Compta', '/Mes documents/Compta/'),
])
def test_path_is_normalised_without_dot_segments(client, raw, expected):
    from urllib.parse import quote
    _, post = _open(client, '/NAS/' + quote(raw, safe='/'))
    assert post.call_args.kwargs['json']['path'] == expected


def test_no_default_credential_is_404(client):
    resp, post = _open(client, '/NAS', creds=(None, None))
    assert resp.status_code == 404
    post.assert_not_called()


def test_filestash_refusal_is_403_without_cookie(client):
    refused = MagicMock(status_code=401)
    refused.json.return_value = {'status': 'error'}
    resp, _ = _open(client, '/NAS', post=MagicMock(return_value=refused))
    assert resp.status_code == 403 and 'Set-Cookie' not in resp.headers


def test_unreachable_agent_is_503(client):
    resp, _ = _open(client, '/NAS', post=MagicMock(side_effect=OSError('refused')))
    assert resp.status_code == 503 and 'Set-Cookie' not in resp.headers


def test_not_configured_is_503(client):
    with patch.object(sl, 'FILESTASH_AGENT_URL', ''):
        resp = client.get('/api/applications/filestash/open/NAS', headers=USER)
    assert resp.status_code == 503


def test_vault_down_is_503(client):
    with patch.object(sl, 'FILESTASH_AGENT_URL', AGENT), \
         patch.object(sl.credential_store, 'get_default_decrypted', side_effect=sl.openbao_store.OpenBaoError('down')):
        resp = client.get('/api/applications/filestash/open/NAS', headers=USER)
    assert resp.status_code == 503


def test_requires_authentication(client):
    with patch.object(sl, 'FILESTASH_AGENT_URL', AGENT):
        assert client.get('/api/applications/filestash/open/NAS').status_code == 401


def test_password_is_never_logged(client, caplog):
    with caplog.at_level('DEBUG'):
        _open(client, '/NAS')
        refused = MagicMock(status_code=401)
        refused.json.return_value = {}
        _open(client, '/NAS', post=MagicMock(return_value=refused))
    assert 'secret' not in caplog.text
