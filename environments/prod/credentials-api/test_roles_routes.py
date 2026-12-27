"""Rôles à périmètre côté routes : capacités (étape 2) et périmètre (étape 3).

Rôles de test (conftest.py) : `correspondants` sans périmètre, toutes les
capacités ; `role-a` limité à example-pop-a et example-role-a, sans logs.read ni
fleet.view. Keycloak est simulé par roles.resolve_user, roles.group_member_logins
et roles.group_exists : aucun appel réseau.
"""

import json
from unittest.mock import patch, MagicMock

import pytest

from app import app as flask_app
import roles

ADMIN = {'X-Forwarded-User': 'admin.sys', 'X-Forwarded-Groups': 'example-admin-portail'}
CORR = {'X-Forwarded-User': 'marie.corr', 'X-Forwarded-Groups': 'example-correspondants-portail'}
ROLE_A = {'X-Forwarded-User': 'paul.rolea', 'X-Forwarded-Groups': 'example-role-a'}
USER = {'X-Forwarded-User': 'jean.dupont', 'X-Forwarded-Groups': 'example-user-portail'}
POP_A = {'X-Forwarded-User': 'lea.popa', 'X-Forwarded-Groups': 'example-pop-a,example-user-portail'}

# Annuaire simulé : login -> groupes Keycloak.
DIRECTORY = {
    'jean.dupont': {'example-user-portail'},
    'lea.popa': {'example-pop-a', 'example-user-portail'},
    'paul.rolea': {'example-role-a'},
    'marie.corr': {'example-correspondants-portail'},
    'admin.sys': {'example-admin-portail', 'example-user-portail'},
    'hors.portail': {'example-autre'},
}
MEMBERS = {}
for _login, _groups in DIRECTORY.items():
    for _g in _groups:
        MEMBERS.setdefault(_g, set()).add(_login)


def fake_resolve(login):
    if login not in DIRECTORY:
        return None
    return {'user': {'id': 'id-' + login, 'username': login, 'enabled': True},
            'realm': 'portal', 'groups': set(DIRECTORY[login])}


def fake_members(name):
    return set(MEMBERS.get(name, set()))


def fake_group_exists(name):
    return name in MEMBERS or name in ('example-vide',)


@pytest.fixture
def client():
    flask_app.config['TESTING'] = True
    with patch.object(roles, 'resolve_user', side_effect=fake_resolve), \
         patch.object(roles, 'group_member_logins', side_effect=fake_members), \
         patch.object(roles, 'group_exists', side_effect=fake_group_exists):
        with flask_app.test_client() as c:
            yield c


@pytest.fixture
def kc_down():
    """Keycloak indisponible : toute résolution lève."""
    with patch.object(roles, 'resolve_user', side_effect=roles.KeycloakUnavailable()), \
         patch.object(roles, 'group_member_logins', side_effect=roles.KeycloakUnavailable()), \
         patch.object(roles, 'group_exists', side_effect=roles.KeycloakUnavailable()):
        flask_app.config['TESTING'] = True
        with flask_app.test_client() as c:
            yield c


# ---------------------------------------------------------------------------
# Étape 2 : chaque endpoint teste une capacité, pas un nom de groupe
# ---------------------------------------------------------------------------

GATED = [
    ('get', '/api/users?q=jean', None, 'users.search'),
    ('get', '/api/groups/suggest?q=example', None, 'users.search'),
    ('get', '/api/keycloak/groups', None, 'users.search'),
    ('get', '/api/groups/example-user-portail/members', None, 'users.search'),
    ('get', '/api/users/jean.dupont/groups', None, 'users.search'),
    ('post', '/api/users/jean.dupont/sync-ldap', None, 'users.search'),
    ('post', '/api/users/jean.dupont/provision-drive', None, 'drive.provision'),
    ('get', '/api/sessions', None, 'sessions.view'),
    ('delete', '/api/users/marie.corr/sessions', None, 'sessions.terminate'),
    ('put', '/api/applications/portail/content/applications/presentation?group=example-user-portail',
     {'hidden': []}, 'presentation.write'),
    ('put', '/api/announcement', {'active': False}, 'announce.publish'),
    ('get', '/api/documents', None, 'documents.manage'),
    ('get', '/api/documents/1', None, 'documents.manage'),
    ('delete', '/api/documents/1', None, 'documents.manage'),
    ('post', '/api/documents', {'path': 'x.pdf'}, 'documents.manage'),
    ('get', '/api/anomalies', None, 'anomaly.declare'),
    ('post', '/api/anomalies', {'title': 't', 'description': 'd'}, 'anomaly.declare'),
    ('get', '/api/applications/bastion/self-sessions', None, 'bastion.manage'),
    ('delete', '/api/applications/bastion/sessions/bastion-eph-x', None, 'bastion.manage'),
    ('get', '/api/policy', None, 'policy.read'),
]


@pytest.mark.parametrize('method,url,body,cap', GATED)
def test_plain_user_lacks_capability(client, method, url, body, cap):
    r = getattr(client, method)(url, json=body, headers=USER)
    assert r.status_code == 403
    data = r.get_json()
    assert data['code'] == 'capability_required'
    assert data['capability'] == cap


def test_admin_cannot_declare_an_anomaly(client):
    """Déclarer reste réservé aux rôles : pas de passe-droit admin."""
    r = client.post('/api/anomalies', json={'title': 't', 'description': 'd'}, headers=ADMIN)
    assert r.status_code == 403
    assert r.get_json()['code'] == 'capability_required'


def test_self_service_bastion_domains_need_capability(client):
    with patch('routes.bastion.BASTION_SELFSERVICE_ENABLED', True), \
         patch('routes.bastion.JSON_SECRET_KEY', 'k'), \
         patch('routes.bastion.BASTION_GUAC_TOKEN_URL', 'http://g'), \
         patch('routes.bastion.BASTION_GUAC_PUBLIC_URL', 'http://g'), \
         patch('routes.bastion.BASTION_SELFSERVICE_URL', 'https://intra.example.com/'):
        r = client.post('/api/applications/bastion/self-launch',
                        json={'allowedDomains': ['example.com']}, headers=USER)
    assert r.status_code == 403
    assert r.get_json()['code'] == 'capability_required'


def test_self_logout_needs_no_capability(client):
    with patch('routes.session_lifecycle._svc_headers', return_value=None):
        r = client.delete('/api/users/me/sessions', headers=USER)
    # Passe le gate de capacité ; échoue ensuite, faute de Keycloak simulé ici.
    assert r.status_code == 503


# ---------------------------------------------------------------------------
# Non-régression des correspondants (rôle sans périmètre, toutes capacités)
# ---------------------------------------------------------------------------

