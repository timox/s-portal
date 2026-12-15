"""Vision réelle : évaluateur HAProxy (haproxy_access.py) et GET /api/policy/effective."""

import json
from unittest.mock import patch, MagicMock

import pytest

from app import app as flask_app
from haproxy_access import HaproxyAccess, group_of_pattern

ADMIN = {'X-Forwarded-User': 'admin.sys', 'X-Forwarded-Groups': 'GG-ADMIN-PORTAIL'}
USER = {'X-Forwarded-User': 'jean.dupont', 'X-Forwarded-Groups': 'GG-USER-PORTAIL'}


def _grp(name):
    esc = name.replace('-', '\\-')
    return ('var(req.auth_response_header.x_auth_request_groups) -m reg '
            '(^|,)[[:space:]]*%s[[:space:]]*(,|$)' % esc)


# Extrait de haproxy.cfg tel que le rend haproxy.cfg.j2.
CFG = """
global
    log stdout format raw local0
frontend ft_http
    bind *:80
    acl host_ignored hdr(host) -i ignored.example.com
frontend ft_https
    bind *:443
    acl host_portal hdr(host) -i portail.example.com
    acl host_guacamole hdr(host) -i guacamole.example.com
    acl host_pingvin hdr(host) -i pingvin.example.com
    acl is_oidc_native hdr(host) -i pingvin.example.com
    acl no_auth_path path_beg /oauth2/
    acl no_auth_path var(txn.filestash_upload) -m bool
    acl is_pharmsap_path path_beg /PharmSapWeb /PHARMSAPWEB_WEB
    acl is_weird_path method POST
    http-request deny deny_status 429 if host_portal
    http-request lua.auth-request bk_oauth2_auth /oauth2/auth if !is_oidc_native !no_auth_path
    acl guacamole_authorized %s
    acl guacamole_authorized %s
    http-request deny deny_status 403 if host_guacamole { var(txn.auth_response_successful) -m bool } !guacamole_authorized !no_auth_path
    acl pharmsap_authorized %s
    http-request return status 403 content-type "text/html" string "<h1>Acces</h1>" if host_portal is_pharmsap_path { var(txn.auth_response_successful) -m bool } !pharmsap_authorized !no_auth_path
backend bk_portal_web
    acl host_backend hdr(host) -i backend.example.com
""" % (_grp('GG-USER-PORTAIL'), _grp('GG-USER-GUACAMOLE'), _grp('GG-PHARMSAP'))


@pytest.fixture
def proxy():
    return HaproxyAccess(CFG)


class TestHaproxyAccess:
    def test_reads_only_the_https_frontend(self, proxy):
        assert 'portail.example.com' in proxy.hosts
        assert 'ignored.example.com' not in proxy.hosts
        assert 'backend.example.com' not in proxy.hosts

    def test_exact_group_pattern(self):
        assert group_of_pattern('(^|,)[[:space:]]*GG\\-A\\-B[[:space:]]*(,|$)') == 'GG-A-B'
        assert group_of_pattern('^GG') is None

    @pytest.mark.parametrize('groups,decision,by', [
        (['GG-PRESTA-PORTAIL'], 'denied', []),
        (['GG-PRESTA-PORTAIL', 'GG-USER-GUACAMOLE'], 'granted', ['GG-USER-GUACAMOLE']),
        (['GG-USER-PORTAIL'], 'granted', ['GG-USER-PORTAIL']),
    ])
    def test_host_gate(self, proxy, groups, decision, by):
        r = proxy.check('https://guacamole.example.com/guacamole/', groups)
        assert r['decision'] == decision
        assert r['grantedBy'] == by
        assert r['allowedGroups'] == ['GG-USER-PORTAIL', 'GG-USER-GUACAMOLE']

    def test_group_name_must_match_exactly(self, proxy):
        r = proxy.check('https://guacamole.example.com/', ['GG-USER-PORTAIL-X'])
        assert r['decision'] == 'denied'

    def test_path_gate_with_return_403(self, proxy):
        r = proxy.check('https://portail.example.com/PharmSapWeb/index', ['GG-USER-PORTAIL'])
        assert r['decision'] == 'denied' and 'return status 403' in r['rule']
        assert r['allowedGroups'] == ['GG-PHARMSAP']
        assert proxy.check('https://portail.example.com/PharmSapWeb', ['GG-PHARMSAP'])['decision'] == 'granted'

    def test_ungated_portal_path_is_granted(self, proxy):
        r = proxy.check('https://portail.example.com/', ['GG-ANY'])
        assert r == {'decision': 'granted', 'allowedGroups': [], 'grantedBy': [], 'rule': None}

    def test_oidc_native_host_lets_the_app_decide(self, proxy):
        assert proxy.check('https://pingvin.example.com/', [])['decision'] == 'app_decides'

    def test_host_not_served_is_external(self, proxy):
        assert proxy.check('https://webmail.example.com/', [])['decision'] == 'external'
        assert proxy.check('', [])['decision'] == 'external'

    def test_unreadable_criterion_is_unknown_never_guessed(self):
        cfg = CFG.replace('if host_guacamole {', 'if host_guacamole is_weird_path {')
        r = HaproxyAccess(cfg).check('https://guacamole.example.com/', ['GG-USER-PORTAIL'])
        assert r['decision'] == 'unknown' and 'is_weird_path' in r['rule']


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

