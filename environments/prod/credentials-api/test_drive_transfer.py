"""POST /api/applications/guacamole-web/drives/file/transfer : déplacement d'un
fichier du drive Guacamole vers Fichiers (La Suite Drive), au nom de
l'utilisateur. Agent du drive et API externe de Fichiers mockés."""
import os
from unittest.mock import MagicMock, patch

os.environ.setdefault('ENCRYPTION_KEY', 'unit-test-encryption-key-0123456789')
os.environ.setdefault('DB_PASS', 'unit-test')
os.environ.setdefault('GUACAMOLE_DB_PASSWORD', 'unit-test')
os.environ.setdefault('JSON_SECRET_KEY', '0123456789abcdef0123456789abcdef')
os.environ['CREDAPI_SKIP_BOOTSTRAP'] = '1'

import pytest  # noqa: E402
import requests  # noqa: E402
from app import app as flask_app  # noqa: E402
from routes import drive as dr  # noqa: E402

URL = '/api/applications/guacamole-web/drives/file/transfer'
HEADERS = {'X-Forwarded-User': 'jean.dupont', 'X-Forwarded-Access-Token': 'tok-123'}
FICHIERS = 'http://10.0.1.91:8085'
POLICY = ('https://fichiers.example.org/drive-media-storage/item/f1/rapport.pdf'
          '?X-Amz-Signature=abc&X-Amz-Expires=60')


@pytest.fixture
def client():
    flask_app.config['TESTING'] = True
    with flask_app.test_client() as c:
        yield c


def _resp(status=200, json=None, headers=None):
    r = MagicMock(status_code=status, ok=200 <= status < 300, headers=headers or {})
    r.json.return_value = json if json is not None else {}
    return r


def _agent_file(size='11'):
    h = {'Content-Length': size} if size is not None else {}
    return _resp(200, headers=h)


def _fichiers_ok(existing_folder=True):
    """Réponses successives de l'API externe : liste, (création dossier), fichier, fin."""
    calls = []
    folder = {'results': [{'id': 'd1', 'title': 'Depuis Guacamole', 'depth': 1}]} if existing_folder \
        else {'results': [{'id': 'x', 'title': 'Depuis Guacamole', 'depth': 3}]}
    seq = [_resp(200, folder)]
    if not existing_folder:
        seq.append(_resp(201, {'id': 'd2'}))
    seq += [_resp(201, {'id': 'f1', 'policy': POLICY}), _resp(200, {})]

    def fake(method, url, **kw):
        calls.append((method, url, kw))
        return seq.pop(0)
    return fake, calls


def _run(client, query='?path=rapport.pdf', get=None, request=None, put=None, delete=None,
         headers=HEADERS):
    fake, calls = _fichiers_ok()
    request = request or MagicMock(side_effect=fake)
    get = get or MagicMock(return_value=_agent_file())
    put = put or MagicMock(return_value=_resp(200))
    delete = delete or MagicMock(return_value=_resp(200, {'status': 'ok'}))
    with patch.object(dr, 'GUAC_AGENT_URL', 'http://agent'), \
         patch.object(dr, 'GUAC_AGENT_TOKEN', 't'), \
         patch.object(dr, 'FICHIERS_URL', FICHIERS), \
         patch.object(dr, 'FICHIERS_HOSTNAME', 'fichiers.example.org'), \
         patch.object(dr, '_agent_url', lambda p: 'http://agent' + p), \
         patch.object(dr, '_headers', lambda: {}), \
         patch.object(dr.http_requests, 'get', get), \
         patch.object(dr.http_requests, 'request', request), \
         patch.object(dr.http_requests, 'put', put), \
         patch.object(dr.http_requests, 'delete', delete):
        resp = client.post(URL + query, headers=headers)
    return resp, {'get': get, 'request': request, 'put': put, 'delete': delete, 'calls': calls}