class TestCorrespondantsUnchanged:
    def test_policy_readable(self, client, tmp_path):
        p = tmp_path / 'm.json'
        p.write_text(json.dumps({'accessMatrix': {'guacamole': {'user_groups': ['example-user-portail']}}}))
        with patch('routes.policy.POLICY_MANIFEST_PATH', str(p)):
            r = client.get('/api/policy', headers=CORR)
        assert r.status_code == 200
        assert r.get_json()['accessMatrix']['guacamole']['user_groups'] == ['example-user-portail']

    def test_can_declare_anomaly(self, client):
        with patch('routes.anomalies.get_db_connection') as gdb:
            cur = gdb.return_value.cursor.return_value
            import datetime
            now = datetime.datetime(2026, 11, 6, 10, 0)
            cur.fetchone.return_value = {
                'id': 1, 'title': 't', 'description': 'd', 'reported_by': 'marie.corr',
                'window_from': now, 'window_to': now, 'status': 'open', 'created_at': now,
                'resolved_at': None, 'resolved_by': None}
            r = client.post('/api/anomalies', json={'title': 't', 'description': 'd'}, headers=CORR)
        assert r.status_code == 201

    def test_disconnect_ordinary_user(self, client):
        with patch('routes.session_lifecycle._svc_headers', return_value={'Authorization': 'x'}), \
             patch('routes.session_lifecycle._do_force_logout', return_value=([], [], None, None)), \
             patch('guacamole.close_user_tunnels', return_value=(0, [])), \
             patch('routes.session_lifecycle.revoke_filestash', return_value=None):
            r = client.delete('/api/users/jean.dupont/sessions', headers=CORR)
        assert r.status_code == 200

    def test_never_disconnects_an_admin(self, client):
        with patch('routes.session_lifecycle._svc_headers', return_value={'Authorization': 'x'}), \
             patch('routes.session_lifecycle._do_force_logout') as kill:
            r = client.delete('/api/users/admin.sys/sessions', headers=CORR)
        assert r.status_code == 403
        assert r.get_json()['code'] == 'forbidden'
        kill.assert_not_called()

    def test_provision_drive_portal_user(self, client):
        with patch('routes.correspondants.provision_drive', return_value=(True, 'cree')):
            r = client.post('/api/users/jean.dupont/provision-drive', headers=CORR)
        assert r.status_code == 200
        assert r.get_json()['provisioned'] is True

    def test_provision_drive_refuses_outside_portal_groups(self, client):
        with patch('routes.correspondants.provision_drive') as prov:
            r = client.post('/api/users/hors.portail/provision-drive', headers=CORR)
        assert r.status_code == 403
        assert r.get_json()['code'] == 'group_required'
        prov.assert_not_called()

    def test_user_groups_of_ordinary_user(self, client):
        with patch('routes.keycloak._guacamole_status', return_value={'status': 'ok'}), \
             patch('routes.keycloak._load_manifest', return_value=({'accessMatrix': {}}, None)):
            r = client.get('/api/users/jean.dupont/groups', headers=CORR)
        assert r.status_code == 200
        d = r.get_json()
        assert d['exists'] is True and d['groups'] == ['example-user-portail']



# ---------------------------------------------------------------------------
# Étape 3 : périmètre. Outils communs
# ---------------------------------------------------------------------------

BOTH = {'X-Forwarded-User': 'zoe.double',
        'X-Forwarded-Groups': 'example-correspondants-portail,example-role-a'}


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status
        self.ok = status < 400

    def json(self):
        return self._payload


def kc_http(url, params=None, headers=None, timeout=None, **_):
    """API admin Keycloak simulée pour les routes qui l'appellent directement."""
    params = params or {}
    if url.endswith('/users') and 'search' in params:
        return FakeResponse([{'username': u, 'firstName': u, 'lastName': '', 'email': ''}
                             for u in sorted(DIRECTORY)])
    if url.endswith('/groups') and 'search' in params:
        if params.get('exact') == 'true':
            name = params['search']
            return FakeResponse([{'id': 'g-' + name, 'name': name}] if name in MEMBERS else [])
        return FakeResponse([{'name': g} for g in sorted(MEMBERS)])
    if '/groups/g-' in url and url.endswith('/members'):
        name = url.split('/groups/g-')[1].rsplit('/members', 1)[0]
        return FakeResponse([{'username': u, 'enabled': True} for u in sorted(MEMBERS.get(name, ()))])
    raise AssertionError('appel Keycloak inattendu : %s %s' % (url, params))


@pytest.fixture
def kc(client):
    with patch('routes.keycloak.get_keycloak_service_token', return_value='tok'), \
         patch('routes.keycloak.http_requests.get', side_effect=kc_http):
        yield client


# ---------------------------------------------------------------------------
# Recherche d'utilisateurs, groupes, membres
# ---------------------------------------------------------------------------

class TestUserSearch:
    def _logins(self, kc, headers):
        r = kc.get('/api/users?q=ab', headers=headers)
        assert r.status_code == 200
        return {u['username'] for u in r.get_json()['users']}

    def test_admin_sees_everyone(self, kc):
        assert self._logins(kc, ADMIN) == set(DIRECTORY)

    def test_correspondant_never_sees_reserved_population(self, kc):
        assert self._logins(kc, CORR) == set(DIRECTORY) - {'lea.popa', 'paul.rolea'}

    def test_scoped_role_sees_only_its_population(self, kc):
        assert self._logins(kc, ROLE_A) == {'lea.popa', 'paul.rolea'}

    def test_plain_user_refused(self, kc):
        assert kc.get('/api/users?q=ab', headers=USER).status_code == 403

    def test_keycloak_down_is_503_not_unfiltered(self, kc_down):
        r = kc_down.get('/api/users?q=ab', headers=CORR)
        assert r.status_code == 503 and r.get_json()['code'] == 'kc_service_unavailable'


class TestGroupSuggest:
    def _groups(self, kc, headers):
        r = kc.get('/api/groups/suggest?q=example', headers=headers)
        assert r.status_code == 200
        return set(r.get_json()['groups'])

    def test_admin(self, kc):
        assert {'example-pop-a', 'example-role-a', 'example-user-portail'} <= self._groups(kc, ADMIN)

    def test_correspondant(self, kc):
        g = self._groups(kc, CORR)
        assert 'example-user-portail' in g and not g & {'example-pop-a', 'example-role-a'}

    def test_scoped_role(self, kc):
        assert self._groups(kc, ROLE_A) == {'example-pop-a', 'example-role-a'}


class TestGroupMembers:
    def test_correspondant_refused_on_reserved_group(self, kc):
        r = kc.get('/api/groups/example-pop-a/members', headers=CORR)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'

    def test_correspondant_does_not_see_reserved_members(self, kc):
        r = kc.get('/api/groups/example-user-portail/members', headers=CORR)
        assert r.status_code == 200
        assert {m['username'] for m in r.get_json()['members']} == {'jean.dupont', 'admin.sys'}

    def test_scoped_role_on_own_group(self, kc):
        r = kc.get('/api/groups/example-pop-a/members', headers=ROLE_A)
        assert {m['username'] for m in r.get_json()['members']} == {'lea.popa'}

    def test_scoped_role_refused_on_ordinary_group(self, kc):
        r = kc.get('/api/groups/example-user-portail/members', headers=ROLE_A)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'

    def test_admin_sees_all_members(self, kc):
        r = kc.get('/api/groups/example-user-portail/members', headers=ADMIN)
        assert {m['username'] for m in r.get_json()['members']} == {'jean.dupont', 'admin.sys', 'lea.popa'}

    def test_unknown_group(self, kc):
        r = kc.get('/api/groups/example-absent/members', headers=ADMIN)
        assert r.status_code == 404 and r.get_json()['code'] == 'target_not_found'