MANIFEST = {
    'accessMatrix': {'portal': {'user_groups': ['GG-USER-PORTAIL', 'GG-PRESTA-PORTAIL'],
                                'admin_groups': ['GG-ADMIN-PORTAIL']}},
    'arch': {'catalogue': [
        {'id': 'guacamole', 'type': 'oidc', 'name': 'Guacamole', 'order': 10,
         'url': 'https://guacamole.example.com/guacamole/', 'deployed': True,
         'userGroups': ['GG-USER-PORTAIL', 'GG-USER-GUACAMOLE'], 'adminGroups': []},
        {'id': 'pharmsap', 'type': 'proxysite', 'name': 'PharmSap', 'order': 20,
         'url': 'https://portail.example.com/PharmSapWeb', 'deployed': True,
         'userGroups': [], 'adminGroups': []},
        {'id': 'notes', 'type': 'oidc', 'name': 'Notes', 'order': 30,
         'url': 'https://notes.example.com/', 'deployed': False,
         'userGroups': ['GG-USER-PORTAIL'], 'adminGroups': []},
        {'id': 'intranet', 'type': 'bastion', 'name': 'Intranet', 'order': 40,
         'url': 'https://intranet.lan/', 'deployed': True,
         'userGroups': [], 'adminGroups': []},
    ]},
    'rights': [
        {'id': 'guacamole', 'url': 'https://guacamole.example.com/guacamole/', 'launch': None,
         'apiRoutes': []},
        {'id': 'notes', 'url': 'https://notes.example.com/', 'launch': None, 'apiRoutes': []},
        {'id': 'filestash', 'url': 'https://portail.example.com/filestash/',
         'launch': '/api/applications/filestash/open/', 'apiRoutes': ['filestash_api']},
        {'id': 'antibot', 'url': None, 'launch': None, 'apiRoutes': ['antibot_api']},
        {'id': 'oubli', 'url': 'https://portail.example.com/oubli/', 'launch': None,
         'apiRoutes': []},
    ],
}
PUB_ROWS = [{'connection_id': 227, 'connection_name': 'Webact', 'label': 'Webact',
             'icon': None, 'category': None, 'groups': '["GG-USER-PORTAIL"]'}]


@pytest.fixture
def env(tmp_path):
    cfg = tmp_path / 'haproxy.cfg'
    cfg.write_text(CFG, encoding='utf-8')
    man = tmp_path / 'policy-manifest.json'
    man.write_text(json.dumps(MANIFEST), encoding='utf-8')
    settings = {'links:free': [{'id': 'wiki', 'label': 'Wiki', 'url': 'https://wiki.example.com',
                                'groups': ['GG-PRESTA-PORTAIL']},
                               {'id': 'partage', 'label': 'Partage',
                                'url': 'https://portail.example.com/api/applications/filestash/open/NAS/',
                                'groups': ['GG-USER-PORTAIL']}],
                'content:applications:presentation:GG-USER-PORTAIL': {
                    'hidden': ['guacamole'], 'labels': {'pharmsap': 'Pharmacie'},
                    'order': ['intranet']}}
    cur = MagicMock()
    cur.fetchall.side_effect = [PUB_ROWS, [{'connection_id': 227, 'name': 'GG-USER-PORTAIL'}]]
    conn = MagicMock()
    conn.cursor.return_value = cur
    flask_app.config['TESTING'] = True
    with patch('config.HAPROXY_CFG_PATH', str(cfg)), \
         patch('config.POLICY_MANIFEST_PATH', str(man)), \
         patch('routes.policy.POLICY_MANIFEST_PATH', str(man)), \
         patch('config.BASTION_SELFSERVICE_ENABLED', True), \
         patch('config.BASTION_SELFSERVICE_GROUP', ''), \
         patch('routes.content.VIEW_AUDIENCES', ['GG-ADMIN-PORTAIL', 'GG-PRESTA-PORTAIL', 'GG-USER-PORTAIL']), \
         patch('db.read_settings', side_effect=lambda keys: {k: v for k, v in settings.items() if k in keys}), \
         patch('db.get_guacamole_connection', return_value=conn):
        with flask_app.test_client() as c:
            yield c


