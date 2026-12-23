#!/usr/bin/env python3
"""Tests du wildcard (cert_export.parse_bundle/build_files, routes /api/certs/wildcard,
export multi-formats). Stockage OpenBao remplacé par un dict en mémoire.

    cd environments/prod/credentials-api
    CREDAPI_SKIP_BOOTSTRAP=1 pytest test_certs.py -v
"""

import datetime
import io
import json
import os
from unittest.mock import patch

os.environ.setdefault('ENCRYPTION_KEY', 'unit-test-encryption-key-0123456789')
os.environ.setdefault('DB_PASS', 'unit-test')
os.environ.setdefault('JSON_SECRET_KEY', '0123456789abcdef0123456789abcdef')
os.environ['CREDAPI_SKIP_BOOTSTRAP'] = '1'

import pytest  # noqa: E402
from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.hazmat.primitives.serialization import pkcs12  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402

import cert_export  # noqa: E402
import openbao_certs  # noqa: E402
import openbao_pki  # noqa: E402
from app import app as flask_app  # noqa: E402

USER = {'X-Forwarded-User': 'jean.dupont'}
ADMIN = {'X-Forwarded-User': 'admin.sys', 'X-Forwarded-Groups': 'example-admin-portail'}


def _issue(cn, san, issuer=None, issuer_key=None, days=30):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    b = (x509.CertificateBuilder().subject_name(name)
         .issuer_name(issuer.subject if issuer else name).public_key(key.public_key())
         .serial_number(x509.random_serial_number())
         .not_valid_before(now - datetime.timedelta(days=10)).not_valid_after(now + datetime.timedelta(days=days)))
    if san:
        b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in san]), critical=False)
    cert = b.sign(issuer_key or key, hashes.SHA256())
    return cert, key


def _pem(c):
    return c.public_bytes(serialization.Encoding.PEM).decode()


def _key_pem(k):
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                           serialization.NoEncryption()).decode()


@pytest.fixture(scope='module')
def pki():
    ca, ca_key = _issue('Test CA', None)
    leaf, leaf_key = _issue('*.example.test', ['*.example.test', 'example.test'], ca, ca_key)
    return {'ca': _pem(ca), 'leaf': _pem(leaf), 'key': _key_pem(leaf_key), 'ca_key': _key_pem(ca_key)}


class TestParseBundle:
    def test_valid_bundle_in_one_text(self, pki):
        p = cert_export.parse_bundle(pki['ca'] + pki['leaf'], pki['key'])
        assert p['fqdn'] == '*.example.test'
        assert p['chain_length'] == 1
        assert p['cert'].count('BEGIN CERTIFICATE') == 1  # leaf seul, réordonné

    def test_chain_given_separately(self, pki):
        p = cert_export.parse_bundle(pki['leaf'], pki['key'], pki['ca'])
        assert p['chain_length'] == 1

    def test_key_mismatch(self, pki):
        with pytest.raises(ValueError, match='ne correspond'):
            cert_export.parse_bundle(pki['leaf'], pki['ca_key'])

    def _enc_key(self, pki):
        return serialization.load_pem_private_key(pki['key'].encode(), None).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b'kpass')).decode()

    def test_encrypted_key_without_password_refused(self, pki):
        with pytest.raises(ValueError, match='chiffrée'):
            cert_export.parse_bundle(pki['leaf'], self._enc_key(pki))

    def test_encrypted_key_decrypted_with_password(self, pki):
        p = cert_export.parse_bundle(pki['leaf'], self._enc_key(pki), pki['ca'], 'kpass')
        assert 'ENCRYPTED' not in p['key'] and 'BEGIN PRIVATE KEY' in p['key']

    def test_encrypted_key_wrong_password(self, pki):
        with pytest.raises(ValueError, match='incorrect'):
            cert_export.parse_bundle(pki['leaf'], self._enc_key(pki), None, 'nope')

    def test_plain_key_ignores_key_password(self, pki):
        assert cert_export.parse_bundle(pki['leaf'], pki['key'], None, 'x')['fqdn'] == '*.example.test'

    def test_non_wildcard_refused(self):
        c, k = _issue('www.example.test', ['www.example.test'])
        with pytest.raises(ValueError, match='wildcard'):
            cert_export.parse_bundle(_pem(c), _key_pem(k))

    def test_expired_refused(self):
        c, k = _issue('*.example.test', ['*.example.test'], days=-2)
        with pytest.raises(ValueError, match='expiré'):
            cert_export.parse_bundle(_pem(c), _key_pem(k))

    def test_foreign_cert_refused(self, pki):
        other, _ = _issue('Autre CA', None)
        with pytest.raises(ValueError, match='étranger'):
            cert_export.parse_bundle(pki['leaf'] + pki['ca'] + _pem(other), pki['key'])