MANIFEST = {
    'accessMatrix': {
        'commune': {'enforced': True, 'user_groups': ['example-user-portail'], 'admin_groups': ['example-admin-portail']},
        'popapp': {'enforced': True, 'user_groups': ['example-pop-a'], 'admin_groups': ['example-role-a']},
        'portal': {'enforced': True, 'user_groups': ['example-user-portail', 'example-pop-a', 'example-role-a'],
                   'admin_groups': ['example-admin-portail']},
    },
    'arch': {
        'catalogue': [
            {'id': 'commune', 'name': 'Commune', 'url': 'https://c', 'userGroups': ['example-user-portail'],
             'adminGroups': []},
            {'id': 'popapp', 'name': 'Pop', 'url': 'https://p', 'userGroups': ['example-pop-a'],
             'adminGroups': ['example-role-a']},
        ],
        'services': [
            {'id': 'popapp', 'backend': 'bk_popapp', 'authz': 'example-pop-a / example-role-a',
             'authzGroups': ['example-pop-a', 'example-role-a']},
            {'id': 'portal', 'backend': 'bk_portal_web', 'authz': 'example-user-portail / example-pop-a / example-role-a'},
        ],
        'nodes': [{'id': 'bk_popapp'}, {'id': 'bk_portal_web'}],
        'edges': [{'from': 'haproxy', 'to': 'bk_popapp'}, {'from': 'haproxy', 'to': 'bk_portal_web'}],
    },
    'objects': [{'id': 'host_popapp'}, {'id': 'host_portal'}],
    'policies': [{'type': 'deny', 'cond': 'host_popapp !popapp_authorized', 'groups': ['example-pop-a']},
                 {'type': 'deny', 'cond': 'host_portal !portal_authorized',
                  'groups': ['example-user-portail', 'example-pop-a']}],
    'simUsers': [{'id': 'example-pop-a', 'groups': ['example-pop-a']}, {'id': 'u', 'groups': ['example-user-portail']}],
}


@pytest.fixture
def manifest(tmp_path):
    p = tmp_path / 'policy-manifest.json'
    p.write_text(json.dumps(MANIFEST), encoding='utf-8')
    with patch('routes.policy.POLICY_MANIFEST_PATH', str(p)), \
         patch('config.POLICY_MANIFEST_PATH', str(p)):
        yield p


class TestUserGroups:
    def _get(self, client, login, headers):
        with patch('routes.keycloak._guacamole_status', return_value={'status': 'ok'}):
            return client.get('/api/users/%s/groups' % login, headers=headers)

    def test_unknown_user_is_exists_false_for_every_holder(self, client, manifest):
        for h in (ADMIN, CORR, ROLE_A):
            r = self._get(client, 'inconnu', h)
            assert r.status_code == 200 and r.get_json()['exists'] is False

    def test_correspondant_refused_on_reserved_user(self, client, manifest):
        r = self._get(client, 'lea.popa', CORR)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'

    def test_scoped_role_refused_on_ordinary_user(self, client, manifest):
        r = self._get(client, 'jean.dupont', ROLE_A)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'

    def test_scoped_role_reads_its_population(self, client, manifest):
        d = self._get(client, 'lea.popa', ROLE_A).get_json()
        assert d['groups'] == ['example-pop-a', 'example-user-portail']
        assert {a['app'] for a in d['access']} == {'commune', 'popapp', 'portal'}

    def test_correspondant_access_omits_population_apps(self, client, manifest):
        d = self._get(client, 'jean.dupont', CORR).get_json()
        assert {a['app'] for a in d['access']} == {'commune', 'portal'}

    def test_admin_sees_reserved_user(self, client, manifest):
        assert self._get(client, 'lea.popa', ADMIN).get_json()['groups'] == ['example-pop-a', 'example-user-portail']

    def test_keycloak_down(self, kc_down):
        r = kc_down.get('/api/users/jean.dupont/groups', headers=ADMIN)
        assert r.status_code == 503


class TestSyncLdap:
    def test_out_of_scope_user_is_not_synchronised(self, client):
        with patch('routes.keycloak._keycloak_ldap_sync') as sync:
            r = client.post('/api/users/lea.popa/sync-ldap', headers=CORR)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'
        sync.assert_not_called()

    def test_absent_user_is_synchronised(self, client, manifest):
        with patch('routes.keycloak._keycloak_ldap_sync', return_value=(True, [])) as sync, \
             patch('routes.keycloak._guacamole_status', return_value={'status': 'absent'}):
            r = client.post('/api/users/nouveau.venu/sync-ldap', headers=ROLE_A)
        sync.assert_called_once()
        assert r.status_code == 200 and r.get_json()['exists'] is False


# ---------------------------------------------------------------------------
# Provisionnement d'un partage
# ---------------------------------------------------------------------------

class TestProvisionDrive:
    def _post(self, client, login, headers):
        with patch('routes.correspondants.provision_drive', return_value=(True, 'ok')) as prov:
            r = client.post('/api/users/%s/provision-drive' % login, headers=headers)
        return r, prov

    def test_scoped_role_provisions_its_population(self, client):
        r, prov = self._post(client, 'lea.popa', ROLE_A)
        assert r.status_code == 200
        prov.assert_called_once_with('lea.popa')

    def test_scoped_role_refused_outside(self, client):
        r, prov = self._post(client, 'jean.dupont', ROLE_A)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'
        prov.assert_not_called()

    def test_correspondant_refused_on_reserved_user(self, client):
        r, prov = self._post(client, 'lea.popa', CORR)
        assert r.get_json()['code'] == 'out_of_scope'
        prov.assert_not_called()

    def test_unknown_user(self, client):
        r, _ = self._post(client, 'inconnu', CORR)
        assert r.status_code == 404 and r.get_json()['code'] == 'target_not_found'

    def test_admin_still_needs_portal_group(self, client):
        r, prov = self._post(client, 'hors.portail', ADMIN)
        assert r.status_code == 403 and r.get_json()['code'] == 'group_required'
        prov.assert_not_called()

    def test_portal_access_groups_follow_inventory_derivation(self):
        assert roles.portal_access_groups() == {
            'example-user-portail', 'example-correspondants-portail', 'example-role-a', 'example-pop-a'}


# ---------------------------------------------------------------------------
# Sessions : liste et déconnexion
# ---------------------------------------------------------------------------

TUNNELS = {'activeSessions': [{'username': u, 'connection': 'c', 'protocol': 'rdp'}
                              for u in ('jean.dupont', 'lea.popa', 'paul.rolea', 'admin.sys')]}


