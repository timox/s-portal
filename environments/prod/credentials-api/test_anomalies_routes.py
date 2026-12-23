#!/usr/bin/env python3
"""Tests des routes anomalies.py (declaration d'anomalie -> changelog).

Sans base de donnees : get_db_connection mocke (pattern test_routes.py).

Lancement :
    cd environments/prod/credentials-api
    CREDAPI_SKIP_BOOTSTRAP=1 pytest test_anomalies_routes.py -v
"""

import os
from datetime import datetime
from unittest.mock import patch, MagicMock

os.environ.setdefault('ENCRYPTION_KEY', 'unit-test-encryption-key-0123456789')
os.environ.setdefault('DB_PASS', 'unit-test')
os.environ.setdefault('JSON_SECRET_KEY', '0123456789abcdef0123456789abcdef')
os.environ['CREDAPI_SKIP_BOOTSTRAP'] = '1'

import pytest  # noqa: E402
from app import app as flask_app  # noqa: E402

CORRESPONDANT = {'X-Forwarded-User': 'jean.dupont', 'X-Forwarded-Groups': 'example-correspondants-portail'}
ADMIN = {'X-Forwarded-User': 'admin.sys', 'X-Forwarded-Groups': 'example-admin-portail'}
ROW = {
    'id': 1, 'title': 'Portail inaccessible', 'description': 'Erreur 500 au login',
    'reported_by': 'jean.dupont',
    'window_from': datetime(2026, 9, 25, 8, 0), 'window_to': datetime(2026, 9, 25, 10, 0),
    'status': 'open', 'created_at': datetime(2026, 9, 25, 10, 0),
    'resolved_at': None, 'resolved_by': None,
}


@pytest.fixture
def client():
    flask_app.config['TESTING'] = True
    with flask_app.test_client() as c:
        yield c


def _fake_conn(cur):
    conn = MagicMock()
    conn.cursor.return_value = cur
    return conn


class TestCreateAnomaly:
    def test_admin_cannot_declare(self, client):
        r = client.post('/api/anomalies', json={'title': 't', 'description': 'd'}, headers=ADMIN)
        assert r.status_code == 403

    def test_missing_title_rejected(self, client):
        r = client.post('/api/anomalies', json={'title': '', 'description': 'd'}, headers=CORRESPONDANT)
        assert r.status_code == 400

    def test_correspondant_can_declare(self, client):
        cur = MagicMock()
        cur.fetchone.return_value = ROW
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)), \
             patch('routes.anomalies.session_trace.record') as trace:
            r = client.post('/api/anomalies', json={'title': 'Portail inaccessible', 'description': 'Erreur 500'},
                             headers=CORRESPONDANT)
        assert r.status_code == 201
        assert r.get_json()['anomaly']['reported_by'] == 'jean.dupont'
        trace.assert_called_once()


class TestListAnomalies:
    def test_correspondant_sees_only_own(self, client):
        cur = MagicMock()
        cur.fetchall.return_value = [ROW]
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)):
            r = client.get('/api/anomalies', headers=CORRESPONDANT)
        assert r.status_code == 200
        sql = cur.execute.call_args[0][0]
        assert 'reported_by = %s' in sql

    def test_admin_sees_all(self, client):
        cur = MagicMock()
        cur.fetchall.return_value = [ROW]
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)):
            r = client.get('/api/anomalies', headers=ADMIN)
        assert r.status_code == 200
        sql = cur.execute.call_args[0][0]
        assert 'reported_by = %s' not in sql


class TestGetAnomaly:
    def test_correspondant_cannot_see_others(self, client):
        other = dict(ROW, reported_by='quelqu.un-dautre')
        cur = MagicMock()
        cur.fetchone.return_value = other
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)):
            r = client.get('/api/anomalies/1', headers=CORRESPONDANT)
        assert r.status_code == 404

    def test_owner_can_see_own(self, client):
        cur = MagicMock()
        cur.fetchone.return_value = ROW
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)):
            r = client.get('/api/anomalies/1', headers=CORRESPONDANT)
        assert r.status_code == 200