class TestBuildFiles:
    def test_only_unprotected_formats_stored(self, pki):
        p = cert_export.parse_bundle(pki['leaf'], pki['key'], pki['ca'])
        files = cert_export.build_files(p)
        assert set(files) == {f['id'] for f in cert_export.FORMATS} - cert_export.PROTECTED
        assert cert_export.PROTECTED == {'pfx', 'p12', 'jks', 'key-encrypted'}
        assert files['haproxy'].count(b'BEGIN CERTIFICATE') == 2 and b'PRIVATE KEY' in files['haproxy']
        assert b'PRIVATE KEY' not in files['fullchain']

    def test_protected_formats_render_with_password(self, pki):
        p = cert_export.parse_bundle(pki['leaf'], pki['key'], pki['ca'])
        pfx = cert_export.render('pfx', p['cert'], p['key'], p['chain'], 'passw0rd')
        key, cert, cas = pkcs12.load_key_and_certificates(pfx, b'passw0rd')
        assert key is not None and len(cas) == 1
        assert b'ENCRYPTED' in cert_export.render('key-encrypted', p['cert'], p['key'], p['chain'], 'passw0rd')
        assert cert_export.render('jks', p['cert'], p['key'], p['chain'], 'passw0rd')[:4] == bytes.fromhex('feedfeed')

    def test_jks_needs_6_chars(self, pki):
        p = cert_export.parse_bundle(pki['leaf'], pki['key'], pki['ca'])
        with pytest.raises(ValueError, match='6 caract'):
            cert_export.render('jks', p['cert'], p['key'], p['chain'], 'abc')


@pytest.fixture
def client():
    flask_app.config['TESTING'] = True
    with flask_app.test_client() as c:
        yield c


@pytest.fixture
def store():
    box = {}

    def put(meta, files, by, at):
        box['rec'] = dict(meta, uploaded_by=by, uploaded_at=at,
                          files={k: __import__('base64').b64encode(v).decode() for k, v in files.items()})
    with patch.object(openbao_certs, 'get_wildcard', lambda: box.get('rec')), \
         patch.object(openbao_certs, 'put_wildcard', put), \
         patch.object(openbao_certs, 'delete_wildcard', lambda: box.pop('rec', None)):
        yield box


def _ticket(client):
    r = client.post('/api/certs/wildcard/upload-ticket', headers=ADMIN)
    assert r.status_code == 200
    return {'X-Upload-Ticket': r.get_json()['ticket']}


def _put(client, ticket, body):
    return client.put('/api/certs/wildcard/upload', headers=ticket, json=body)