class TestSessionsList:
    def _tunnels(self, client, headers):
        with patch('routes.keycloak.get_keycloak_service_token', return_value=None), \
             patch('routes.admin.guac_sessions_detail', return_value=TUNNELS):
            r = client.get('/api/sessions', headers=headers)
        assert r.status_code == 200
        return {t['username'] for t in r.get_json()['data']['tunnels']}

    def test_admin(self, client):
        assert self._tunnels(client, ADMIN) == {'jean.dupont', 'lea.popa', 'paul.rolea', 'admin.sys'}

    def test_correspondant(self, client):
        assert self._tunnels(client, CORR) == {'jean.dupont', 'admin.sys'}

    def test_scoped_role(self, client):
        assert self._tunnels(client, ROLE_A) == {'lea.popa', 'paul.rolea'}

    def test_keycloak_down(self, kc_down):
        r = kc_down.get('/api/sessions', headers=ROLE_A)
        assert r.status_code == 503


class TestDisconnect:
    def _delete(self, client, login, headers):
        with patch('routes.session_lifecycle._svc_headers', return_value={'Authorization': 'x'}), \
             patch('routes.session_lifecycle._do_force_logout', return_value=([], [], None, None)) as kill, \
             patch('guacamole.close_user_tunnels', return_value=(0, [])), \
             patch('routes.session_lifecycle.revoke_filestash', return_value=None):
            r = client.delete('/api/users/%s/sessions' % login, headers=headers)
        return r, kill

    def test_scoped_role_disconnects_its_population(self, client):
        r, kill = self._delete(client, 'lea.popa', ROLE_A)
        assert r.status_code == 200
        kill.assert_called_once()

    def test_scoped_role_refused_outside(self, client):
        r, kill = self._delete(client, 'jean.dupont', ROLE_A)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'
        kill.assert_not_called()

    def test_correspondant_refused_on_reserved_user(self, client):
        r, kill = self._delete(client, 'lea.popa', CORR)
        assert r.get_json()['code'] == 'out_of_scope'
        kill.assert_not_called()

    def test_unknown_target(self, client):
        r, kill = self._delete(client, 'inconnu', CORR)
        assert r.status_code == 404 and r.get_json()['code'] == 'target_not_found'
        kill.assert_not_called()

    def test_admin_disconnects_reserved_user(self, client):
        r, _ = self._delete(client, 'lea.popa', ADMIN)
        assert r.status_code == 200

    def test_plain_user_disconnects_self(self, client):
        r, kill = self._delete(client, 'me', USER)
        assert r.status_code == 200
        kill.assert_called_once()


# ---------------------------------------------------------------------------
# Navigateurs confinés
# ---------------------------------------------------------------------------

BOOK = [{'cname': 'c-jean', 'username': 'jean.dupont', 'mode': 'self'},
        {'cname': 'c-lea', 'username': 'lea.popa', 'mode': 'self'},
        {'cname': 'c-adm', 'username': 'jean.dupont', 'mode': 'admin'}]


class TestBastion:
    def _list(self, client, headers):
        with patch('routes.bastion._broker',
                   return_value=(200, {'sessions': [{'cname': r['cname']} for r in BOOK]})), \
             patch('routes.bastion.db.bastion_assignments_all', return_value=BOOK), \
             patch('routes.bastion.BASTION_BROKER_URL', 'http://broker'):
            r = client.get('/api/applications/bastion/self-sessions', headers=headers)
        assert r.status_code == 200
        return {s['cname'] for s in r.get_json()}

    def test_lists(self, client):
        assert self._list(client, ADMIN) == {'c-jean', 'c-lea'}
        assert self._list(client, CORR) == {'c-jean'}
        assert self._list(client, ROLE_A) == {'c-lea'}

    def _kill(self, client, cname, headers):
        rec = next((r for r in BOOK if r['cname'] == cname), None)
        with patch('routes.bastion.db.bastion_assignment_get', return_value=rec), \
             patch('routes.bastion.db.bastion_assignment_delete'), \
             patch('routes.bastion._broker', return_value=(200, {'ok': True})) as broker:
            r = client.delete('/api/applications/bastion/sessions/%s' % cname, headers=headers)
        return r, broker

    def test_kill_in_scope(self, client):
        r, broker = self._kill(client, 'c-lea', ROLE_A)
        assert r.status_code == 200
        broker.assert_called_once()

    def test_kill_out_of_scope(self, client):
        r, broker = self._kill(client, 'c-lea', CORR)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'
        broker.assert_not_called()

    def test_kill_admin_assignment_refused(self, client):
        r, broker = self._kill(client, 'c-adm', CORR)
        assert r.get_json()['code'] == 'forbidden'
        broker.assert_not_called()

    def test_kill_unknown_session(self, client):
        r, broker = self._kill(client, 'c-absent', CORR)
        assert r.status_code == 404 and r.get_json()['code'] == 'target_not_found'
        broker.assert_not_called()

    def test_admin_kills_anything(self, client):
        r, _ = self._kill(client, 'c-adm', ADMIN)
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# Publication d'une connexion
# ---------------------------------------------------------------------------

class FakeGuacDB:
    """guacamole_connection (id 1, 'RDS') et ses attributs."""
    def __init__(self, attrs=None):
        self.attrs = dict(attrs or {})
        self.read_groups = set()   # groupes portant READ sur la connexion
        self.committed = False
        self.last = []

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        sql = ' '.join(sql.split())
        if 'guacamole_connection_permission' in sql:
            if sql.startswith('INSERT'):
                self.read_groups.add(params[1])
            else:
                self.read_groups -= set(params[1])
            return
        if 'guacamole_entity' in sql or 'guacamole_user_group' in sql:
            return
        if 'guacamole_connection_parameter' in sql:
            self.cleared = True
            return
        if sql.startswith('SELECT connection_name'):
            self.last = [{'connection_name': 'RDS'}] if params[0] == 1 else []
        elif sql.startswith('SELECT attribute_name'):
            self.last = [{'attribute_name': k, 'attribute_value': v} for k, v in self.attrs.items()]
        elif sql.startswith('INSERT'):
            self.attrs[params[1]] = params[2]
        elif sql.startswith('DELETE') and 'IN' in sql:
            for k in params[1:]:
                self.attrs.pop(k, None)
        elif sql.startswith('DELETE'):
            self.attrs.pop(params[1], None)

    def fetchone(self):
        return self.last[0] if self.last else None

    def fetchall(self):
        return self.last

    def commit(self):
        self.committed = True

    def close(self):
        pass


URL_APP = '/api/connections/guacamole/1/application'


@pytest.fixture
def guac():
    holder = {'db': FakeGuacDB()}
    with patch('routes.publications.db.get_guacamole_connection', side_effect=lambda s: holder['db']), \
         patch('routes.publications.session_trace.record'):
        yield holder


