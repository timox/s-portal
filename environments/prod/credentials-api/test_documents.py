#!/usr/bin/env python3
"""Tests des documents utiles (routes/documents.py). Base remplacée par un dict en mémoire.

    cd environments/prod/credentials-api
    CREDAPI_SKIP_BOOTSTRAP=1 pytest test_documents.py -v
"""

import datetime
import os
from unittest.mock import patch

os.environ.setdefault('ENCRYPTION_KEY', 'unit-test-encryption-key-0123456789')
os.environ.setdefault('DB_PASS', 'unit-test')
os.environ.setdefault('JSON_SECRET_KEY', '0123456789abcdef0123456789abcdef')
os.environ['CREDAPI_SKIP_BOOTSTRAP'] = '1'

import pytest  # noqa: E402

from app import app as flask_app  # noqa: E402
from routes import documents  # noqa: E402

USER = {'X-Forwarded-User': 'jean.dupont', 'X-Forwarded-Groups': 'example-user-portail'}
CORR = {'X-Forwarded-User': 'marie.corr', 'X-Forwarded-Groups': 'example-correspondants-portail'}


class FakeDB:
    """Simule les requêtes de documents.py sur une liste de dict."""
    def __init__(self):
        self.rows, self.last, self.seq = [], None, 0

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        sql = ' '.join(sql.split())
        if sql.startswith('SELECT count'):
            self.last = [{'n': len([r for r in self.rows if r['role'] == params[0]])}]
        elif sql.startswith('INSERT'):
            self.seq += 1
            row = {'id': self.seq, 'filename': params[0], 'size_bytes': params[1], 'data': params[2],
                   'uploaded_by': params[3], 'role': params[4],
                   'uploaded_at': datetime.datetime(2026, 10, 9, 10, 0)}
            self.rows.append(row)
            self.last = [row]
        elif sql.startswith('DELETE'):
            hit = [r for r in self.rows if r['id'] == params[0] and r['role'] == params[1]]
            self.rows = [r for r in self.rows if r not in hit]
            self.last = hit
        elif 'FROM sportal_document WHERE id' in sql:
            self.last = [r for r in self.rows if r['id'] == params[0]]
        else:
            self.last = list(self.rows)

    def fetchone(self):
        return self.last[0] if self.last else None

    def fetchall(self):
        return self.last

    def commit(self):
        pass

    def close(self):
        pass


@pytest.fixture
def client():
    db = FakeDB()
    flask_app.config['TESTING'] = True
    with patch.object(documents, 'get_db_connection', lambda: db), \
         patch.object(documents, 'GUAC_AGENT_URL', 'http://agent'), patch.object(documents, 'GUAC_AGENT_TOKEN', 't'):
        yield flask_app.test_client()


class FakeResp:
    def __init__(self, data, status=200):
        self.status_code, self.headers = status, {'Content-Length': str(len(data))}
        self.raw = type('R', (), {'read': lambda _s, n, decode_content=True: data[:n]})()

    def close(self):
        pass


def _add(client, data=b'%PDF-1', status=200, path='dossier/guide.pdf', headers=CORR):
    with patch.object(documents.http_requests, 'get', lambda *a, **k: FakeResp(data, status)), \
         patch.object(documents, 'GUAC_AGENT_URL', 'http://agent'), patch.object(documents, 'GUAC_AGENT_TOKEN', 't'):
        return client.post('/api/documents', headers=headers, json={'path': path})


def test_simple_user_refused_everywhere(client):
    assert client.get('/api/documents', headers=USER).status_code == 403
    assert _add(client, headers=USER).status_code == 403
    assert client.get('/api/documents/1', headers=USER).status_code == 403
    assert client.delete('/api/documents/1', headers=USER).status_code == 403


def test_roundtrip_add_list_download_delete(client):
    r = _add(client)
    assert r.status_code == 201 and r.get_json()['name'] == 'guide.pdf'
    doc_id = r.get_json()['id']
    lst = client.get('/api/documents', headers=CORR).get_json()
    assert [d['name'] for d in lst['documents']] == ['guide.pdf']
    dl = client.get('/api/documents/%d' % doc_id, headers=CORR)
    assert dl.data == b'%PDF-1' and 'attachment' in dl.headers['Content-Disposition']
    assert dl.headers['X-Content-Type-Options'] == 'nosniff'
    assert client.delete('/api/documents/%d' % doc_id, headers=CORR).status_code == 200
    assert client.get('/api/documents/%d' % doc_id, headers=CORR).status_code == 404


def test_limits_and_errors(client):
    assert client.post('/api/documents', headers=CORR, json={}).status_code == 400
    assert _add(client, status=404).status_code == 404
    assert _add(client, data=b'').status_code == 400
    with patch.object(documents, 'MAX_DOCUMENT_BYTES', 4):
        assert _add(client, data=b'12345').status_code == 413
    with patch.object(documents, 'MAX_DOCUMENTS', 1):
        assert _add(client, data=b'1').status_code == 201
        assert _add(client, data=b'1').status_code == 409
    assert documents._clean_name('../../etc/passwd') == 'etcpasswd'


def test_announcement_roundtrip(client):
    from routes import content
    store = {}
    ADMIN = {'X-Forwarded-User': 'admin.sys', 'X-Forwarded-Groups': 'example-admin-portail'}
    with patch.object(content, '_load', lambda k, d: store.get(k, d)), \
         patch.object(content, '_save', lambda k, v, by: store.__setitem__(k, v)):
        assert client.get('/api/announcement', headers=USER).get_json() == {'announcements': []}
        assert client.put('/api/announcement', headers=USER, json={'message': 'x', 'active': True}).status_code == 403
        assert client.put('/api/announcement', headers=CORR, json={'message': 'MAJ corr', 'active': True}).status_code == 200
        assert client.put('/api/announcement', headers=ADMIN, json={'message': '', 'active': True}).status_code == 400
        assert client.put('/api/announcement', headers=ADMIN, json={'message': 'x' * 501, 'active': True}).status_code == 400
        # Un admin désigne le rôle émetteur.
        r = client.put('/api/announcement', headers=ADMIN, json={'message': 'MAJ 12h30', 'active': True})
        assert r.status_code == 400 and r.get_json()['code'] == 'role_required'
        assert client.put('/api/announcement', headers=ADMIN,
                          json={'message': 'MAJ 12h30', 'active': True, 'role': 'correspondants'}).status_code == 200
        lst = client.get('/api/announcement', headers=USER).get_json()['announcements']
        assert [(a['role'], a['message']) for a in lst] == [('correspondants', 'MAJ 12h30')]
        client.put('/api/announcement', headers=ADMIN,
                   json={'message': 'MAJ 12h30', 'active': False, 'role': 'correspondants'})
        assert client.get('/api/announcement', headers=USER).get_json() == {'announcements': []}