class TestWildcardRoutes:
    def test_requires_admin(self, client):
        assert client.get('/api/certs/wildcard', headers=USER).status_code == 403
        assert client.post('/api/certs/wildcard/upload-ticket', headers=USER).status_code == 403

    def test_upload_without_valid_ticket_refused(self, client, store, pki):
        body = {'cert': pki['leaf'], 'key': pki['key']}
        assert client.put('/api/certs/wildcard/upload', json=body).status_code == 401
        assert client.put('/api/certs/wildcard/upload', headers={'X-Upload-Ticket': 'x'}, json=body).status_code == 401
        assert 'rec' not in store

    def test_drive_ticket_is_not_valid_for_wildcard(self, client, store, pki):
        from auth import sign_upload_ticket
        t = {'X-Upload-Ticket': sign_upload_ticket('drive-upload', 'jean.dupont')}
        r = _put(client, t, {'cert': pki['leaf'], 'key': pki['key']})
        assert r.status_code == 401 and 'rec' not in store

    def test_absent(self, client, store):
        assert client.get('/api/certs/wildcard', headers=ADMIN).get_json() == {'present': False}
        assert client.get('/api/certs/wildcard/export/pfx', headers=ADMIN).status_code == 404

    def test_put_missing_key(self, client, store, pki):
        r = _put(client, _ticket(client), {'cert': pki['leaf']})
        assert r.status_code == 400 and 'rec' not in store

    def test_put_invalid_writes_nothing(self, client, store, pki):
        r = _put(client, _ticket(client), {'cert': pki['leaf'], 'key': pki['ca_key']})
        assert r.status_code == 422 and 'rec' not in store

    def test_put_then_read_and_export(self, client, store, pki):
        r = _put(client, _ticket(client),
                 {'cert': pki['leaf'], 'chain': pki['ca'], 'key': pki['key']})
        assert r.status_code == 201
        body = r.get_json()
        assert body['fqdn'] == '*.example.test' and 'key' not in body and 'files' not in body
        assert body['uploaded_by'] == 'admin.sys'
        mat = client.get('/api/certs/wildcard/material', headers=ADMIN).get_json()
        assert 'PRIVATE KEY' in mat['key'] and mat['chain'].count('BEGIN CERTIFICATE') == 1
        assert body['formats'] == sorted(cert_export.FORMATS_BY_ID)
        for fmt in ('pfx', 'p12', 'jks', 'der', 'haproxy', 'key-encrypted'):
            e = client.get('/api/certs/wildcard/export/' + fmt, headers=dict(ADMIN, **{'X-Export-Password': 'passw0rd'}))
            assert e.status_code == 200
            assert 'wildcard.example.test.' in e.headers['Content-Disposition']
        # Mot de passe choisi au téléchargement : un second export prend un autre mot de passe.
        e = client.get('/api/certs/wildcard/export/pfx', headers=dict(ADMIN, **{'X-Export-Password': 'autre-mdp'}))
        assert pkcs12.load_key_and_certificates(e.data, b'autre-mdp')[0] is not None
        assert client.get('/api/certs/wildcard/export/zip', headers=ADMIN).status_code == 400
        assert client.delete('/api/certs/wildcard', headers=ADMIN).get_json() == {'deleted': True}
        assert client.get('/api/certs/wildcard', headers=ADMIN).get_json() == {'present': False}


class TestOnTheFlyExport:
    def test_le_export_with_password_header(self, client, pki):
        rec = {'cert': pki['leaf'] + pki['ca'], 'key': pki['key']}
        with patch.object(openbao_certs, 'get_subdomain_cert', return_value=rec), \
             patch.object(openbao_certs, 'get_subdomain_file', return_value=None):
            r = client.get('/api/certs/letsencrypt/app.example.test/export/pfx',
                           headers=dict(ADMIN, **{'X-Export-Password': 'passw0rd'}))
            assert r.status_code == 200
            assert pkcs12.load_key_and_certificates(r.data, b'passw0rd')[0] is not None
            # Format protégé sans mot de passe : refusé, jamais d'archive non protégée.
            for fmt in ('key-encrypted', 'pfx', 'p12', 'jks'):
                assert client.get('/api/certs/letsencrypt/app.example.test/export/' + fmt,
                                  headers=ADMIN).status_code == 400

    def test_formats_catalogue(self, client):
        f = client.get('/api/certs/formats', headers=ADMIN).get_json()['formats']
        assert {x['id'] for x in f} >= {'pfx', 'p7b', 'der', 'haproxy'}