class TestPublication:
    def test_groups_required_even_for_admin(self, client, guac):
        for body in ({}, {'groups': []}):
            r = client.put(URL_APP, json=body, headers=ADMIN)
            assert r.status_code == 400 and r.get_json()['code'] == 'groups_required'
        assert not guac['db'].attrs

    @pytest.mark.parametrize('method,body', [
        ('get', None), ('put', {'groups': ['example-user-portail']}), ('delete', None)])
    @pytest.mark.parametrize('who', ['USER', 'CORR', 'ROLE_A'])
    def test_reserved_to_admins(self, client, guac, method, body, who):
        headers = {'USER': USER, 'CORR': CORR, 'ROLE_A': ROLE_A}[who]
        guac['db'] = FakeGuacDB({'portail-label': 'RDS', 'portail-groups': '["example-pop-a"]'})
        r = getattr(client, method)(URL_APP, json=body, headers=headers)
        assert r.status_code == 403 and r.get_json()['code'] == 'admin_required'
        assert guac['db'].attrs['portail-groups'] == '["example-pop-a"]'

    def test_unknown_group(self, client, guac):
        r = client.put(URL_APP, json={'groups': ['example-inexistant']}, headers=ADMIN)
        assert r.status_code == 404 and r.get_json()['code'] == 'target_not_found'
        assert not guac['db'].attrs

    def test_get_returns_groups(self, client, guac):
        guac['db'] = FakeGuacDB({'portail-label': 'RDS', 'portail-groups': '["example-pop-a"]'})
        r = client.get(URL_APP, headers=ADMIN)
        assert r.get_json()['groups'] == ['example-pop-a']

    def test_unpublish(self, client, guac):
        guac['db'] = FakeGuacDB({'portail-label': 'RDS', 'portail-groups': '["example-pop-a"]'})
        r = client.delete(URL_APP, headers=ADMIN)
        assert r.status_code == 200 and r.get_json() == {'unpublished': True}
        assert guac['db'].attrs == {}
        assert client.delete(URL_APP, headers=ADMIN).get_json() == {'unpublished': False}

    def test_publication_grants_read_to_target_groups_only(self, client, guac):
        guac['db'] = FakeGuacDB({'portail-label': 'RDS', 'portail-groups': '["example-pop-a", "example-old"]'})
        guac['db'].read_groups = {'example-pop-a', 'example-old'}
        r = client.put(URL_APP, json={'groups': ['example-pop-a', 'example-user-portail']}, headers=ADMIN)
        assert r.status_code == 200
        assert guac['db'].read_groups == {'example-pop-a', 'example-user-portail'}
        assert getattr(guac['db'], 'cleared', False)  # login/mot de passe retires

    def test_unpublish_revokes_read(self, client, guac):
        guac['db'] = FakeGuacDB({'portail-label': 'RDS', 'portail-groups': '["example-pop-a"]'})
        guac['db'].read_groups = {'example-pop-a'}
        assert client.delete(URL_APP, headers=ADMIN).status_code == 200
        assert guac['db'].read_groups == set()

    def test_refused_publication_grants_nothing(self, client, guac):
        r = client.put(URL_APP, json={'groups': ['example-inexistant']}, headers=ADMIN)
        assert r.status_code == 404
        assert guac['db'].read_groups == set()

    def test_unknown_connection(self, client, guac):
        r = client.delete('/api/connections/guacamole/2/application', headers=ADMIN)
        assert r.status_code == 404

    def test_keycloak_down_writes_nothing(self, kc_down, guac):
        r = kc_down.put(URL_APP, json={'groups': ['example-user-portail']}, headers=ADMIN)
        assert r.status_code == 503
        assert not guac['db'].attrs


class TestPublicationList:
    URL = '/api/links/connections'

    def _get(self, client, headers, rows):
        cur = MagicMock()
        cur.fetchall.return_value = rows
        conn = MagicMock()
        conn.cursor.return_value = cur
        with patch('routes.publications.db.get_guacamole_connection', return_value=conn):
            return client.get(self.URL, headers=headers)

    def test_admin_lists_publications(self, client):
        rows = [{'connection_id': 7, 'connection_name': 'zeta', 'label': None, 'icon': None,
                 'category': None, 'groups': '["example-pop-a"]'},
                {'connection_id': 3, 'connection_name': 'RDS', 'label': 'Alpha', 'icon': 'monitor',
                 'category': 'Bureau', 'groups': '["example-user-portail"]'}]
        r = self._get(client, ADMIN, rows)
        assert r.status_code == 200
        out = r.get_json()['connections']
        assert [c['connection_id'] for c in out] == [3, 7]
        assert out[0] == {'source': 'local', 'connection_id': 3, 'connection_name': 'RDS',
                          'label': 'Alpha', 'icon': 'monitor', 'category': 'Bureau',
                          'groups': ['example-user-portail']}

    @pytest.mark.parametrize('who', ['USER', 'CORR'])
    def test_reserved_to_admins(self, client, who):
        r = self._get(client, {'USER': USER, 'CORR': CORR}[who], [])
        assert r.status_code == 403 and r.get_json()['code'] == 'admin_required'

    def test_database_down_is_502(self, client):
        with patch('routes.publications.db.get_guacamole_connection', side_effect=Exception('down')):
            r = client.get(self.URL, headers=ADMIN)
        assert r.status_code == 502


class TestCatalogueOfPublications:
    def _catalogue(self, client, headers, rows, manifest):
        cur = MagicMock()
        cur.fetchall.return_value = rows
        conn = MagicMock()
        conn.cursor.return_value = cur
        with patch('db.get_guacamole_connection', return_value=conn), \
             patch('routes.links.load_free_links', return_value=[]):
            r = client.get('/api/catalogue', headers=headers)
        assert r.status_code == 200
        return {l['id'] for l in r.get_json()['links']}

    def test_publication_served_to_its_groups_only(self, client, manifest):
        rows = [{'connection_id': 1, 'connection_name': 'RDS', 'label': None, 'icon': None,
                 'groups': '["example-pop-a"]'},
                {'connection_id': 2, 'connection_name': 'Vieille', 'label': 'V', 'icon': None,
                 'groups': 'illisible'}]
        assert 'conn-1' in self._catalogue(client, POP_A, rows, manifest)
        assert 'conn-1' not in self._catalogue(client, USER, rows, manifest)
        # Sans groupe lisible : servie à personne.
        assert 'conn-2' not in self._catalogue(client, ADMIN, rows, manifest)


# ---------------------------------------------------------------------------
# Présentation d'une vue
# ---------------------------------------------------------------------------

URL_PRES = '/api/applications/portail/content/applications/presentation'


@pytest.fixture
def store():
    data = {}
    from routes import content
    with patch.object(content, '_load', lambda k, d: data.get(k, d)), \
         patch.object(content, '_save', lambda k, v, by: data.__setitem__(k, v)), \
         patch.object(content.session_trace, 'record'):
        yield data


