"""Fusion des constats de l'agent avec la Policy (GET /api/dns/check)."""
import os
from unittest.mock import patch

os.environ.setdefault('ENCRYPTION_KEY', 'unit-test-encryption-key-0123456789')
os.environ.setdefault('DB_PASS', 'unit-test')
os.environ.setdefault('GUACAMOLE_DB_PASSWORD', 'unit-test')
os.environ.setdefault('JSON_SECRET_KEY', '0123456789abcdef0123456789abcdef')
os.environ['CREDAPI_SKIP_BOOTSTRAP'] = '1'

import pytest  # noqa: E402

from app import app as flask_app  # noqa: E402
from routes import dns_check as route  # noqa: E402

ADMIN = {'X-Forwarded-User': 'admin.sys', 'X-Forwarded-Groups': 'example-admin-portail'}
USER = {'X-Forwarded-User': 'jean.dupont'}
MANIFEST = {'arch': {'services': [{'host': 'portail.example.org', 'dns': 'externe'},
                                  {'host': 'interne.example.org', 'dns': 'interne'},
                                  {'host': 'pi.example.org/chemin', 'dns': 'externe'}]}}


def agent(*names):
    return {'generated_at': 'x', 'sources': [],
            'items': [{'name': n, 'status': 'ok', 'findings': []} for n in names]}


def test_declared_hosts_ne_garde_que_l_externe_sans_chemin():
    assert route.declared_hosts(MANIFEST) == {'portail.example.org', 'pi.example.org'}


def test_merge_expose_et_declare_pas_de_constat():
    out = route.merge(agent('portail.example.org'), {'portail.example.org'})
    assert out['items'][0]['declared'] is True and out['items'][0]['findings'] == []


def test_merge_exposition_non_declaree():
    out = route.merge(agent('reliquat.example.org'), {'portail.example.org'})
    it = out['items'][0]
    assert it['declared'] is False and it['findings'] == ['undeclared_exposure'] and it['status'] == 'diverge'


def test_merge_declare_mais_absent_de_la_zone():
    out = route.merge(agent(), {'portail.example.org'})
    assert out['items'] == [{'name': 'portail.example.org', 'declared': True, 'status': 'missing',
                             'findings': ['declared_not_exposed']}]


def test_merge_un_joker_de_la_zone_couvre_un_nom_declare():
    out = route.merge(agent('*.example.org'), {'portail.example.org'})
    assert [i['name'] for i in out['items']] == ['*.example.org']  # pas de declared_not_exposed


@pytest.fixture
def client():
    flask_app.config['TESTING'] = True
    with flask_app.test_client() as c:
        yield c


def test_route_admin_requis(client):
    assert client.get('/api/dns/check', headers=USER).status_code == 403


def test_route_non_configuree_503(client):
    with patch.object(route, 'ACME_AGENT_URL', ''):
        assert client.get('/api/dns/check', headers=ADMIN).status_code == 503


def test_route_agent_sans_capability_503_sans_repli(client):
    with patch.object(route, 'ACME_AGENT_URL', 'http://agent'), \
         patch.object(route, '_load_manifest', lambda: (MANIFEST, None)), \
         patch.object(route, '_agent_dns_check', lambda: (503, {'error': 'capability dns indisponible'})):
        r = client.get('/api/dns/check', headers=ADMIN)
    assert r.status_code == 503 and 'dns' in r.get_json()['error']


def test_route_ok(client):
    with patch.object(route, 'ACME_AGENT_URL', 'http://agent'), \
         patch.object(route, '_load_manifest', lambda: (MANIFEST, None)), \
         patch.object(route, '_agent_dns_check', lambda: (200, agent('portail.example.org'))):
        r = client.get('/api/dns/check', headers=ADMIN)
    names = {i['name']: i for i in r.get_json()['items']}
    assert r.status_code == 200 and names['portail.example.org']['declared'] and \
        names['pi.example.org']['findings'] == ['declared_not_exposed']


class Rep:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def test_record_create_relaye_a_l_agent(client):
    with patch.object(route, 'ACME_AGENT_URL', 'http://agent'), \
            patch.object(route.http_requests, 'post', return_value=Rep(201, {'data': {'name': 'a.example.org', 'type': 'A', 'content': '1.2.3.4', 'ttl': 3600}})) as post:
        r = client.post('/api/dns/records', json={'fqdn': 'A.example.org'}, headers=ADMIN)
    assert r.status_code == 201 and r.get_json()['name'] == 'a.example.org'
    assert post.call_args.kwargs['json'] == {'fqdn': 'a.example.org'}


def test_record_create_propage_409_et_refuse_non_admin(client):
    with patch.object(route, 'ACME_AGENT_URL', 'http://agent'), \
            patch.object(route.http_requests, 'post', return_value=Rep(409, {'error': 'possède déjà un enregistrement'})):
        assert client.post('/api/dns/records', json={'fqdn': 'a.example.org'}, headers=ADMIN).status_code == 409
        assert client.post('/api/dns/records', json={'fqdn': 'a.example.org'}, headers=USER).status_code == 403


def test_record_create_sans_agent_503_sans_repli(client):
    with patch.object(route, 'ACME_AGENT_URL', ''):
        assert client.post('/api/dns/records', json={'fqdn': 'a.example.org'}, headers=ADMIN).status_code == 503