class TestStoredFormatsAtIssue:
    """LE et PKI interne : formats non protégés générés à l'émission (sans mot de
    passe) et servis tels quels ; formats protégés produits au téléchargement."""

    def test_le_issue_stores_every_format(self, client, pki):
        rec = {'cert': pki['leaf'] + pki['ca'], 'key': pki['key']}  # lego : certificat + chaîne
        saved = {}
        with patch('routes.certs._acme_broker', return_value=(200, {'fqdn': 'app.example.test'})), \
             patch.object(openbao_certs, 'get_subdomain_cert', return_value=rec), \
             patch.object(openbao_certs, 'put_subdomain_files', lambda f, files: saved.update(files)):
            r = client.post('/api/certs/letsencrypt', headers=ADMIN, json={'fqdn': 'app.example.test'})
        assert r.status_code == 200
        assert set(saved) == set(cert_export.FORMATS_BY_ID) - cert_export.PROTECTED

    def test_le_export_serves_stored_file(self, client, pki):
        rec = {'cert': pki['leaf'], 'key': pki['key']}
        with patch.object(openbao_certs, 'get_subdomain_cert', return_value=rec), \
             patch.object(openbao_certs, 'get_subdomain_file', return_value=b'STORED'):
            r = client.get('/api/certs/letsencrypt/app.example.test/export/der', headers=ADMIN)
            assert r.status_code == 200 and r.data == b'STORED'
            assert 'app.example.test.der' in r.headers['Content-Disposition']
            # Archive stockée par une ancienne version (mot de passe peut-être perdu) : ignorée, regénérée.
            j = client.get('/api/certs/letsencrypt/app.example.test/export/jks', headers=dict(ADMIN, **{'X-Export-Password': 'passw0rd'}))
        assert j.status_code == 200 and j.data != b'STORED' and j.data[:4] == bytes.fromhex('feedfeed')

    def test_pki_issue_stores_every_format(self, client, pki):
        vault = {'data': {'serial_number': 'aa:bb:cc:dd:ee:ff:00:11', 'certificate': pki['leaf'],
                          'private_key': pki['key'], 'ca_chain': [pki['ca']], 'expiration': 1900000000}}
        written = {}

        def fake_request(method, sub, payload=None):
            if method == 'POST' and sub.startswith('pki/issue/'):
                # rôle en key_type=any : sans type explicite, OpenBao répond 400
                assert payload['key_type'] == 'rsa' and payload['key_bits'] == 2048
                return vault
            if method == 'POST':
                written.update(payload['data'])
            return {}
        with patch.object(openbao_pki, '_request', fake_request):
            r = client.post('/api/certs/pki', headers=ADMIN, json={'common_name': 'app.example.test'})
        assert r.status_code == 201
        assert set(written['files']) == set(cert_export.FORMATS_BY_ID) - cert_export.PROTECTED
        assert 'files' not in r.get_json()

    def test_pki_export_serves_stored_file_and_material_hides_files(self, client, pki):
        import base64
        meta = {'common_name': 'app.example.test', 'serial_number': 'aa:bb:cc:dd:ee:ff:00:11',
                'certificate': pki['leaf'], 'private_key': pki['key'], 'ca_chain': pki['ca'],
                'files': {'pem': base64.b64encode(b'STORED').decode(),
                          'pfx': base64.b64encode(b'OLD-LOCKED').decode()}}
        with patch.object(openbao_pki, 'get_pki_material', lambda serial: dict(meta)):
            r = client.get('/api/certs/pki/aa:bb:cc:dd:ee:ff:00:11/export/pem', headers=ADMIN)
            assert r.status_code == 200 and r.data == b'STORED'
            x = client.get('/api/certs/pki/aa:bb:cc:dd:ee:ff:00:11/export/pfx', headers=dict(ADMIN, **{'X-Export-Password': 'passw0rd'}))
            assert x.status_code == 200 and pkcs12.load_key_and_certificates(x.data, b'passw0rd')[0] is not None
            m = client.get('/api/certs/pki/aa:bb:cc:dd:ee:ff:00:11/material', headers=ADMIN).get_json()
        assert m['stored'] is True and 'files' not in m


# --- Inventaire (GET /api/certs/inventory) ----------------------------------

import cert_inventory  # noqa: E402

TH = {'info_days': 45, 'plan_days': 30, 'critical_days': 14}


def test_status_seuils():
    assert [cert_inventory.status(d, TH) for d in (-1, 0, 14, 15, 30, 31, 45, 46)] == \
        ['expired', 'critical', 'critical', 'plan', 'plan', 'info', 'info', 'ok']