class TestPresentation:
    @pytest.mark.parametrize('headers,group,status', [
        (CORR, 'example-pop-a', 403),
        (CORR, 'example-user-portail', 200),
        (ROLE_A, 'example-pop-a', 200),
        (ROLE_A, 'example-user-portail', 403),
        (POP_A, 'example-pop-a', 200),           # son propre groupe
        (USER, 'example-admin-portail', 403),
        (ADMIN, 'example-pop-a', 200),
    ])
    def test_read_by_group(self, client, store, headers, group, status):
        r = client.get(URL_PRES + '?group=' + group, headers=headers)
        assert r.status_code == status
        if status == 403:
            assert r.get_json()['code'] == 'out_of_scope'

    def test_write_in_scope(self, client, store):
        r = client.put(URL_PRES + '?group=example-pop-a', json={'hidden': ['x']}, headers=ROLE_A)
        assert r.status_code == 200
        assert store['content:applications:presentation:example-pop-a']['hidden'] == ['x']

    def test_write_out_of_scope(self, client, store):
        r = client.put(URL_PRES + '?group=example-pop-a', json={'hidden': ['x']}, headers=CORR)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'
        assert not store

    def test_write_unknown_group(self, client, store):
        r = client.put(URL_PRES + '?group=example-inexistant', json={'hidden': ['x']}, headers=ADMIN)
        assert r.status_code == 404 and r.get_json()['code'] == 'target_not_found'
        assert not store

    def test_write_keycloak_down(self, kc_down, store):
        r = kc_down.put(URL_PRES + '?group=example-user-portail', json={'hidden': ['x']}, headers=CORR)
        assert r.status_code == 503
        assert not store


# ---------------------------------------------------------------------------
# Applications, configuration du portail, politique
# ---------------------------------------------------------------------------

class TestApplications:
    @pytest.mark.parametrize('headers,expected', [
        (ADMIN, {'commune', 'popapp'}),
        (CORR, {'commune'}),
        (ROLE_A, {'commune', 'popapp'}),
        (USER, {'commune'}),
        (POP_A, {'commune', 'popapp'}),
    ])
    def test_population_apps(self, client, manifest, headers, expected):
        r = client.get('/api/applications', headers=headers)
        assert {a['id'] for a in r.get_json()} == expected


AUDIENCES = ['example-admin-portail', 'example-correspondants-portail', 'example-role-a', 'example-pop-a', 'example-user-portail']


class TestPortalConfig:
    def _conf(self, client, headers):
        with patch('routes.portal_apps.VIEW_AUDIENCES', AUDIENCES):
            r = client.get('/api/applications/portail-ui/config', headers=headers)
        assert r.status_code == 200
        return r.get_json()

    def test_admin(self, client, manifest):
        d = self._conf(client, ADMIN)
        assert d['viewAudiences'] == AUDIENCES
        assert set(d['capabilities']) == set(roles.CAPABILITIES)
        assert d['roles'] == []
        assert [r['id'] for r in d['roleCatalogue']] == ['correspondants', 'role-a']

    def test_role_catalogue_admin_only(self, client, manifest):
        for h in (CORR, ROLE_A, USER):
            assert 'roleCatalogue' not in self._conf(client, h)

    def test_correspondant(self, client, manifest):
        d = self._conf(client, CORR)
        assert d['viewAudiences'] == ['example-admin-portail', 'example-correspondants-portail', 'example-user-portail']
        assert [r['id'] for r in d['roles']] == ['correspondants']
        assert d['roles'][0]['onlyGroups'] is None
        assert 'logs.read' in d['capabilities']
        assert set(d['applications']) == {'commune'}

    def test_scoped_role(self, client, manifest):
        d = self._conf(client, ROLE_A)
        assert d['viewAudiences'] == ['example-role-a', 'example-pop-a']
        assert d['roles'][0]['onlyGroups'] == ['example-pop-a', 'example-role-a']
        assert 'logs.read' not in d['capabilities'] and 'users.search' in d['capabilities']
        assert set(d['applications']) == {'commune', 'popapp'}

    def test_plain_user(self, client, manifest):
        d = self._conf(client, USER)
        assert d['viewAudiences'] == ['example-user-portail']
        assert d['roles'] == [] and d['capabilities'] == []


class TestPolicyFiltering:
    def _policy(self, client, headers):
        r = client.get('/api/policy', headers=headers)
        assert r.status_code == 200
        return r.get_json()

    def test_admin_full(self, client, manifest):
        assert self._policy(client, ADMIN) == MANIFEST

    def test_correspondant(self, client, manifest):
        d = self._policy(client, CORR)
        text = json.dumps(d)
        assert 'example-pop-a' not in text and 'example-role-a' not in text and 'popapp' not in text
        assert set(d['accessMatrix']) == {'commune', 'portal'}
        assert d['accessMatrix']['portal']['user_groups'] == ['example-user-portail']
        assert [s['authz'] for s in d['arch']['services']] == ['example-user-portail']
        assert [n['id'] for n in d['arch']['nodes']] == ['bk_portal_web']
        assert [o['id'] for o in d['objects']] == ['host_portal']
        assert len(d['policies']) == 1 and d['policies'][0]['groups'] == ['example-user-portail']
        assert [u['id'] for u in d['simUsers']] == ['u']

    def test_scoped_role_sees_its_population(self, client, manifest):
        d = self._policy(client, ROLE_A)
        assert set(d['accessMatrix']) == {'commune', 'popapp', 'portal'}
        assert d['accessMatrix']['popapp']['user_groups'] == ['example-pop-a']


# ---------------------------------------------------------------------------
# Annonces et documents : rôle émetteur
# ---------------------------------------------------------------------------

class TestAnnouncements:
    def _list(self, client, headers):
        return [(a['role'], a['message'])
                for a in client.get('/api/announcement', headers=headers).get_json()['announcements']]

    def test_population_of_each_role(self, client, store):
        assert client.put('/api/announcement', json={'active': True, 'message': 'corr'},
                          headers=CORR).status_code == 200
        assert client.put('/api/announcement', json={'active': True, 'message': 'pop'},
                          headers=ROLE_A).status_code == 200
        assert self._list(client, USER) == [('correspondants', 'corr')]
        assert self._list(client, POP_A) == [('role-a', 'pop')]
        assert self._list(client, CORR) == [('correspondants', 'corr')]
        assert self._list(client, ADMIN) == [('correspondants', 'corr'), ('role-a', 'pop')]

    def test_two_issuing_roles_must_choose(self, client, store):
        r = client.put('/api/announcement', json={'active': True, 'message': 'x'}, headers=BOTH)
        assert r.status_code == 400 and r.get_json()['code'] == 'role_required'
        r = client.put('/api/announcement', json={'active': True, 'message': 'x', 'role': 'role-a'},
                       headers=BOTH)
        assert r.status_code == 200 and r.get_json()['role'] == 'role-a'

    def test_role_not_held(self, client, store):
        r = client.put('/api/announcement', json={'active': True, 'message': 'x', 'role': 'role-a'},
                       headers=CORR)
        assert r.status_code == 403 and r.get_json()['code'] == 'role_not_held'
        r = client.get('/api/announcement?role=role-a', headers=CORR)
        assert r.status_code == 403 and r.get_json()['code'] == 'role_not_held'

    def test_unknown_role(self, client, store):
        r = client.put('/api/announcement', json={'active': True, 'message': 'x', 'role': 'nope'},
                       headers=ADMIN)
        assert r.status_code == 404 and r.get_json()['code'] == 'unknown_role'

    def test_read_own_role_even_when_retired(self, client, store):
        client.put('/api/announcement', json={'active': False, 'message': 'brouillon'}, headers=ROLE_A)
        d = client.get('/api/announcement?role=role-a', headers=ROLE_A).get_json()
        assert d['announcements'] == [{'role': 'role-a', 'active': False, 'message': 'brouillon',
                                       'updated_at': d['announcements'][0]['updated_at']}]
        assert self._list(client, POP_A) == []