def _items(r):
    return {i['id']: i for i in r.get_json()['items']}


def _rights(r):
    return {i['id']: i for i in r.get_json()['rights']}


class TestEffectiveRoute:
    URL = '/api/policy/effective'

    def test_reserved_to_admins(self, env):
        r = env.get(self.URL + '?groups=GG-USER-PORTAIL', headers=USER)
        assert r.status_code == 403 and r.get_json()['code'] == 'admin_required'

    @pytest.mark.parametrize('q', ['', '?groups=', '?groups=bad%09name', '?groups=' + 'x' * 257])
    def test_groups_required(self, env, q):
        r = env.get(self.URL + q, headers=ADMIN)
        assert r.status_code == 400 and r.get_json()['code'] == 'bad_request'

    def test_user_view(self, env):
        r = env.get(self.URL + '?groups=GG-USER-PORTAIL', headers=ADMIN)
        assert r.status_code == 200
        d = r.get_json()
        assert d['portalEntry']['allowed'] is True and d['audience'] == 'GG-USER-PORTAIL'
        it = _items(r)
        # Tuile Guacamole masquée : jugée dans les droits, pas comme une tuile.
        assert it['guacamole']['masked'] and it['guacamole']['access']['decision'] == 'granted'
        assert it['guacamole']['verdict'] == 'not_displayed'
        assert it['conn-227']['displayed'] and it['conn-227']['verdict'] == 'ok'
        assert it['conn-227']['access']['grantedBy'] == ['GG-USER-PORTAIL']
        # Tuile servie à tous, refusée par HAProxy.
        assert it['pharmsap']['verdict'] == 'tile_without_access'
        assert it['notes']['access']['decision'] == 'not_deployed'
        # Non déployée : servie à personne par /api/catalogue.
        assert it['notes']['served'] is False and it['notes']['verdict'] == 'not_displayed'
        assert it['intranet']['access']['source'] == 'navigateur-confine'
        assert it['wiki']['served'] is False and it['wiki']['verdict'] == 'not_displayed'

    def test_keycloak_group_names_with_spaces_and_accents(self, env):
        q = 'GG-USER-PORTAIL,Admins%20du%20domaine,.DSI.Syst%C3%A8mes%20d%27Information'
        r = env.get(self.URL + '?groups=' + q, headers=ADMIN)
        assert r.status_code == 200
        assert r.get_json()['groups'][1:] == ['Admins du domaine', ".DSI.Systèmes d'Information"]
        assert r.get_json()['audience'] == 'GG-USER-PORTAIL'

    def test_home_order_label_and_icon(self, env):
        r = env.get(self.URL + '?groups=GG-USER-PORTAIL', headers=ADMIN)
        ids = [i['id'] for i in r.get_json()['items']]
        # Ordre de la vue d'abord, puis celui du catalogue (order 0, puis libellé).
        assert ids[:5] == ['intranet', 'partage', 'conn-227', 'wiki', 'guacamole']
        it = _items(r)
        assert it['pharmsap']['displayLabel'] == 'Pharmacie'
        assert it['pharmsap']['label'] == 'PharmSap'
        assert it['guacamole']['displayLabel'] == 'Guacamole'
        assert it['conn-227']['icon'] == 'app-window' and it['guacamole']['icon'] == 'link'

    def test_presta_with_guacamole_group(self, env):
        r = env.get(self.URL + '?groups=GG-PRESTA-PORTAIL,GG-USER-GUACAMOLE', headers=ADMIN)
        it = _items(r)
        assert r.get_json()['audience'] == 'GG-PRESTA-PORTAIL'
        # Entre dans Guacamole, tuile servie et non masquée dans cette vue.
        assert it['guacamole']['verdict'] == 'ok'
        # Publication non servie et sans READ : cohérent.
        assert it['conn-227']['served'] is False
        assert it['conn-227']['access']['decision'] == 'denied'
        assert it['wiki']['displayed'] and it['wiki']['access']['decision'] == 'external'
        assert it['wiki']['verdict'] == 'app_decides'

    def test_access_granted_by_second_group(self, env):
        r = env.get(self.URL + '?groups=GG-PRESTA-PORTAIL,GG-USER-PORTAIL', headers=ADMIN)
        it = _items(r)
        # Vue PRESTA : Webact servi (groupe USER), Guacamole ouvert par USER.
        assert it['guacamole']['access']['grantedBy'] == ['GG-USER-PORTAIL']

    def test_rights_user(self, env):
        rt = _rights(env.get(self.URL + '?groups=GG-USER-PORTAIL', headers=ADMIN))
        assert set(rt) == {'guacamole', 'notes', 'filestash', 'antibot', 'oubli'}
        # Tuile masquée, mais la publication affichée consomme le droit.
        g = rt['guacamole']
        assert {(c['kind'], c['ref'], c['reachable']) for c in g['consumers']} == {
            ('tile', 'guacamole', False), ('publication', 'conn-227', True)}
        assert g['verdict'] == 'ok'
        # Droit sans tuile du catalogue : consommé par un lien libre vers le lanceur.
        f = rt['filestash']
        assert f['launch'] == '/api/applications/filestash/open/'
        assert ('tile', 'partage', True) in {(c['kind'], c['ref'], c['reachable']) for c in f['consumers']}
        assert ('api', 'filestash_api', False) in {(c['kind'], c['ref'], c['reachable']) for c in f['consumers']}
        assert f['access']['decision'] == 'granted' and f['verdict'] == 'ok'
        # Routes de pilotage seules : garde admin d'api-v2.
        a = rt['antibot']
        assert a['access']['source'] == 'api-v2' and a['access']['decision'] == 'denied'
        assert a['verdict'] == 'ok'
        # Ouvert, rien ne s'en sert : la vraie anomalie.
        assert rt['oubli']['consumers'] == [] and rt['oubli']['verdict'] == 'right_without_consumer'
        # Application non déployée : sa tuile n'est plus servie, rien n'y mène.
        assert rt['notes']['access']['decision'] == 'not_deployed'
        assert rt['notes']['verdict'] == 'ok'

    def test_rights_granted_unused(self, env):
        # PRESTA : Filestash ouvert (aucune barrière de groupe), lien Partage non servi.
        rt = _rights(env.get(self.URL + '?groups=GG-PRESTA-PORTAIL', headers=ADMIN))
        assert rt['filestash']['verdict'] == 'granted_unused'

    def test_rights_admin_reaches_api_routes(self, env):
        rt = _rights(env.get(self.URL + '?groups=GG-ADMIN-PORTAIL', headers=ADMIN))
        a = rt['antibot']
        assert a['access']['decision'] == 'granted'
        assert a['consumers'] == [{'kind': 'api', 'ref': 'antibot_api', 'reachable': True}]
        assert a['verdict'] == 'ok'

    def test_manifest_without_rights_is_503(self, env, tmp_path):
        man = tmp_path / 'old.json'
        man.write_text(json.dumps({k: v for k, v in MANIFEST.items() if k != 'rights'}), encoding='utf-8')
        with patch('routes.policy.POLICY_MANIFEST_PATH', str(man)), \
             patch('config.POLICY_MANIFEST_PATH', str(man)):
            r = env.get(self.URL + '?groups=GG-USER-PORTAIL', headers=ADMIN)
        assert r.status_code == 503 and r.get_json()['code'] == 'manifest_unavailable'

    def test_entry_refused(self, env):
        r = env.get(self.URL + '?groups=GG-USER-GUACAMOLE', headers=ADMIN)
        d = r.get_json()
        assert d['portalEntry']['allowed'] is False and d['audience'] is None
        assert {i['verdict'] for i in d['items']} == {'entry_refused'}

    def test_haproxy_cfg_missing_is_503(self, env):
        with patch('config.HAPROXY_CFG_PATH', '/nonexistent/haproxy.cfg'):
            r = env.get(self.URL + '?groups=GG-USER-PORTAIL', headers=ADMIN)
        assert r.status_code == 503 and r.get_json()['code'] == 'haproxy_config_unavailable'

    def test_portal_store_down_is_502(self, env):
        with patch('db.read_settings', side_effect=Exception('down')):
            r = env.get(self.URL + '?groups=GG-USER-PORTAIL', headers=ADMIN)
        assert r.status_code == 502 and r.get_json()['code'] == 'store_unavailable'

    def test_guacamole_db_down_is_502(self, env):
        with patch('db.get_guacamole_connection', side_effect=Exception('down')):
            r = env.get(self.URL + '?groups=GG-USER-PORTAIL', headers=ADMIN)
        assert r.status_code == 502 and r.get_json()['code'] == 'guacamole_db_unreachable'


class TestCatalogueDeployed:
    """/api/catalogue ne sert pas une application marquée non déployée."""

    def test_projection_and_served_to(self, env):
        from routes.app_links import _projection, served_to
        apps = {a['id']: a for a in _projection()}
        assert apps['notes']['deployed'] is False and apps['guacamole']['deployed'] is True
        assert served_to(apps['notes'], ['GG-USER-PORTAIL']) is False
        assert served_to(apps['guacamole'], ['GG-USER-PORTAIL']) is True
        # Liens libres et publications n'ont pas de drapeau : servis selon leurs groupes.
        assert served_to({'groups': []}, []) is True