def test_inventory_route(monkeypatch):
    short, _ = _issue('court.example.org', ['court.example.org'], days=10)
    long_, _ = _issue('long.example.org', ['long.example.org'], days=200)
    monkeypatch.setattr('routes.certs.CERT_THRESHOLDS', {k: str(v) for k, v in TH.items()})
    monkeypatch.setattr(openbao_certs, 'get_wildcard_file', lambda fmt: None)
    monkeypatch.setattr(openbao_certs, 'list_subdomain_fqdns', lambda: ['court.example.org'])
    monkeypatch.setattr(openbao_certs, 'get_subdomain_cert', lambda f: {'cert': short.public_bytes(serialization.Encoding.PEM).decode()})

    def pki_down():
        raise openbao_pki.OpenBaoError('coffre fermé')
    monkeypatch.setattr(openbao_pki, 'list_pki_certs', pki_down)
    r = flask_app.test_client().get('/api/certs/inventory', headers=ADMIN)
    assert r.status_code == 200
    body = r.get_json()
    assert [i['subject'] for i in body['items']] == ['court.example.org']
    assert body['items'][0]['status'] == 'critical' and body['items'][0]['renewal'] == 'on-demand'
    assert {s['name']: s['ok'] for s in body['sources']} == {'sectigo': True, 'letsencrypt': True, 'openbao-pki': False}


def test_inventory_pki_revoked(monkeypatch):
    long_, _ = _issue('long.example.org', ['long.example.org'], days=200)
    monkeypatch.setattr('routes.certs.CERT_THRESHOLDS', {k: str(v) for k, v in TH.items()})
    monkeypatch.setattr(openbao_certs, 'get_wildcard_file', lambda fmt: None)
    monkeypatch.setattr(openbao_certs, 'list_subdomain_fqdns', lambda: [])
    monkeypatch.setattr(openbao_pki, 'list_pki_certs', lambda: [
        {'certificate': long_.public_bytes(serialization.Encoding.PEM).decode(), 'revoked_at': '2026-11-02T12:21:01+00:00'}])
    item = flask_app.test_client().get('/api/certs/inventory', headers=ADMIN).get_json()['items'][0]
    # Échéance lointaine, mais révoqué : le statut le dit.
    assert item['status'] == 'revoked' and item['revoked_at'].startswith('2026-11-02')


def test_inventory_refuse_non_admin_et_sans_seuils(monkeypatch):
    c = flask_app.test_client()
    assert c.get('/api/certs/inventory', headers=USER).status_code == 403
    monkeypatch.setattr('routes.certs.CERT_THRESHOLDS', {'info_days': '', 'plan_days': '', 'critical_days': ''})
    assert c.get('/api/certs/inventory', headers=ADMIN).status_code == 503


class TestPkiRevoke:
    """auto_rebuild=true : OpenBao ne republie plus la CRL à la révocation, le portail
    la reconstruit aussitôt, et le dit s'il n'y parvient pas."""

    SERIAL = 'aa:bb:cc:dd:ee:ff:00:11'

    def test_revoke_then_rotates_crl(self, client):
        calls = []
        with patch.object(openbao_pki, '_request', lambda m, sub, payload=None: calls.append((m, sub)) or {}):
            r = client.post('/api/certs/pki/%s/revoke' % self.SERIAL, headers=ADMIN)
        assert r.status_code == 200
        assert calls == [('POST', 'pki/revoke'), ('GET', 'pki/crl/rotate')]

    def test_rotation_failure_is_reported(self, client):
        def fake(method, sub, payload=None):
            if sub == 'pki/crl/rotate':
                raise openbao_pki.OpenBaoError('GET pki/crl/rotate -> HTTP 403')
            return {}
        with patch.object(openbao_pki, '_request', fake):
            r = client.post('/api/certs/pki/%s/revoke' % self.SERIAL, headers=ADMIN)
        assert r.status_code == 502 and 'CRL non republiée' in r.get_json()['error']

    def test_list_shows_revocation_from_openbao(self):
        meta = {'common_name': 'app.example.test', 'serial_number': self.SERIAL, 'certificate': 'PEM'}

        def fake(method, sub, payload=None):
            if sub.startswith('secret/data/pki-meta/'):
                return {'data': {'data': dict(meta)}}
            if sub == 'pki/cert/' + self.SERIAL:
                return {'data': {'certificate': 'PEM', 'revocation_time': 1793622061}}
            return {}
        listing = json.dumps({'data': {'keys': [self.SERIAL]}}).encode()
        with patch.object(openbao_pki, '_request', fake), \
             patch.object(openbao_pki, '_login', return_value='t'), \
             patch.object(openbao_pki, 'OPENBAO_ADDR', 'https://openbao.test'), \
             patch.object(openbao_pki.urllib.request, 'urlopen', return_value=io.BytesIO(listing)):
            certs = openbao_pki.list_pki_certs()
        assert certs[0]['revoked_at'].startswith('2026-11-02T12:21:01')