class TestDocumentsByRole:
    @pytest.fixture
    def docs(self, client):
        from test_documents import FakeDB, FakeResp
        from routes import documents
        db = FakeDB()
        with patch.object(documents, 'get_db_connection', lambda: db), \
             patch.object(documents, 'GUAC_AGENT_URL', 'http://agent'), \
             patch.object(documents, 'GUAC_AGENT_TOKEN', 't'), \
             patch.object(documents.http_requests, 'get', lambda *a, **k: FakeResp(b'%PDF')):
            yield client, db

    def _add(self, client, headers, **body):
        body.setdefault('path', 'd/guide.pdf')
        return client.post('/api/documents', json=body, headers=headers)

    def test_issuing_role_scopes_everything(self, docs):
        client, db = docs
        a = self._add(client, CORR).get_json()
        b = self._add(client, ROLE_A).get_json()
        assert (a['role'], b['role']) == ('correspondants', 'role-a')

        def ids(h, q=''):
            return {d['id'] for d in client.get('/api/documents' + q, headers=h).get_json()['documents']}
        assert ids(CORR) == {a['id']}
        assert ids(ROLE_A) == {b['id']}
        assert ids(ADMIN) == {a['id'], b['id']}
        assert ids(ADMIN, '?role=role-a') == {b['id']}
        r = client.get('/api/documents?role=role-a', headers=CORR)
        assert r.status_code == 403 and r.get_json()['code'] == 'role_not_held'

        r = client.get('/api/documents/%d' % b['id'], headers=CORR)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'
        r = client.delete('/api/documents/%d' % b['id'], headers=CORR)
        assert r.status_code == 403 and r.get_json()['code'] == 'out_of_scope'
        assert len(db.rows) == 2
        assert client.delete('/api/documents/%d' % b['id'], headers=ROLE_A).status_code == 200
        r = client.get('/api/documents/%d' % b['id'], headers=ROLE_A)
        assert r.status_code == 404 and r.get_json()['code'] == 'target_not_found'

    def test_admin_designates_role(self, docs):
        client, _ = docs
        r = self._add(client, ADMIN)
        assert r.status_code == 400 and r.get_json()['code'] == 'role_required'
        assert self._add(client, ADMIN, role='role-a').get_json()['role'] == 'role-a'
        assert self._add(client, ADMIN, role='nope').status_code == 404

    def test_cap_counts_per_role(self, docs):
        client, _ = docs
        from routes import documents
        with patch.object(documents, 'MAX_DOCUMENTS', 1):
            assert self._add(client, CORR).status_code == 201
            assert self._add(client, CORR).status_code == 409
            assert self._add(client, ROLE_A).status_code == 201


# ---------------------------------------------------------------------------
# Règles pures de roles.py ajoutées pour l'étape 3
# ---------------------------------------------------------------------------

class TestRoleHelpers:
    def test_app_visible(self):
        assert roles.app_visible(['example-user-portail'], ['example-correspondants-portail'])
        assert roles.app_visible([], [])
        assert not roles.app_visible(['example-pop-a'], ['example-correspondants-portail'])
        assert roles.app_visible(['example-pop-a'], ['example-pop-a'])
        assert roles.app_visible(['example-pop-a'], ['example-role-a'])
        # Mixte (réservé + ordinaire) : pas propre à une population.
        assert roles.app_visible(['example-pop-a', 'example-user-portail'], ['example-user-portail'])

    def test_in_population(self):
        corr, role_a = roles.role_by_id('correspondants'), roles.role_by_id('role-a')
        assert roles.in_population(corr, ['example-user-portail'])
        assert not roles.in_population(corr, ['example-user-portail', 'example-pop-a'])
        assert roles.in_population(role_a, ['example-pop-a'])
        assert not roles.in_population(role_a, ['example-user-portail'])
        assert roles.in_population(role_a, ['example-admin-portail'])

    def test_reserved_hidden(self):
        assert roles.reserved_hidden('example-pop-a', ['example-correspondants-portail'])
        assert not roles.reserved_hidden('example-user-portail', ['example-role-a'])
        assert not roles.reserved_hidden('example-pop-a', ['example-role-a'])

    def test_keycloak_network_error_is_unavailable(self):
        import requests
        with patch('routes.keycloak.get_keycloak_service_token', return_value='t'), \
             patch('roles.http_requests.get', side_effect=requests.ConnectionError()):
            for call in (lambda: roles.resolve_user('x'), lambda: roles.group_exists('example-x'),
                         lambda: roles.group_member_logins('example-x')):
                with pytest.raises(roles.KeycloakUnavailable):
                    call()


# ---------------------------------------------------------------------------
# Migrations (db.py)
# ---------------------------------------------------------------------------

class RecordingCursor:
    def __init__(self):
        self.sql = []
        self.rowcount = 0

    def execute(self, sql, params=()):
        self.sql.append((' '.join(sql.split()), params))


def test_ensure_schema_migrates_documents_and_announcement():
    import db
    cur = RecordingCursor()
    db.ensure_schema(cur, is_local=True)
    stmts = [s for s, _ in cur.sql]
    assert 'ALTER TABLE sportal_document ADD COLUMN IF NOT EXISTS role TEXT' in stmts
    upd = [(s, p) for s, p in cur.sql if s.startswith('UPDATE sportal_document')]
    assert upd and upd[0][1] == ('correspondants',)
    ann = [(s, p) for s, p in cur.sql if s.startswith('UPDATE sportal_settings SET key')]
    assert ann and ann[0][1] == ('announcement:correspondants', 'announcement:correspondants')
    assert "WHERE key = 'announcement'" in ann[0][0] and 'NOT EXISTS' in ann[0][0]
    assert not any(s.startswith(('DROP', 'DELETE', 'TRUNCATE')) for s in stmts)


def test_publication_migration_gives_user_group():
    import db
    cur = RecordingCursor()
    conn = MagicMock()
    conn.cursor.return_value = cur
    with patch('db.get_all_db_sources', return_value=[{'name': 'local', 'db_info': {'h': 1}}]), \
         patch('db.get_db_connection', return_value=conn):
        db.migrate_publication_groups('example-user-portail')
    (sql, params), = cur.sql
    assert sql.startswith('INSERT INTO guacamole_connection_attribute')
    assert 'NOT EXISTS' in sql and 'ON CONFLICT' in sql
    assert params == ('portail-groups', '["example-user-portail"]', 'portail-label', 'portail-groups')
    conn.commit.assert_called_once()