def test_moves_file_into_existing_folder_then_deletes_from_drive(client):
    resp, m = _run(client)
    assert resp.status_code == 200
    assert resp.get_json() == {'status': 'ok', 'itemId': 'f1', 'folder': 'Depuis Guacamole',
                               'deletedFromDrive': True}
    methods_urls = [(c.args[0], c.args[1]) for c in m['request'].call_args_list]
    assert methods_urls == [
        ('GET', FICHIERS + '/external_api/v1.0/items/'),
        ('POST', FICHIERS + '/external_api/v1.0/items/d1/children/'),
        ('POST', FICHIERS + '/external_api/v1.0/items/f1/upload-ended/'),
    ]
    first = m['request'].call_args_list[0].kwargs
    assert first['headers'] == {'Authorization': 'Bearer tok-123', 'Host': 'fichiers.example.org'}
    created = m['request'].call_args_list[1].kwargs['json']
    assert created == {'type': 'file', 'filename': 'rapport.pdf', 'size': 11}
    # Dépôt sur l'URL signée, par le frontal interne, Host public conservé.
    put = m['put'].call_args
    assert put.args[0] == (FICHIERS + '/drive-media-storage/item/f1/rapport.pdf'
                           '?X-Amz-Signature=abc&X-Amz-Expires=60')
    assert put.kwargs['headers'] == {'Host': 'fichiers.example.org', 'Content-Length': '11'}
    # Le drive est lu puis vidé pour CET utilisateur uniquement.
    assert m['get'].call_args.args[0] == 'http://agent/drives/jean.dupont/file'
    assert m['delete'].call_args.args[0] == 'http://agent/drives/jean.dupont/file'
    assert m['delete'].call_args.kwargs['params'] == {'path': 'rapport.pdf'}


def test_stream_body_is_sent_with_content_length_only():
    """Le corps passé à requests ne doit pas déclencher Transfer-Encoding: chunked
    (nginx refuse chunked + Content-Length : 400)."""
    import io
    body = dr._SizedStream(io.BytesIO(b'hello'), 5)
    req = requests.Request('PUT', 'http://x/a', data=body,
                           headers={'Content-Length': '5'}).prepare()
    assert req.headers.get('Content-Length') == '5'
    assert 'Transfer-Encoding' not in req.headers


def test_signed_acl_header_is_sent(client):
    policy = POLICY + '&X-Amz-SignedHeaders=content-length%3Bhost%3Bx-amz-acl'
    fake, _ = _fichiers_ok()

    def with_acl(method, url, **kw):
        r = fake(method, url, **kw)
        if url.endswith('/children/'):
            r.json.return_value = {'id': 'f1', 'policy': policy}
        return r
    resp, m = _run(client, request=MagicMock(side_effect=with_acl))
    assert resp.status_code == 200
    assert m['put'].call_args.kwargs['headers']['x-amz-acl'] == 'private'


def test_creates_folder_when_absent_at_root(client):
    fake, _ = _fichiers_ok(existing_folder=False)
    resp, m = _run(client, request=MagicMock(side_effect=fake))
    assert resp.status_code == 200
    second = m['request'].call_args_list[1]
    assert second.args[:2] == ('POST', FICHIERS + '/external_api/v1.0/items/')
    assert second.kwargs['json'] == {'type': 'folder', 'title': 'Depuis Guacamole'}
    assert m['request'].call_args_list[2].args[1].endswith('/items/d2/children/')


def test_inactive_token_is_403_token_rejected(client):
    r = _resp(401); r.text = '{"detail":"Introspected user is not active"}'
    resp, m = _run(client, request=MagicMock(return_value=r))
    assert resp.status_code == 403
    assert resp.get_json()['code'] == 'fichiers_token_rejected'
    m['delete'].assert_not_called()


def test_fichiers_refusal_is_403_and_drive_untouched(client):
    r = _resp(401); r.text = '{"detail":"Invalid token"}'
    resp, m = _run(client, request=MagicMock(return_value=r))
    assert resp.status_code == 403
    assert resp.get_json()['code'] == 'fichiers_refused'
    m['put'].assert_not_called()
    m['delete'].assert_not_called()