class TestPkiIssue:
    """POST /api/certs/pki : noms alternatifs (CNAME), IP et rôle transmis à OpenBao."""

    @pytest.fixture
    def bao(self):
        calls = []

        def fake(method, sub, payload=None):
            calls.append((method, sub, payload))
            if sub.startswith('pki/issue/'):
                return {'data': {'serial_number': 'aa:bb:cc:dd', 'certificate': 'C', 'private_key': 'K',
                                 'ca_chain': ['CA'], 'expiration': 1900000000}}
            return {}
        with patch.object(openbao_pki, '_request', fake), \
             patch.object(cert_export, 'build_files', lambda m: {}):
            yield calls

    def _issue_call(self, calls):
        return next(c for c in calls if c[1].startswith('pki/issue/'))

    def test_sans_ips_and_infra_role(self, client, bao):
        r = client.post('/api/certs/pki', headers=ADMIN, json={
            'common_name': 'HV6-MGMT.example.lan', 'role': 'infra',
            'alt_names': ['hv6.example.lan', 'DB1.example.lan', 'hv6.example.lan', 'hv6-mgmt.example.lan'],
            'ip_sans': ['10.0.0.6']})
        assert r.status_code == 201
        _, sub, payload = self._issue_call(bao)
        assert sub == 'pki/issue/infra'
        assert payload['common_name'] == 'hv6-mgmt.example.lan'
        assert payload['alt_names'] == 'hv6.example.lan,db1.example.lan'  # doublons et CN retirés
        assert payload['ip_sans'] == '10.0.0.6'
        assert r.get_json()['role'] == 'infra'
        meta = next(c[2]['data'] for c in bao if 'pki-meta' in c[1])
        assert meta['alt_names'] == ['hv6.example.lan', 'db1.example.lan'] and meta['ip_sans'] == ['10.0.0.6']

    def test_default_role_without_sans(self, client, bao):
        r = client.post('/api/certs/pki', headers=ADMIN, json={'common_name': 'app.example.lan'})
        assert r.status_code == 201
        _, sub, payload = self._issue_call(bao)
        assert sub == 'pki/issue/%s' % openbao_pki.PKI_ROLE_NAME
        assert 'alt_names' not in payload and 'ip_sans' not in payload

    @pytest.mark.parametrize('body', [
        {'common_name': 'a.example.lan', 'role': 'root'},
        {'common_name': 'a.example.lan', 'ip_sans': ['10.0.0.300']},
        {'common_name': 'a.example.lan', 'alt_names': ['bad name.example.lan']},
        {'common_name': 'a.example.lan', 'alt_names': 'b.example.lan'},
    ])
    def test_invalid_input_refused_before_openbao(self, client, bao, body):
        assert client.post('/api/certs/pki', headers=ADMIN, json=body).status_code == 400
        assert not any(c[1].startswith('pki/issue/') for c in bao)

    def test_requires_admin(self, client, bao):
        assert client.post('/api/certs/pki', headers=USER, json={'common_name': 'a.example.lan'}).status_code == 403

    def test_status_lists_both_roles(self, client):
        def fake(method, sub, payload=None):
            if sub == 'pki/roles/infra':
                return None
            if sub.startswith('pki/roles/'):
                return {'data': {'allowed_domains': ['example.lan'], 'max_ttl': 7776000}}
            return {'data': {'certificate': 'CA'}}
        with patch.object(openbao_pki, '_request', fake):
            st = openbao_pki.pki_status()
        assert [(r['name'], r['present']) for r in st['roles']] == [(openbao_pki.PKI_ROLE_NAME, True), ('infra', False)]