def test_role_tabs_migration_renames_correspondants_setting():
    import db
    cur = RecordingCursor()
    db.ensure_schema(cur, is_local=True)
    tabs = [(s, p) for s, p in cur.sql if "'console:corr_tabs'" in s]
    assert tabs and tabs[0][0].startswith('UPDATE sportal_settings SET key') and 'NOT EXISTS' in tabs[0][0]
    assert tabs[0][1] == ('console:role_tabs:correspondants', 'console:role_tabs:correspondants')


class TestRoleTabs:
    """GET/PUT /api/policy/role-tabs/{role} : un réglage par rôle, défaut si
    jamais configuré, 503 si la base est injoignable (jamais le défaut)."""

    @pytest.fixture
    def settings(self, client):
        from routes import policy
        store = {}

        class Cur:
            def execute(self, sql, params):
                self.sql, self.params = sql, params
                if sql.lstrip().startswith('INSERT'):
                    store[params[0]] = {'value': params[1], 'updated_by': params[2],
                                        'updated_at': '2026-11-09 10:00:00'}

            def fetchone(self):
                return store.get(self.params[0])

        conn = MagicMock()
        conn.cursor.return_value = Cur()
        with patch.object(policy, 'get_db_connection', return_value=conn):
            yield client, store

    def test_default_when_never_set(self, settings):
        client, _ = settings
        d = client.get('/api/policy/role-tabs/role-a', headers=ROLE_A).get_json()
        assert d['role'] == 'role-a' and d['tabs'] == ['display', 'infra', 'access']
        assert d['updatedBy'] is None and 'containers' in d['allTabs']

    def test_admin_sets_one_role_only(self, settings):
        client, store = settings
        r = client.put('/api/policy/role-tabs/role-a', json={'tabs': ['display', 'display']}, headers=ADMIN)
        assert r.status_code == 200 and r.get_json()['tabs'] == ['display']
        assert set(store) == {'console:role_tabs:role-a'}
        d = client.get('/api/policy/role-tabs/role-a', headers=USER).get_json()
        assert d['tabs'] == ['display'] and d['updatedBy'] == 'admin.sys'
        assert client.get('/api/policy/role-tabs/correspondants', headers=CORR).get_json()['tabs'] == \
            ['display', 'infra', 'access']

    def test_put_admin_only(self, settings):
        client, store = settings
        r = client.put('/api/policy/role-tabs/correspondants', json={'tabs': ['display']}, headers=CORR)
        assert r.status_code == 403 and not store

    def test_unknown_role(self, settings):
        client, _ = settings
        for r in (client.get('/api/policy/role-tabs/nope', headers=ADMIN),
                  client.put('/api/policy/role-tabs/nope', json={'tabs': []}, headers=ADMIN)):
            assert r.status_code == 404 and r.get_json()['code'] == 'unknown_role'

    def test_unknown_tab(self, settings):
        client, store = settings
        r = client.put('/api/policy/role-tabs/role-a', json={'tabs': ['root']}, headers=ADMIN)
        assert r.status_code == 400 and 'allTabs' in r.get_json() and not store

    def test_db_down_is_explicit(self, client):
        from routes import policy
        with patch.object(policy, 'get_db_connection', side_effect=RuntimeError('down')):
            r = client.get('/api/policy/role-tabs/role-a', headers=ROLE_A)
        assert r.status_code == 503 and r.get_json()['code'] == 'db_unavailable'


def test_mixed_audience_read_only(client, store):
    general = USER['X-Forwarded-Groups']
    mixed = dict(ROLE_A)
    mixed['X-Forwarded-Groups'] += ',' + general
    url = URL_PRES + '?group=' + general
    assert client.get(url, headers=mixed).get_json()['canEdit'] is False
    assert client.put(url, headers=mixed, json={'hidden': ['x']}).status_code == 403
    assert client.get(url, headers=CORR).get_json()['canEdit'] is True
    assert not store


def test_audience_catalogue_is_admin_only(client, manifest):
    population = POP_A['X-Forwarded-Groups'].split(',')[0]
    url = '/api/catalogue?group=' + population
    with patch('routes.app_links._published_connections', return_value=[]), \
         patch('routes.links.load_free_links', return_value=[]):
        assert client.get(url, headers=ROLE_A).status_code == 403
        assert client.get('/api/catalogue?group=unknown', headers=ADMIN).status_code == 400
        assert 'popapp' in {a['id'] for a in client.get(url, headers=ADMIN).get_json()['links']}
        assert 'popapp' not in {a['id'] for a in client.get('/api/catalogue', headers=ADMIN).get_json()['links']}


def test_directory_pages_are_filtered_before_slicing(client):
    group = USER['X-Forwarded-Groups']
    users = [{'username': 'demo%03d' % i} for i in range(1, 621)]

    def directory(url, params, **kwargs):
        if url.endswith('/groups'):
            return FakeResponse([{'id': 'g', 'name': group}])
        first = params['first']
        return FakeResponse(users[first:first + params['max']])

    url = '/api/groups/' + group + '/members'
    with patch('routes.keycloak.get_keycloak_service_token', return_value='token'), \
         patch('routes.keycloak.http_requests.get', side_effect=directory):
        last = client.get(url + '?page=13', headers=ADMIN).get_json()
        assert len(last['members']) == 20 and last['hasMore'] is False
        assert last['members'][-1]['username'] == 'demo620'
        filtered = client.get(url + '?page=1&q=DEMO620', headers=ADMIN).get_json()
        assert len(filtered['members']) == 1 and not filtered['hasMore']
        assert client.get(url + '?page=0', headers=ADMIN).status_code == 400
        with patch.object(roles, 'login_visible_predicate', return_value=lambda login: login > 'demo120'):
            hits = client.get('/api/users?q=demo', headers=CORR).get_json()['users']
            assert len(hits) == 30 and hits[0]['username'] == 'demo121'
            page = client.get(url + '?page=1', headers=CORR).get_json()
            assert page['hasMore'] and page['members'][0]['username'] == 'demo121'


def test_member_read_failure_is_not_an_empty_group(client):
    group = USER['X-Forwarded-Groups']
    with patch('routes.keycloak.get_keycloak_service_token', return_value='token'), \
         patch('routes.keycloak.http_requests.get', side_effect=[
             FakeResponse([{'name': group, 'id': 'g'}]), FakeResponse([], 502)]):
        assert client.get('/api/groups/' + group + '/members', headers=ADMIN).status_code == 503


def test_presentation_database_failure_blocks_overwrite(client):
    url = URL_PRES + '?group=' + USER['X-Forwarded-Groups']
    with patch('routes.content.get_db_connection', side_effect=RuntimeError()), \
         patch('routes.content._save') as save:
        assert client.get(url, headers=ADMIN).status_code == 503
        assert client.put(url, headers=ADMIN, json={'hidden': []}).status_code == 503
        save.assert_not_called()