class TestArchive:
    def test_correspondant_forbidden(self, client):
        r = client.get('/api/anomalies/1/archive', headers=CORRESPONDANT)
        assert r.status_code == 403

    def test_admin_streams_archive(self, client):
        cur = MagicMock()
        cur.fetchone.return_value = ROW
        upstream = MagicMock()
        upstream.status_code = 200
        upstream.headers = {'Content-Type': 'application/gzip',
                             'Content-Disposition': 'attachment; filename="journaux.tar.gz"'}
        upstream.iter_content.return_value = [b'abc']
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)), \
             patch('routes.anomalies.http_requests.get', return_value=upstream):
            r = client.get('/api/anomalies/1/archive', headers=ADMIN)
        assert r.status_code == 200
        assert r.content_type == 'application/gzip'


class TestResolve:
    def test_correspondant_forbidden(self, client):
        r = client.patch('/api/anomalies/1', json={'status': 'resolved'}, headers=CORRESPONDANT)
        assert r.status_code == 403

    def test_already_resolved_conflict(self, client):
        upd_cur = MagicMock()
        upd_cur.fetchone.return_value = None  # UPDATE ... WHERE status='open' -> 0 ligne
        conn = _fake_conn(upd_cur)
        with patch('routes.anomalies.get_db_connection', return_value=conn), \
             patch('routes.anomalies._fetch_anomaly', return_value=dict(ROW, status='resolved')):
            r = client.patch('/api/anomalies/1', json={'status': 'resolved'}, headers=ADMIN)
        assert r.status_code == 409

    def test_admin_resolves(self, client):
        cur = MagicMock()
        cur.fetchone.return_value = {'id': 1}
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)), \
             patch('routes.anomalies.session_trace.record'):
            r = client.patch('/api/anomalies/1', json={'status': 'resolved'}, headers=ADMIN)
        assert r.status_code == 200


class TestConvert:
    def test_correspondant_forbidden(self, client):
        r = client.post('/api/anomalies/1/convert', json={'slug': 's', 'title': 't'}, headers=CORRESPONDANT)
        assert r.status_code == 403

    def test_invalid_slug_rejected(self, client):
        cur = MagicMock()
        cur.fetchone.return_value = ROW
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)):
            r = client.post('/api/anomalies/1/convert', json={'slug': 'INVALID SLUG', 'title': 't'}, headers=ADMIN)
        assert r.status_code == 400

    def test_slug_collision(self, client):
        cur = MagicMock()
        cur.fetchone.return_value = ROW
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)), \
             patch('routes.anomalies._load', return_value={'helpPages': [{'slug': 'deja-pris'}]}):
            r = client.post('/api/anomalies/1/convert',
                             json={'slug': 'deja-pris', 'title': 't', 'body_md': 'x'}, headers=ADMIN)
        assert r.status_code == 409

    def test_convert_creates_page_and_deletes_row(self, client):
        cur = MagicMock()
        cur.fetchone.return_value = ROW
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)), \
             patch('routes.anomalies._load', return_value={'helpPages': []}), \
             patch('routes.anomalies._save') as save_mock, \
             patch('routes.anomalies.session_trace.record'):
            r = client.post('/api/anomalies/1/convert',
                             json={'slug': 'correctif-25-09', 'title': 'Correctif', 'body_md': 'Corrige.'},
                             headers=ADMIN)
        assert r.status_code == 201
        save_mock.assert_called_once()
        delete_calls = [c for c in cur.execute.call_args_list if 'DELETE' in c[0][0]]
        assert delete_calls


class TestReject:
    def test_correspondant_forbidden(self, client):
        r = client.delete('/api/anomalies/1', headers=CORRESPONDANT)
        assert r.status_code == 403

    def test_admin_rejects(self, client):
        cur = MagicMock()
        cur.fetchone.return_value = ROW
        with patch('routes.anomalies.get_db_connection', return_value=_fake_conn(cur)), \
             patch('routes.anomalies.session_trace.record'):
            r = client.delete('/api/anomalies/1', headers=ADMIN)
        assert r.status_code == 200
        delete_calls = [c for c in cur.execute.call_args_list if 'DELETE' in c[0][0]]
        assert delete_calls