def test_failed_upload_keeps_file_in_drive(client):
    resp, m = _run(client, put=MagicMock(return_value=_resp(403)))
    assert resp.status_code == 502
    assert resp.get_json()['code'] == 'fichiers_error'
    m['delete'].assert_not_called()


def test_fichiers_unreachable_is_502(client):
    resp, m = _run(client, request=MagicMock(side_effect=requests.ConnectionError()))
    assert resp.status_code == 502
    assert resp.get_json()['code'] == 'upstream_unreachable'
    m['delete'].assert_not_called()


def test_missing_access_token_is_401_and_calls_nothing(client):
    resp, m = _run(client, headers={'X-Forwarded-User': 'jean.dupont'})
    assert resp.status_code == 401
    assert resp.get_json()['code'] == 'access_token_missing'
    m['get'].assert_not_called()
    m['request'].assert_not_called()


def test_missing_path_is_400(client):
    resp, m = _run(client, query='')
    assert resp.status_code == 400
    m['request'].assert_not_called()


def test_agent_error_is_relayed_and_fichiers_not_called(client):
    resp, m = _run(client, get=MagicMock(return_value=_resp(404, {'error': 'introuvable'})))
    assert resp.status_code == 404
    m['request'].assert_not_called()


def test_unknown_size_is_502(client):
    resp, m = _run(client, get=MagicMock(return_value=_agent_file(size=None)))
    assert resp.status_code == 502
    assert resp.get_json()['code'] == 'upstream_invalid'
    m['request'].assert_not_called()


def test_not_configured_is_503(client):
    with patch.object(dr, 'FICHIERS_URL', ''):
        resp = client.post(URL + '?path=a', headers=HEADERS)
    assert resp.status_code == 503


def test_delete_failure_still_200_but_reported(client):
    resp, _ = _run(client, delete=MagicMock(return_value=_resp(500)))
    assert resp.status_code == 200
    assert resp.get_json()['deletedFromDrive'] is False


FILES_URL = '/api/applications/guacamole-web/drives/files'


@pytest.mark.parametrize('fichiers_url, expected', [(FICHIERS, True), ('', False)])
def test_files_listing_reports_whether_fichiers_is_deployed(client, fichiers_url, expected):
    listing = _resp(200, {'files': [{'path': 'a.txt', 'name': 'a.txt'}], 'count': 1, 'total_bytes': 1})
    with patch.object(dr, 'GUAC_AGENT_URL', 'http://agent'), \
         patch.object(dr, 'GUAC_AGENT_TOKEN', 't'), \
         patch.object(dr, 'FICHIERS_URL', fichiers_url), \
         patch.object(dr, 'FICHIERS_HOSTNAME', 'fichiers.example.org'), \
         patch.object(dr, '_agent_url', lambda p: 'http://agent' + p), \
         patch.object(dr, '_headers', lambda: {}), \
         patch.object(dr, '_scan_verdicts', lambda: {}), \
         patch.object(dr.http_requests, 'get', MagicMock(return_value=listing)):
        resp = client.get(FILES_URL, headers=HEADERS)
    assert resp.status_code == 200
    assert resp.get_json()['transferToFichiers'] is expected


def test_empty_drive_also_reports_fichiers_flag(client):
    with patch.object(dr, 'GUAC_AGENT_URL', 'http://agent'), \
         patch.object(dr, 'GUAC_AGENT_TOKEN', 't'), \
         patch.object(dr, 'FICHIERS_URL', ''), \
         patch.object(dr, '_agent_url', lambda p: 'http://agent' + p), \
         patch.object(dr, '_headers', lambda: {}), \
         patch.object(dr.http_requests, 'get', MagicMock(return_value=_resp(404))):
        resp = client.get(FILES_URL, headers=HEADERS)
    assert resp.get_json()['transferToFichiers'] is False
