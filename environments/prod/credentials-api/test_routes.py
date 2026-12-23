#!/usr/bin/env python3
"""Tests des routes credentials-api (modele v3, surface front).

Couvre :
- credential_store : helpers purs (labels) ;
- routes credentials.py : liste, defaut (GET/POST/DELETE), nommes (admin),
  par-connexion (requires_clone) — stockage mocke ;
- auth : 401 sans en-tete X-Forwarded-User ;
- launch.py : resolution credential mockee.

Sans base de donnees : credential_store et les acces DB sont mockes.

Lancement :
    cd environments/prod/credentials-api
    CREDAPI_SKIP_BOOTSTRAP=1 pytest test_routes.py -v
"""

import os
from unittest.mock import patch, MagicMock, ANY

os.environ.setdefault('ENCRYPTION_KEY', 'unit-test-encryption-key-0123456789')
os.environ.setdefault('DB_PASS', 'unit-test')
os.environ.setdefault('JSON_SECRET_KEY', '0123456789abcdef0123456789abcdef')
os.environ['CREDAPI_SKIP_BOOTSTRAP'] = '1'

import pytest  # noqa: E402
from app import app as flask_app  # noqa: E402

USER = {'X-Forwarded-User': 'jean.dupont'}
ADMIN = {'X-Forwarded-User': 'admin.sys', 'X-Forwarded-Groups': 'example-admin-portail'}


@pytest.fixture
def client():
    flask_app.config['TESTING'] = True
    with flask_app.test_client() as c:
        yield c


# ---------------------------------------------------------------------------
# credential_store : helpers purs
# ---------------------------------------------------------------------------

class TestStoreHelpers:
    def test_per_connection_label_local(self):
        import credential_store as store
        assert store._per_connection_label('local', 7) == 'connection-7'

    def test_per_connection_label_remote(self):
        import credential_store as store
        assert store._per_connection_label('guac16', 7) == 'connection-guac16-7'

    def test_named_label_detection(self):
        import credential_store as store
        assert store._is_named_label('mon-cred') is True
        assert store._is_named_label('AD principal') is False
        assert store._is_named_label('default') is False
        assert store._is_named_label('connection-12') is False
        assert store._is_named_label('connection-guac16-3') is False


class TestGuacParamsSSHKeyExclusion:
    """private-key/sftp-private-key ne doivent JAMAIS etre materialisables en
    base (meme discipline que password) — cf. auth_method=ssh_key."""

    def test_ssh_catalogue_excludes_private_keys(self):
        import guac_params
        ssh = guac_params.PARAMETRES['ssh']
        assert 'private-key' not in ssh
        assert 'sftp-private-key' not in ssh
        assert 'passphrase' not in ssh
        # Les cles PUBLIQUES restent materialisables (non secretes).
        assert 'public-key' in ssh
        assert 'sftp-public-key' in ssh


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

class TestAuth:
    def test_list_credentials_requires_auth(self, client):
        assert client.get('/api/users/me/credentials').status_code == 401

    def test_default_requires_auth(self, client):
        assert client.get('/api/users/me/credentials/default').status_code == 401

    def test_named_requires_admin(self, client):
        # Authentifie mais non-admin -> 403
        r = client.get('/api/users/me/credentials/named', headers=USER)
        assert r.status_code == 403


# ---------------------------------------------------------------------------
# /api/users/me/credentials (liste) + par-connexion
# ---------------------------------------------------------------------------

class TestCredentialsList:
    def test_list_credentials(self, client):
        sample = [{'connection_id': 5, 'source': 'local', 'ad_login': 'jd',
                   'is_valid': True, 'connection_name': 'PC', 'protocol': 'rdp'}]
        with patch('credential_store.list_connection_credentials', return_value=sample) as m:
            r = client.get('/api/users/me/credentials', headers=USER)
        assert r.status_code == 200
        assert r.get_json()['credentials'] == sample
        m.assert_called_once_with('jean.dupont')

    def test_get_connection_credential_absent(self, client):
        with patch('credential_store.get_connection_credential', return_value=None):
            r = client.get('/api/users/me/credentials/5?source=local', headers=USER)
        assert r.status_code == 200
        assert r.get_json()['has_credentials'] is False

    def test_save_connection_credential_requires_clone(self, client):
        # Connexion a variables Guacamole -> 409 requires_clone, pas de stockage.
        fake_cur = MagicMock()
        fake_cur.fetchone.side_effect = [
            {'connection_name': 'Partagee'},  # connexion existe
            {'exists': True},                 # (non utilise) — pas appele ici
        ]
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        with patch('routes.credentials.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.credentials.get_db_connection', return_value=fake_conn), \
             patch('routes.credentials.user_can_read_connection', return_value=True), \
             patch('credential_store.save_connection_credential') as save_mock:
            # 2e fetchone -> presence d'une variable ${GUAC_...}
            fake_cur.fetchone.side_effect = [{'connection_name': 'Partagee'}, (1,)]
            r = client.post('/api/users/me/credentials/9?source=local', json={'login': 'jd', 'password': 'x'}, headers=USER)
        assert r.status_code == 409
        body = r.get_json()
        assert body['requires_clone'] is True
        assert body['connection_id'] == 9
        save_mock.assert_not_called()

    def test_save_connection_credential_success(self, client):
        fake_cur = MagicMock()
        fake_cur.fetchone.side_effect = [{'connection_name': 'MonPC'}, None]  # existe, pas de variable
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        with patch('routes.credentials.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.credentials.get_db_connection', return_value=fake_conn), \
             patch('routes.credentials.user_can_read_connection', return_value=True), \
             patch('credential_store.save_connection_credential', return_value=8) as save_mock:
            r = client.post('/api/users/me/credentials/9?source=local', json={'login': 'jd', 'password': 'secret'}, headers=USER)
        assert r.status_code == 200
        body = r.get_json()
        assert body['success'] is True
        assert body['expires_in_hours'] == 8
        save_mock.assert_called_once_with('jean.dupont', 'local', 9, 'jd', 'secret')

    def test_save_connection_credential_denied_idor(self, client):
        fake_cur = MagicMock()
        fake_cur.fetchone.side_effect = [{'connection_name': 'Autre'}]
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        with patch('routes.credentials.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.credentials.get_db_connection', return_value=fake_conn), \
             patch('routes.credentials.user_can_read_connection', return_value=False), \
             patch('credential_store.save_connection_credential') as save_mock:
            r = client.post('/api/users/me/credentials/9', json={'login': 'jd', 'password': 'x'}, headers=USER)
        assert r.status_code == 403
        save_mock.assert_not_called()


# ---------------------------------------------------------------------------
# /api/users/me/credentials/default
# ---------------------------------------------------------------------------

class TestDefaultCredential:
    def test_get_default_present(self, client):
        from datetime import datetime
        acc = {'id': 1, 'login': 'jd', 'updated_at': datetime(2026, 6, 12),
               'expires_in_hours': 8, 'expires_at': datetime(2026, 6, 12), 'is_valid': True}
        with patch('credential_store.get_default', return_value=acc):
            r = client.get('/api/users/me/credentials/default', headers=USER)
        assert r.status_code == 200
        body = r.get_json()
        assert body['has_default'] is True
        assert body['credential']['login'] == 'jd'
        assert body['credential']['ad_login'] == 'jd'

    def test_get_default_absent(self, client):
        with patch('credential_store.get_default', return_value=None):
            r = client.get('/api/users/me/credentials/default', headers=USER)
        assert r.get_json()['has_default'] is False

    def test_get_default_utc_explicite(self, client):
        from datetime import datetime
        acc = {'id': 1, 'login': 'jd', 'updated_at': datetime(2026, 6, 12, 10),
               'expires_in_hours': 8, 'expires_at': datetime(2026, 6, 12, 18), 'is_valid': False}
        with patch('credential_store.get_default', return_value=acc):
            body = client.get('/api/users/me/credentials/default', headers=USER).get_json()
        assert body['credential']['expires_at'] == '2026-06-12T18:00:00+00:00'

    def test_user_default_capacite_requise(self, client):
        r = client.get('/api/users/jd/credentials/default', headers=USER)
        assert r.status_code == 403
        assert r.get_json()['code'] == 'capability_required'

    def test_user_default_admin(self, client):
        with patch('roles.check_target', return_value=None), \
             patch('credential_store.get_default', return_value=None):
            r = client.get('/api/users/jd/credentials/default', headers=ADMIN)
        assert r.status_code == 200
        assert r.get_json() == {'has_default': False}

    def test_user_default_magasin_injoignable(self, client):
        with patch('roles.check_target', return_value=None), \
             patch('credential_store.get_default', side_effect=RuntimeError('db')):
            r = client.get('/api/users/jd/credentials/default', headers=ADMIN)
        assert r.status_code == 503
        assert r.get_json()['code'] == 'store_unavailable'

    def test_historique_guacamole_capacite_requise(self, client):
        r = client.get('/api/applications/guacamole-web/history?user=jd', headers=USER)
        assert r.status_code == 403

    def test_historique_guacamole_user_requis(self, client):
        r = client.get('/api/applications/guacamole-web/history', headers=ADMIN)
        assert r.status_code == 400

    def test_historique_guacamole_source_injoignable(self, client):
        with patch('roles.check_target', return_value=None), \
             patch('routes.connections.get_all_db_sources', return_value=[{'name': 'local', 'db_info': None}]), \
             patch('routes.connections.get_db_connection', side_effect=RuntimeError('down')):
            r = client.get('/api/applications/guacamole-web/history?user=jd', headers=ADMIN)
        assert r.status_code == 200
        assert r.get_json() == {'user': 'jd', 'connections': [], 'unavailable': ['local']}

    def test_save_default_apply_to_all(self, client):
        with patch('credential_store.save_default', return_value='jd') as save_mock, \
             patch('credential_store.apply_default_to_all', return_value=3) as apply_mock:
            r = client.post('/api/users/me/credentials/default',
                            json={'login': 'jd', 'password': 'secret', 'apply_to_all': True}, headers=USER)
        assert r.status_code == 200
        body = r.get_json()
        assert body['success'] is True
        assert body['applied_to'] == 3
        save_mock.assert_called_once_with('jean.dupont', 'jd', 'secret')
        apply_mock.assert_called_once_with('jean.dupont')

    def test_save_default_missing_fields(self, client):
        r = client.post('/api/users/me/credentials/default', json={'login': 'jd'}, headers=USER)
        assert r.status_code == 400

    def test_delete_default(self, client):
        with patch('credential_store.delete_default', return_value=True):
            r = client.delete('/api/users/me/credentials/default', headers=USER)
        assert r.status_code == 200
        assert r.get_json()['success'] is True


# ---------------------------------------------------------------------------
# /api/users/me/credentials/named (admin)
# ---------------------------------------------------------------------------

class TestNamedCredentials:
    def test_list_named(self, client):
        sample = [{'id': 1, 'name': 'svc', 'ad_login': 'svc.acct', 'updated_at': None}]
        with patch('credential_store.list_named', return_value=sample):
            r = client.get('/api/users/me/credentials/named', headers=ADMIN)
        assert r.status_code == 200
        assert r.get_json()['credentials'] == sample

    def test_save_named(self, client):
        with patch('credential_store.save_named', return_value=42) as m:
            r = client.post('/api/users/me/credentials/named',
                            json={'name': 'svc', 'login': 'svc.acct', 'password': 'x'}, headers=ADMIN)
        assert r.status_code == 200
        assert r.get_json()['id'] == 42
        m.assert_called_once_with('admin.sys', 'svc', 'svc.acct', 'x')

    def test_save_named_reserved_prefix(self, client):
        r = client.post('/api/users/me/credentials/named',
                        json={'name': 'connection-5', 'login': 'x', 'password': 'y'}, headers=ADMIN)
        assert r.status_code == 400

    def test_delete_named_absent(self, client):
        with patch('credential_store.delete_named', return_value=None):
            r = client.delete('/api/users/me/credentials/named/99', headers=ADMIN)
        assert r.status_code == 404


# ---------------------------------------------------------------------------
# /api/launch/<id>
# ---------------------------------------------------------------------------

class TestCredentialAccounts:
    def test_list_accounts(self, client):
        sample = [{'id': 1, 'label': 'AD principal', 'login': 'jd', 'expires_in_hours': 8,
                   'is_default': True, 'is_valid': True, 'expires_at': None}]
        with patch('credential_store.list_accounts', return_value=sample) as m:
            r = client.get('/api/users/me/credentials/accounts', headers=USER)
        assert r.status_code == 200
        assert r.get_json()['credentials'] == sample
        m.assert_called_once_with('jean.dupont')

    def test_create_account_ok(self, client):
        acc = {'id': 9, 'label': 'Compte SVC', 'login': 'svc', 'expires_in_hours': 0, 'is_default': False}
        with patch('credential_store.create_account', return_value=acc) as m:
            r = client.post('/api/users/me/credentials/accounts',
                            json={'label': 'Compte SVC', 'login': 'svc', 'password': 'x', 'expires_in_hours': 0},
                            headers=USER)
        assert r.status_code == 201
        assert r.get_json()['credential']['expires_in_hours'] == 0
        # TTL 0 (jamais) accepté et transmis ; tags non fournis -> [] ;
        # auth_method non fourni -> 'password' par défaut, aucune clé SSH.
        m.assert_called_once_with('jean.dupont', 'Compte SVC', 'svc', 'x', 0, tags=[],
                                   auth_method='password', private_key=None, passphrase=None)

    def test_create_account_missing_fields(self, client):
        r = client.post('/api/users/me/credentials/accounts', json={'label': 'x'}, headers=USER)
        assert r.status_code == 400

    def test_create_account_ssh_key_ok(self, client):
        acc = {'id': 10, 'label': 'SSH lab', 'login': 'root', 'auth_method': 'ssh_key', 'is_default': False}
        with patch('credential_store.create_account', return_value=acc) as m:
            r = client.post('/api/users/me/credentials/accounts',
                            json={'label': 'SSH lab', 'login': 'root', 'auth_method': 'ssh_key',
                                  'private_key': '-----BEGIN OPENSSH PRIVATE KEY-----\nx\n-----END OPENSSH PRIVATE KEY-----'},
                            headers=USER)
        assert r.status_code == 201
        assert r.get_json()['credential']['auth_method'] == 'ssh_key'
        # password JAMAIS transmis au store pour un compte ssh_key.
        _, kwargs = m.call_args
        assert m.call_args[0][3] is None  # positionnel 'password'
        assert kwargs.get('private_key', '').startswith('-----BEGIN')

    def test_create_account_ssh_key_requires_private_key(self, client):
        r = client.post('/api/users/me/credentials/accounts',
                        json={'label': 'SSH lab', 'login': 'root', 'auth_method': 'ssh_key'},
                        headers=USER)
        assert r.status_code == 400

    def test_create_account_password_and_private_key_mutually_exclusive(self, client):
        r = client.post('/api/users/me/credentials/accounts',
                        json={'label': 'X', 'login': 'root', 'password': 'pw',
                              'private_key': '---BEGIN PRIVATE KEY---'},
                        headers=USER)
        assert r.status_code == 400

    def test_create_account_ssh_key_rejects_non_pem(self, client):
        r = client.post('/api/users/me/credentials/accounts',
                        json={'label': 'X', 'login': 'root', 'auth_method': 'ssh_key',
                              'private_key': 'ceci-nest-pas-une-cle'},
                        headers=USER)
        assert r.status_code == 400

    def test_update_account_switch_to_ssh_key_requires_private_key(self, client):
        # Basculer auth_method sans fournir le secret correspondant laisserait
        # le coffre incoherent avec le type declare -> refuse.
        current = {'id': 7, 'auth_method': 'password'}
        with patch('credential_store.get_account', return_value=current):
            r = client.put('/api/users/me/credentials/accounts/7',
                           json={'auth_method': 'ssh_key'}, headers=USER)
        assert r.status_code == 400

    def test_update_account_passphrase_only_not_supported(self, client):
        # La passphrase seule (sans private_key) n'est pas un declencheur de
        # secret reconnu -> ignoree silencieusement (pas d'ecriture, pas de
        # fetch de la methode actuelle : cf. commentaire de la route).
        with patch('credential_store.get_account') as m_get, \
             patch('credential_store.update_account', return_value={'id': 7, 'auth_method': 'ssh_key'}) as m_upd:
            r = client.put('/api/users/me/credentials/accounts/7',
                           json={'passphrase': 'nouvelle'}, headers=USER)
        assert r.status_code == 200
        m_get.assert_not_called()
        _, kwargs = m_upd.call_args
        assert 'private_key' not in kwargs
        assert 'passphrase' not in kwargs
        assert 'password' not in kwargs

    def test_create_account_reserved_label(self, client):
        r = client.post('/api/users/me/credentials/accounts',
                        json={'label': 'connection-5', 'login': 'a', 'password': 'b'}, headers=USER)
        assert r.status_code == 400

    def test_create_account_ttl_out_of_bounds(self, client):
        r = client.post('/api/users/me/credentials/accounts',
                        json={'label': 'X', 'login': 'a', 'password': 'b', 'expires_in_hours': 999999},
                        headers=USER)
        assert r.status_code == 400

    def test_create_account_duplicate_label(self, client):
        import psycopg2
        with patch('credential_store.create_account', side_effect=psycopg2.IntegrityError()):
            r = client.post('/api/users/me/credentials/accounts',
                            json={'label': 'AD principal', 'login': 'a', 'password': 'b'}, headers=USER)
        assert r.status_code == 409

    def test_update_account_not_found(self, client):
        with patch('credential_store.update_account', return_value=None):
            r = client.put('/api/users/me/credentials/accounts/7', json={'login': 'new'}, headers=USER)
        assert r.status_code == 404

    def test_delete_account(self, client):
        with patch('credential_store.delete_account', return_value=True):
            r = client.delete('/api/users/me/credentials/accounts/7', headers=USER)
        assert r.status_code == 204

    def test_create_account_with_tag(self, client):
        # "tags" : libelles libres AVEC couleur, multi-valeurs (cosmetiques).
        tags = [{'label': 'srv linux', 'color': 'info'}, {'label': 'lab', 'color': 'warning'}]
        acc = {'id': 9, 'label': 'SSH prod', 'login': 'root', 'tags': tags, 'is_default': False}
        with patch('credential_store.create_account', return_value=acc) as m:
            r = client.post('/api/users/me/credentials/accounts',
                            json={'label': 'SSH prod', 'login': 'root', 'password': 'x', 'tags': tags},
                            headers=USER)
        assert r.status_code == 201
        assert r.get_json()['credential']['tags'] == tags
        _, kwargs = m.call_args
        assert kwargs.get('tags') == tags

    def test_create_account_tag_too_long(self, client):
        r = client.post('/api/users/me/credentials/accounts',
                        json={'label': 'X', 'login': 'a', 'password': 'b',
                              'tags': [{'label': 'z' * 33, 'color': 'info'}]},
                        headers=USER)
        assert r.status_code == 400

    def test_create_account_invalid_color(self, client):
        r = client.post('/api/users/me/credentials/accounts',
                        json={'label': 'X', 'login': 'a', 'password': 'b',
                              'tags': [{'label': 'ok', 'color': 'fuchsia'}]},
                        headers=USER)
        assert r.status_code == 400

    def test_create_account_blank_tag_dropped(self, client):
        # Libelle vide ignore -> liste de tags vide transmise au store.
        with patch('credential_store.create_account', return_value={'id': 1}) as m:
            r = client.post('/api/users/me/credentials/accounts',
                            json={'label': 'X', 'login': 'a', 'password': 'b',
                                  'tags': [{'label': '   ', 'color': 'info'}]},
                            headers=USER)
        assert r.status_code == 201
        _, kwargs = m.call_args
        assert kwargs.get('tags') == []

    def test_update_account_tag(self, client):
        tags = [{'label': 'vnc poste', 'color': 'accent'}]
        with patch('credential_store.update_account', return_value={'id': 7, 'tags': tags}) as m:
            r = client.put('/api/users/me/credentials/accounts/7', json={'tags': tags}, headers=USER)
        assert r.status_code == 200
        _, kwargs = m.call_args
        assert kwargs.get('tags') == tags

    def test_update_account_tag_too_long(self, client):
        r = client.put('/api/users/me/credentials/accounts/7',
                       json={'tags': [{'label': 'z' * 33, 'color': 'info'}]}, headers=USER)
        assert r.status_code == 400


class TestDrives:
    def test_drives_requires_admin(self, client):
        r = client.get('/api/applications/guacamole-web/drives', headers=USER)
        assert r.status_code == 403

    def test_drives_agent_not_configured(self, client):
        # GUAC_AGENT_URL vide par defaut en test -> _guac_agent renvoie None -> 503
        r = client.get('/api/applications/guacamole-web/drives', headers=ADMIN)
        assert r.status_code == 503

    def test_drives_list_ok(self, client):
        body = {'drives': [{'name': 'jdupont', 'size_bytes': 10, 'file_count': 2, 'mtime': None}],
                'total_bytes': 10}
        with patch('routes.admin._guac_agent', return_value=(200, body)):
            r = client.get('/api/applications/guacamole-web/drives', headers=ADMIN)
        assert r.status_code == 200
        assert r.get_json()['drives'][0]['name'] == 'jdupont'

    def test_drives_purge_requires_admin(self, client):
        r = client.post('/api/applications/guacamole-web/drives/purge', json={'all': True}, headers=USER)
        assert r.status_code == 403

    def test_drives_purge_validation(self, client):
        r = client.post('/api/applications/guacamole-web/drives/purge', json={}, headers=ADMIN)
        assert r.status_code == 400

    def test_drives_purge_ok(self, client):
        with patch('routes.admin._guac_agent',
                   return_value=(200, {'purged': ['jdupont'], 'errors': []})) as m:
            r = client.post('/api/applications/guacamole-web/drives/purge',
                            json={'names': ['jdupont']}, headers=ADMIN)
        assert r.status_code == 200
        assert r.get_json()['purged'] == ['jdupont']
        m.assert_called_once_with('POST', '/drives/purge', json={'names': ['jdupont']})


class TestBinding:
    def test_put_binding_ok(self, client):
        with patch('credential_store.set_binding', return_value=True) as sm, \
             patch('credential_store.get_bound_credentials',
                   return_value={5: {'id': 9, 'label': 'Admin test', 'is_valid': True}}):
            r = client.put('/api/users/me/credentials/bindings/local/5',
                           json={'credential_account_id': 9}, headers=USER)
        assert r.status_code == 200
        assert r.get_json()['binding']['label'] == 'Admin test'
        sm.assert_called_once_with('jean.dupont', 'local', 5, 9)

    def test_put_binding_account_not_owned(self, client):
        with patch('credential_store.set_binding', return_value=False):
            r = client.put('/api/users/me/credentials/bindings/local/5',
                           json={'credential_account_id': 9}, headers=USER)
        assert r.status_code == 404

    def test_put_binding_missing_id(self, client):
        r = client.put('/api/users/me/credentials/bindings/local/5', json={}, headers=USER)
        assert r.status_code == 400

    def test_delete_binding(self, client):
        with patch('credential_store.clear_binding') as cm:
            r = client.delete('/api/users/me/credentials/bindings/local/5', headers=USER)
        assert r.status_code == 204
        cm.assert_called_once_with('jean.dupont', 'local', 5)


class TestLaunchPayload:
    def test_session_identity(self):
        # Identite de session (drive/extension) = nom d'utilisateur nu du credential.
        from guacamole import session_identity
        assert session_identity('EXAMPLE\\admin_jdoe') == 'admin_jdoe'
        assert session_identity('.\\admin_jdoe') == 'admin_jdoe'
        assert session_identity('admin_jdoe@example.lan') == 'admin_jdoe'
        assert session_identity('jdupont') == 'jdupont'

    def test_split_domain_login(self):
        from guacamole import split_domain_login
        assert split_domain_login('EXAMPLE\\admin_jdoe') == ('EXAMPLE', 'admin_jdoe')
        assert split_domain_login('admin_jdoe') == (None, 'admin_jdoe')
        # UPN : domaine porte par le username -> vider 'domain'
        assert split_domain_login('user@example.com') == ('', 'user@example.com')
        # Compte LOCAL '.\\user' : '.' -> NetBIOS de la machine cible
        assert split_domain_login('.\\admin_jdoe', 'pc-admin-01.example.lan') == ('pc-admin-01', 'admin_jdoe')
        # Local sans hostname exploitable (IP) -> garde '.'
        assert split_domain_login('.\\admin_jdoe', '10.10.1.5') == ('.', 'admin_jdoe')
        assert split_domain_login('.\\admin_jdoe', None) == ('.', 'admin_jdoe')

    def test_payload_local_account_uses_machine_netbios(self):
        # Login STOCKE '.\\user' (compte local) : '.' -> NetBIOS de la machine cible.
        from guacamole import build_launch_payload
        params = {'domain': 'EXAMPLE', 'username': '.\\admin_jdoe', 'hostname': 'pc-admin-01.example.lan'}
        p = build_launch_payload('jdupont', 'c', 'rdp', params, 'pw')
        inj = p['connections']['c']['parameters']
        assert inj['username'] == 'admin_jdoe'
        assert inj['domain'] == 'pc-admin-01'   # plus le domaine AD EXAMPLE

    def test_payload_upn_clears_domain(self):
        from guacamole import build_launch_payload
        params = {'domain': 'EXAMPLE', 'username': 'jdupont@example.com', 'hostname': 'h'}
        p = build_launch_payload('jdupont', 'c', 'rdp', params, 'pw')
        inj = p['connections']['c']['parameters']
        assert inj['username'] == 'jdupont@example.com'
        assert inj['domain'] == ''

    def test_payload_normalises_domain_login(self):
        # Login STOCKE 'DOMAINE\user' + connexion avec un 'domain' deja present : ne
        # doit PAS produire de double domaine (cause de l'auth RDP refusee).
        from guacamole import build_launch_payload
        params = {'domain': 'EXAMPLE', 'username': 'EXAMPLE\\admin_jdoe', 'hostname': 'h'}
        p = build_launch_payload('jdupont', 'c', 'rdp', params, 'pw')
        inj = p['connections']['c']['parameters']
        assert inj['username'] == 'admin_jdoe'
        assert inj['domain'] == 'EXAMPLE'

    def test_payload_plain_login_keeps_domain(self):
        from guacamole import build_launch_payload
        params = {'domain': 'EXAMPLE', 'username': 'admin_jdoe', 'hostname': 'h'}
        p = build_launch_payload('jdupont', 'c', 'rdp', params, 'pw')
        inj = p['connections']['c']['parameters']
        assert inj['username'] == 'admin_jdoe'
        assert inj['domain'] == 'EXAMPLE'

    def test_payload_stored_login_is_authoritative(self):
        # SECURITE (anti-usurpation) : build_launch_payload n'a AUCUN moyen d'injecter
        # une identite de lanceur -- il utilise uniquement le login STOCKE dans la
        # connexion et n'injecte que le mot de passe. RD Gateway incluse.
        from guacamole import build_launch_payload
        params = {'domain': 'EXAMPLE', 'username': 'mmartin', 'hostname': 'h',
                  'gateway-hostname': 'rds.example.com', 'gateway-username': 'mmartin'}
        p = build_launch_payload('mmartin', 'c', 'rdp', params, 'pw-mmartin')
        inj = p['connections']['c']['parameters']
        assert inj['username'] == 'mmartin'
        assert inj['gateway-username'] == 'mmartin'    # gateway = login stocke
        assert inj['domain'] == 'EXAMPLE'                # domaine stocke preserve
        assert inj['password'] == 'pw-mmartin'         # seul le mot de passe est injecte
        assert inj['gateway-password'] == 'pw-mmartin'

    def test_payload_no_password_launches_as_is(self):
        # Sans mot de passe -> on lance tel quel (le client RDP le demandera), on ne
        # bloque pas et on ne substitue AUCUN login.
        from guacamole import build_launch_payload
        params = {'username': 'mmartin', 'hostname': 'h'}
        p = build_launch_payload('mmartin', 'c', 'rdp', params, '')
        inj = p['connections']['c']['parameters']
        assert inj['username'] == 'mmartin'
        assert inj.get('password', '') == ''            # aucun mot de passe injecte

    def test_payload_ssh_injects_private_key_and_passphrase(self):
        from guacamole import build_launch_payload
        params = {'username': 'root', 'hostname': 'h'}
        p = build_launch_payload('user1', 'c', 'ssh', params, '',
                                  private_key='-----BEGIN OPENSSH PRIVATE KEY-----\nx\n-----END OPENSSH PRIVATE KEY-----',
                                  passphrase='secret')
        inj = p['connections']['c']['parameters']
        assert 'PRIVATE KEY' in inj['private-key']
        assert inj['passphrase'] == 'secret'
        assert inj.get('password', '') == ''

    def test_payload_ssh_no_passphrase_omits_field(self):
        from guacamole import build_launch_payload
        params = {'username': 'root', 'hostname': 'h'}
        p = build_launch_payload('user1', 'c', 'ssh', params, '', private_key='key-material')
        inj = p['connections']['c']['parameters']
        assert inj['private-key'] == 'key-material'
        assert 'passphrase' not in inj

    def test_payload_rdp_never_gets_ssh_key_material(self):
        # Garde protocole : une cle SSH ne doit JAMAIS fuiter dans un payload
        # dont le protocole n'est pas 'ssh', meme si un appelant la fournit
        # par erreur (ex. mauvais aiguillage de type de connexion).
        from guacamole import build_launch_payload
        params = {'username': 'mmartin', 'hostname': 'h'}
        p = build_launch_payload('mmartin', 'c', 'rdp', params, 'pw', private_key='key-material')
        inj = p['connections']['c']['parameters']
        assert 'private-key' not in inj
        assert 'passphrase' not in inj
        assert inj['password'] == 'pw'


class TestLaunch:
    def test_launch_no_credential(self, client):
        fake_cur = MagicMock()
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        with patch('routes.launch.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.launch.get_db_connection', return_value=fake_conn), \
             patch('routes.launch.user_can_read_connection', return_value=True), \
             patch('credential_store.resolve_for_launch', return_value=None):
            r = client.post('/api/sessions', json={'connection_id': 5, 'source': 'local'}, headers=USER)
        assert r.status_code == 400
        assert 'credential' in r.get_json()['error'].lower()

    def test_launch_ssh_key_credential_ok(self, client):
        """Compte auth_method=ssh_key (has_password=False, has_private_key=True) :
        ne doit PAS declencher le 409 credential_no_password reserve a l'absence
        totale de secret, et doit transmettre private_key/passphrase a
        build_launch_payload."""
        fake_cur = MagicMock()
        fake_cur.fetchone.return_value = {'connection_name': 'srv-ssh', 'protocol': 'ssh', 'parent_id': 42}
        fake_cur.fetchall.return_value = [{'parameter_name': 'hostname', 'parameter_value': 'h'},
                                           {'parameter_name': 'username', 'parameter_value': 'root'}]
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        cred = {'password': '', 'private_key': 'key-material', 'passphrase': 'pp',
                'auth_method': 'ssh_key', 'ad_login': 'root', 'expires_in_hours': 0,
                'is_valid': True, 'has_password': False, 'has_private_key': True,
                'account_id': 3, 'label': 'SSH lab'}
        with patch('routes.launch.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.launch.get_db_connection', return_value=fake_conn), \
             patch('routes.launch._connection_is_in_templates_subtree', return_value=False), \
             patch('routes.launch.user_can_read_connection', return_value=True), \
             patch('credential_store.resolve_for_launch', return_value=cred), \
             patch('routes.launch.build_launch_payload', return_value={}) as mock_build, \
             patch('routes.launch.generate_json_auth_token', return_value='tok'), \
             patch('routes.launch.http_requests.post') as mock_post:
            mock_post.return_value = MagicMock(status_code=200, json=lambda: {'authToken': 'at'})
            r = client.post('/api/sessions', json={'connection_id': 5, 'source': 'local'}, headers=USER)
        assert r.status_code == 200
        _, kwargs = mock_build.call_args
        assert kwargs['private_key'] == 'key-material'
        assert kwargs['passphrase'] == 'pp'
        assert kwargs['password'] == ''

    def test_launch_credential_no_secret_at_all(self, client):
        """Ni password ni private_key dans le coffre -> 409 explicite (pas
        d'injection silencieuse de secret vide), quelle que soit la methode."""
        fake_cur = MagicMock()
        fake_cur.fetchone.return_value = {'connection_name': 'srv-ssh', 'protocol': 'ssh', 'parent_id': 42}
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        cred = {'password': '', 'private_key': '', 'passphrase': '', 'auth_method': 'ssh_key',
                'ad_login': 'root', 'expires_in_hours': 0, 'is_valid': True,
                'has_password': False, 'has_private_key': False, 'account_id': 3, 'label': 'SSH lab'}
        with patch('routes.launch.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.launch.get_db_connection', return_value=fake_conn), \
             patch('routes.launch._connection_is_in_templates_subtree', return_value=False), \
             patch('routes.launch.user_can_read_connection', return_value=True), \
             patch('credential_store.resolve_for_launch', return_value=cred):
            r = client.post('/api/sessions', json={'connection_id': 5, 'source': 'local'}, headers=USER)
        assert r.status_code == 409
        assert r.get_json()['error'] == 'credential_no_password'
        assert 'cle SSH' in r.get_json()['message'] or 'cle ssh' in r.get_json()['message'].lower()

    def test_launch_denied_idor(self, client):
        fake_cur = MagicMock()
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        with patch('routes.launch.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.launch.get_db_connection', return_value=fake_conn), \
             patch('routes.launch.user_can_read_connection', return_value=False):
            r = client.post('/api/sessions', json={'connection_id': 5, 'source': 'local'}, headers=USER)
        assert r.status_code == 403


# ---------------------------------------------------------------------------
# /api/applications/guacamole-web/connections/<id>/recording — enregistrement de session (admin)
# ---------------------------------------------------------------------------
class TestRecording:
    def test_requires_admin(self, client):
        r = client.post('/api/applications/guacamole-web/connections/5/recording', json={}, headers=USER)
        assert r.status_code == 403

    def _mock(self, fetchone=None, fetchall=None):
        fake_cur = MagicMock()
        if fetchone is not None:
            fake_cur.fetchone.return_value = fetchone
        if fetchall is not None:
            fake_cur.fetchall.return_value = fetchall
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        return fake_cur, fake_conn

    def test_enable_graphical_with_keylog(self, client):
        fake_cur, fake_conn = self._mock(fetchone={'connection_name': 'PC'})
        with patch('routes.admin.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.admin.get_db_connection', return_value=fake_conn):
            r = client.post('/api/applications/guacamole-web/connections/5/recording?source=local',
                            json={'enabled': True, 'mode': 'graphical', 'include_keys': True},
                            headers=ADMIN)
        assert r.status_code == 200
        body = r.get_json()
        assert body['enabled'] is True and body['mode'] == 'graphical'
        assert body['include_keys'] is True

    def test_enable_typescript(self, client):
        fake_cur, fake_conn = self._mock(fetchone={'connection_name': 'srv'})
        with patch('routes.admin.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.admin.get_db_connection', return_value=fake_conn):
            r = client.post('/api/applications/guacamole-web/connections/5/recording?source=local',
                            json={'enabled': True, 'mode': 'typescript'}, headers=ADMIN)
        assert r.status_code == 200
        assert r.get_json()['mode'] == 'typescript'

    def test_disable(self, client):
        fake_cur, fake_conn = self._mock(fetchone={'connection_name': 'PC'})
        with patch('routes.admin.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.admin.get_db_connection', return_value=fake_conn):
            r = client.post('/api/applications/guacamole-web/connections/5/recording?source=local',
                            json={'enabled': False}, headers=ADMIN)
        assert r.status_code == 200
        assert r.get_json()['enabled'] is False

    def test_invalid_mode(self, client):
        fake_cur, fake_conn = self._mock(fetchone={'connection_name': 'PC'})
        with patch('routes.admin.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.admin.get_db_connection', return_value=fake_conn):
            r = client.post('/api/applications/guacamole-web/connections/5/recording?source=local',
                            json={'enabled': True, 'mode': 'bogus'}, headers=ADMIN)
        assert r.status_code == 400

    def test_get_state_active(self, client):
        rows = [
            {'parameter_name': 'recording-path', 'parameter_value': '${HISTORY_PATH}/${HISTORY_UUID}'},
            {'parameter_name': 'recording-include-keys', 'parameter_value': 'true'},
        ]
        fake_cur, fake_conn = self._mock(fetchall=rows)
        with patch('routes.admin.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.admin.get_db_connection', return_value=fake_conn):
            r = client.get('/api/applications/guacamole-web/connections/5/recording?source=local', headers=ADMIN)
        assert r.status_code == 200
        body = r.get_json()
        assert body['enabled'] is True and body['mode'] == 'graphical'
        assert body['include_keys'] is True

    def test_get_state_inactive(self, client):
        fake_cur, fake_conn = self._mock(fetchall=[])
        with patch('routes.admin.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.admin.get_db_connection', return_value=fake_conn):
            r = client.get('/api/applications/guacamole-web/connections/5/recording?source=local', headers=ADMIN)
        assert r.status_code == 200
        assert r.get_json()['enabled'] is False


# ---------------------------------------------------------------------------
# Policy manifest (GET /api/policy)
# ---------------------------------------------------------------------------

class TestPolicyManifest:
    def test_requires_auth(self, client):
        assert client.get('/api/policy').status_code == 401

    def test_requires_admin(self, client):
        # Authentifie mais non-admin -> 403
        assert client.get('/api/policy', headers=USER).status_code == 403

    def test_missing_manifest_returns_503(self, client):
        with patch('routes.policy.POLICY_MANIFEST_PATH', '/nonexistent/policy-manifest.json'):
            r = client.get('/api/policy', headers=ADMIN)
        assert r.status_code == 503

    def test_served_when_present(self, client, tmp_path):
        import json as _json
        manifest = {
            'schemaVersion': '1.0',
            'accessMatrix': {'guacamole': {'enforced': True, 'admin_groups': ['example-admin-portail']}},
            'arch': {'nodes': [], 'edges': [], 'services': []},
            'policies': [],
        }
        p = tmp_path / 'policy-manifest.json'
        p.write_text(_json.dumps(manifest), encoding='utf-8')
        with patch('routes.policy.POLICY_MANIFEST_PATH', str(p)):
            r = client.get('/api/policy', headers=ADMIN)
        assert r.status_code == 200
        data = r.get_json()
        assert data['schemaVersion'] == '1.0'
        assert data['accessMatrix']['guacamole']['enforced'] is True

    def test_corrupt_manifest_returns_500(self, client, tmp_path):
        p = tmp_path / 'policy-manifest.json'
        p.write_text('{ not valid json', encoding='utf-8')
        with patch('routes.policy.POLICY_MANIFEST_PATH', str(p)):
            r = client.get('/api/policy', headers=ADMIN)
        assert r.status_code == 500


# ---------------------------------------------------------------------------
# Sécurité templates : launch interdit (non-admin) + strip secrets
# ---------------------------------------------------------------------------

class TestTemplateSecurity:
    def _launch_template(self, client, headers, published=False):
        """Lance une connexion detectee comme template : verifie le clone-on-launch
        (copie perso -> lancement de la copie), IDENTIQUE pour admin et non-admin
        depuis 2026-08-13 (l'admin ne lance plus jamais le template brut : verifie
        qu'aucun template synchronise n'a de permission accordee -> 403 systematique
        avant, ou session RDP sans identifiant faute de login stocke)."""
        fake_cur = MagicMock()
        # 1ere SELECT (template brut) ; 2e SELECT apres clone (copie perso) ;
        # 3e SELECT (parametres de la copie).
        fake_cur.fetchone.side_effect = [
            {'connection_name': 'TPL-RDP', 'protocol': 'rdp', 'parent_id': 99},
            {'connection_name': 'TPL-RDP', 'protocol': 'rdp', 'parent_id': 42},
        ]
        fake_cur.fetchall.return_value = [{'parameter_name': 'hostname', 'parameter_value': 'h'}]
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        cred = {'password': 'pw', 'ad_login': 'u', 'expires_in_hours': 0, 'is_valid': True,
                'has_password': True}
        with patch('routes.launch.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.launch.get_db_connection', return_value=fake_conn), \
             patch('routes.launch._connection_is_in_templates_subtree', return_value=True), \
             patch('routes.launch._perform_clone', return_value=(77, 'TPL-RDP', True, 'rdp')) as mock_clone, \
             patch('routes.launch.store.get_default_decrypted', return_value=(None, None)), \
             patch('routes.launch.store.create_ownership'), \
             patch('routes.launch.user_can_read_connection', return_value=True), \
             patch('routes.launch.is_published_connection', return_value=published), \
             patch('credential_store.resolve_for_launch', return_value=cred), \
             patch('routes.launch.generate_json_auth_token', return_value='tok') as mock_tok, \
             patch('routes.launch.http_requests.post') as mock_post:
            mock_post.return_value = MagicMock(status_code=200, json=lambda: {'authToken': 'at'})
            r = client.post('/api/sessions', json={'connection_id': 5, 'source': 'local'}, headers=headers)
        self.payload = mock_tok.call_args[0][0] if mock_tok.called else None
        return r, mock_clone

    def test_published_app_launches_with_launcher_login(self, client):
        """Application publiee (aucun login stocke) : le lanceur se connecte avec
        le login de SON credential."""
        r, _ = self._launch_template(client, USER, published=True)
        assert r.status_code == 200
        params = self.payload['connections']['TPL-RDP']['parameters']
        assert params['username'] == 'u' and params['password'] == 'pw'

    def test_unpublished_connection_gets_no_login(self, client):
        """Hors publication, comportement inchange : aucun login injecte."""
        r, _ = self._launch_template(client, USER)
        assert 'username' not in self.payload['connections']['TPL-RDP']['parameters']

    def test_launch_template_clones_for_non_admin(self, client):
        """Non-admin : le template se clone (copie perso) puis se lance -> 200."""
        r, mock_clone = self._launch_template(client, USER)
        assert r.status_code == 200
        mock_clone.assert_called_once()
        assert mock_clone.call_args[0][1] == 5  # template_id d'origine

    def test_launch_template_clones_for_admin_too(self, client):
        """Admin : MEME comportement que non-admin depuis 2026-08-13 (fix connexion
        227/223 : l'admin ne lancait plus jamais un template synchronise faute de
        toute permission accordee sur le brut -> 403 systematique)."""
        r, mock_clone = self._launch_template(client, ADMIN)
        assert r.status_code == 200
        mock_clone.assert_called_once()

    def test_strip_template_secrets_deletes(self):
        from guacamole import strip_template_secrets
        cur = MagicMock()
        cur.fetchone.return_value = {'connection_group_id': 7}  # groupe Templates trouvé
        cur.rowcount = 3
        n = strip_template_secrets(cur)
        assert n == 3
        assert any('DELETE' in str(c.args[0]).upper() for c in cur.execute.call_args_list)

    def test_strip_template_secrets_no_group(self):
        from guacamole import strip_template_secrets
        cur = MagicMock()
        cur.fetchone.return_value = None  # pas de groupe Templates -> rien à faire
        assert strip_template_secrets(cur) == 0


# ---------------------------------------------------------------------------
# Clone : validation des entrées name/hostname (court-circuit avant DB)
# ---------------------------------------------------------------------------

class TestCloneInput:
    def test_recopy_keeps_existing_copy_parameters(self):
        # Une copie deja presente est renvoyee telle quelle : ses parametres,
        # regles apres la copie (adresse, domaine, login), ne sont pas ecrases.
        from routes.connections import _perform_clone
        cur = MagicMock()
        cur.fetchone.side_effect = [
            {'connection_id': 561, 'connection_name': 'Modele', 'protocol': 'rdp',
             'parent_id': 3, 'max_connections': None, 'max_connections_per_user': None},
            {'connection_id': 601},
        ]
        with patch('routes.connections._find_or_create_user_group', return_value=10), \
             patch('routes.connections._grant_group_read_permission'), \
             patch('routes.connections.provision_drive', return_value=(True, '')), \
             patch('routes.connections._find_templates_group_id', return_value=2), \
             patch('routes.connections.template_subpath', return_value=[]), \
             patch('routes.connections.ensure_subfolders', return_value=10), \
             patch('routes.connections._grant_read_permission') as m_grant, \
             patch('routes.connections._resolved_clone_params') as m_params:
            cid, _name, created, _proto = _perform_clone(cur, 561, 'presta', verbatim_name=True)
        assert (cid, created) == (601, False)
        m_params.assert_not_called()
        m_grant.assert_called_once_with(cur, 'presta', 601)
        sql = ' '.join(str(c.args[0]) for c in cur.execute.call_args_list)
        assert 'DELETE FROM guacamole_connection_parameter' not in sql
        assert 'INSERT INTO guacamole_connection_parameter' not in sql

    def test_clone_requires_template_id(self, client):
        # ni path ni body -> 400
        r = client.post('/api/applications/guacamole-web/connections/clone', json={}, headers=USER)
        assert r.status_code == 400

    def test_clone_rejects_bad_name(self, client):
        # nom avec saut de ligne -> 400 (avant tout accès DB)
        r = client.post('/api/applications/guacamole-web/connections/clone',
                        json={'template_id': 1, 'name': 'bad\nname'}, headers=USER)
        assert r.status_code == 400

    def test_clone_admin_rejects_bad_hostname(self, client):
        # hostname avec espace (admin) -> 400 (avant tout accès DB)
        r = client.post('/api/applications/guacamole-web/connections/clone',
                        json={'template_id': 1, 'hostname': 'bad host'}, headers=ADMIN)
        assert r.status_code == 400


# ---------------------------------------------------------------------------
# CRUD connexions (cat A) : GET détail / POST création / PUT maj
# ---------------------------------------------------------------------------

class TestConnectionsCRUD:
    def test_create_requires_admin(self, client):
        r = client.post('/api/applications/guacamole-web/connections',
                        json={'name': 'X', 'protocol': 'rdp'}, headers=USER)
        assert r.status_code == 403

    def test_create_admin_rejects_bad_protocol(self, client):
        r = client.post('/api/applications/guacamole-web/connections',
                        json={'name': 'Test', 'protocol': 'ftp'}, headers=ADMIN)
        assert r.status_code == 400

    def test_create_admin_rejects_empty_name(self, client):
        r = client.post('/api/applications/guacamole-web/connections',
                        json={'name': '  ', 'protocol': 'rdp'}, headers=ADMIN)
        assert r.status_code == 400

    def test_update_requires_params(self, client):
        r = client.put('/api/applications/guacamole-web/connections/5', json={}, headers=ADMIN)
        assert r.status_code == 400

    def test_update_rejects_secret_param(self, client):
        r = client.put('/api/applications/guacamole-web/connections/5',
                       json={'parameters': {'password': 'x'}}, headers=ADMIN)
        assert r.status_code == 400

    def test_update_nonadmin_without_read_permission_forbidden(self, client):
        fake_cur = MagicMock()
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        with patch('routes.connections.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.connections.get_db_connection', return_value=fake_conn), \
             patch('routes.connections.user_can_read_connection', return_value=False):
            r = client.put('/api/applications/guacamole-web/connections/5',
                           json={'parameters': {'width': '1024'}}, headers=USER)
        assert r.status_code == 403
        fake_conn.commit.assert_not_called()

    def _owner_update(self, client, params):
        fake_cur = MagicMock()
        fake_cur.fetchall.return_value = [{'parameter_name': 'hostname', 'parameter_value': 'h1'},
                                          {'parameter_name': 'port', 'parameter_value': '3389'}]
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        with patch('routes.connections.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.connections.get_db_connection', return_value=fake_conn), \
             patch('routes.connections.user_can_read_connection', return_value=True), \
             patch('routes.connections.delete_connection_params') as mock_del, \
             patch('routes.connections.set_connection_params') as mock_set:
            r = client.put('/api/applications/guacamole-web/connections/5',
                           json={'parameters': params}, headers=USER)
        self.mock_del = mock_del
        return r, mock_set, fake_conn

    def test_update_owner_clears_cosmetic_param(self, client):
        # Valeur vide = parametre retire, pas ecrit a vide.
        r, mock_set, _ = self._owner_update(client, {'drive-name': '', 'width': '1024'})
        assert r.status_code == 200
        assert mock_set.call_args[0][2] == {'width': '1024'}
        self.mock_del.assert_called_once_with(ANY, 5, ['drive-name'])

    def test_update_owner_cannot_change_targeting(self, client):
        # param de ciblage (hostname) MODIFIE -> réservé admin -> 403, rien écrit
        r, mock_set, conn = self._owner_update(client, {'hostname': 'autre-hote', 'width': '1024'})
        assert r.status_code == 403 and 'hostname' in r.get_json()['error']
        mock_set.assert_not_called()
        conn.commit.assert_not_called()

    def test_update_owner_unchanged_targeting_is_ignored(self, client):
        # L'écran renvoie tous les champs : hostname/port INCHANGÉS ne bloquent pas,
        # seuls les champs cosmétiques sont écrits.
        r, mock_set, _ = self._owner_update(client, {'hostname': 'h1', 'port': '3389', 'width': '1024'})
        assert r.status_code == 200
        assert mock_set.call_args[0][2] == {'width': '1024'}

    def test_get_detail_nonadmin_with_read(self, client):
        # Regression : le GET d'un non-admin ne doit pas passer par le controle
        # des champs du PUT (500 a l'ouverture de l'ecran d'edition).
        fake_cur = MagicMock()
        fake_cur.fetchone.return_value = {'connection_name': 'c', 'protocol': 'rdp', 'parent_id': 1}
        fake_cur.fetchall.return_value = [{'parameter_name': 'hostname', 'parameter_value': 'h1'}]
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        with patch('routes.connections.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.connections.get_db_connection', return_value=fake_conn), \
             patch('routes.connections.user_can_read_connection', return_value=True), \
             patch('routes.connections._find_templates_group_id', return_value=None), \
             patch('routes.connections._templates_subtree_gids', return_value=set()):
            r = client.get('/api/applications/guacamole-web/connections/5?source=local', headers=USER)
        assert r.status_code == 200
        body = r.get_json()
        assert body['parameters']['hostname'] == 'h1'
        assert body['edit_scope'] == 'session'
        assert 'hostname' not in body['editable_params'] and 'width' in body['editable_params']

    def test_get_detail_refused_without_read(self, client):
        fake_cur = MagicMock()
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        with patch('routes.connections.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.connections.get_db_connection', return_value=fake_conn), \
             patch('routes.connections.user_can_read_connection', return_value=False):
            r = client.get('/api/applications/guacamole-web/connections/5?source=local', headers=USER)
        assert r.status_code == 403

    def test_update_username_autobinds_for_admin_too(self, client):
        # Regression (22/09/2026) : le premier correctif ne visait QUE le
        # chemin non-admin (ou vivait la validation login existante) -- un
        # admin editant SA PROPRE connexion (jdupont, admin=True, conn 579)
        # passait entierement a cote du bloc, binding jamais pose. L'auto-bind
        # doit s'appliquer aussi pour un admin, toujours dans SON PROPRE coffre.
        fake_cur = MagicMock()
        fake_cur.fetchall.return_value = []
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        accounts = [{'id': 33, 'label': 'Root linux', 'login': 'root'}]
        with patch('routes.connections.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.connections.get_db_connection', return_value=fake_conn), \
             patch('credential_store.list_accounts', return_value=accounts), \
             patch('routes.connections.store.set_binding', return_value=True) as m_bind:
            r = client.put('/api/applications/guacamole-web/connections/579?source=local',
                           json={'parameters': {'username': 'root'}}, headers=ADMIN)
        assert r.status_code == 200
        m_bind.assert_called_once_with('admin.sys', 'local', 579, 33)

    def test_update_username_autobinds_unambiguous_account(self, client):
        # Regression (21/09/2026) : un 'username' valide contre le coffre (login
        # d'un compte possede) doit ETRE UTILISE au lancement -- avant ce fix, il
        # etait seulement valide, jamais lie, et le lancement retombait sur le
        # mot de passe du compte par defaut avec CE username -> auth refusee.
        fake_cur = MagicMock()
        fake_cur.fetchall.return_value = []  # aucun username actuel stocke
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        accounts = [{'id': 33, 'label': 'Root linux', 'login': 'root'}]
        with patch('routes.connections.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.connections.get_db_connection', return_value=fake_conn), \
             patch('routes.connections.user_can_read_connection', return_value=True), \
             patch('credential_store.list_accounts', return_value=accounts), \
             patch('routes.connections.store.set_binding', return_value=True) as m_bind:
            r = client.put('/api/applications/guacamole-web/connections/579?source=local',
                           json={'parameters': {'username': 'root'}}, headers=USER)
        assert r.status_code == 200
        m_bind.assert_called_once_with('jean.dupont', 'local', 579, 33)

    def test_update_username_ambiguous_login_does_not_autobind(self, client):
        # Deux comptes possedes partagent le meme login -> on ne devine pas
        # lequel lier, l'etat reste "valide mais pas lie" (comportement
        # precedent, preserve dans ce cas precis).
        fake_cur = MagicMock()
        fake_cur.fetchall.return_value = []
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        accounts = [{'id': 7, 'label': 'connection-50', 'login': 'jdupont'},
                    {'id': 2, 'label': 'AD principal', 'login': 'jdupont'}]
        with patch('routes.connections.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.connections.get_db_connection', return_value=fake_conn), \
             patch('routes.connections.user_can_read_connection', return_value=True), \
             patch('credential_store.list_accounts', return_value=accounts), \
             patch('routes.connections.store.set_binding', return_value=True) as m_bind:
            r = client.put('/api/applications/guacamole-web/connections/579?source=local',
                           json={'parameters': {'username': 'jdupont'}}, headers=USER)
        assert r.status_code == 200
        m_bind.assert_not_called()

    def test_update_username_unchanged_does_not_rebind(self, client):
        # Re-poster la MEME valeur (deja stockee) ne doit pas re-declencher un
        # set_binding a chaque sauvegarde.
        fake_cur = MagicMock()
        fake_cur.fetchall.return_value = [{'parameter_name': 'username', 'parameter_value': 'root'}]
        fake_conn = MagicMock()
        fake_conn.cursor.return_value = fake_cur
        accounts = [{'id': 33, 'label': 'Root linux', 'login': 'root'}]
        with patch('routes.connections.find_db_for_connection', return_value=(None, 'local')), \
             patch('routes.connections.get_db_connection', return_value=fake_conn), \
             patch('routes.connections.user_can_read_connection', return_value=True), \
             patch('credential_store.list_accounts', return_value=accounts), \
             patch('routes.connections.store.set_binding', return_value=True) as m_bind:
            r = client.put('/api/applications/guacamole-web/connections/579?source=local',
                           json={'parameters': {'username': 'root'}}, headers=USER)
        assert r.status_code == 200
        m_bind.assert_not_called()


# ---------------------------------------------------------------------------
# PolicyEngine — proposition de modification (write path, sans apply)
# ---------------------------------------------------------------------------

class TestPolicyProposal:
    def test_requires_admin(self, client):
        r = client.post('/api/policy', json={'accessMatrix': {}}, headers=USER)
        assert r.status_code == 403

    def test_rejects_non_object_matrix(self, client):
        r = client.post('/api/policy', json={'accessMatrix': []}, headers=ADMIN)
        assert r.status_code == 400

    def test_rejects_bad_group_name(self, client):
        r = client.post('/api/policy',
                        json={'accessMatrix': {'guacamole': {'admin_groups': ['bad group!']}}},
                        headers=ADMIN)
        assert r.status_code == 400

    def test_503_when_manifest_missing(self, client):
        with patch('routes.policy.POLICY_MANIFEST_PATH', '/nonexistent/m.json'):
            r = client.post('/api/policy',
                            json={'accessMatrix': {'guacamole': {'enforced': True,
                                                                 'admin_groups': ['example-admin-portail']}}},
                            headers=ADMIN)
        assert r.status_code == 503

    def test_proposal_returns_diff_and_yaml(self, client, tmp_path):
        import json as _json
        manifest = {'accessMatrix': {'guacamole': {
            'enforced': True, 'user_groups': ['example-user-guacamole'],
            'admin_groups': ['example-admin-portail']}}}
        p = tmp_path / 'm.json'
        p.write_text(_json.dumps(manifest), encoding='utf-8')
        proposed = {'guacamole': {
            'enforced': True, 'user_groups': ['example-user-guacamole', 'example-user-extra'],
            'admin_groups': ['example-admin-portail']}}
        with patch('routes.policy.POLICY_MANIFEST_PATH', str(p)):
            r = client.post('/api/policy', json={'accessMatrix': proposed}, headers=ADMIN)
        assert r.status_code == 200
        d = r.get_json()
        assert d['applied'] is False
        assert d['changeCount'] == 1
        assert d['changes'][0]['type'] == 'changed'
        assert 'sportal_access_matrix:' in d['inventoryYaml']


class TestAuthMode:
    def test_kerberos_default(self):
        import rdweb
        with patch.object(rdweb, 'RDWEB_REALM_DNS', 'example.lan'), \
             patch.object(rdweb, 'RDWEB_DOMAIN', 'EXAMPLE'):
            p = rdweb.guac_auth_params('kerberos', 'mmartin')
            assert p['username'] == 'mmartin@example.lan'   # UPN
            assert p['security'] == 'nla'
            assert p['domain'] == ''                        # UPN porte le domaine
            gw = rdweb.guac_auth_params('kerberos', 'mmartin', gateway=True)
            assert gw['gateway-username'] == 'mmartin@example.lan'
            assert 'security' not in gw

    def test_ntlm_downgrade(self):
        import rdweb
        with patch.object(rdweb, 'RDWEB_REALM_DNS', 'example.lan'), \
             patch.object(rdweb, 'RDWEB_DOMAIN', 'EXAMPLE'):
            # login fourni en UPN -> retombe sur le login nu + rdp force
            p = rdweb.guac_auth_params('ntlm', 'mmartin@example.lan')
            assert p['username'] == 'mmartin'
            assert p['security'] == 'rdp'                   # rdp FORCE pour NTLM
            assert p['domain'] == 'EXAMPLE'                  # NetBIOS

    def test_bare_login_extraction(self):
        import rdweb
        assert rdweb.bare_login('EXAMPLE\\mmartin') == 'mmartin'
        assert rdweb.bare_login('mmartin@example.lan') == 'mmartin'
        assert rdweb.bare_login('mmartin') == 'mmartin'


# ---------------------------------------------------------------------------
# Routes absorbees de portal-api (routes/portal_apps.py)
# ---------------------------------------------------------------------------

class TestPortailUi:
    def test_config_shape(self, client, tmp_path):
        import json as _json
        f = tmp_path / 'policy-manifest.json'
        f.write_text(_json.dumps({'arch': {'catalogue': []}}), encoding='utf-8')
        with patch('config.POLICY_MANIFEST_PATH', str(f)):
            r = client.get('/api/applications/portail-ui/config', headers=USER)
        assert r.status_code == 200
        d = r.get_json()
        assert set(d.keys()) == {'domain', 'groups', 'applications', 'viewAudiences',
                                 'roles', 'capabilities'}
        assert d['roles'] == [] and d['capabilities'] == []
        assert d['groups'] == {
            'superAdmin': 'example-admin-portail',
            'users': 'example-user-portail',
            'correspondants': 'example-correspondants-portail',
        }
        # Utilisateur sans groupe : aucune audience à lui montrer.
        assert d['viewAudiences'] == []

    def test_capabilities_requires_admin(self, client):
        r = client.get('/api/applications/portail-ui/capabilities', headers=USER)
        assert r.status_code == 403

    def test_capabilities_from_env(self, client, monkeypatch):
        monkeypatch.setenv('DEPLOY_FOO', 'true')
        monkeypatch.setenv('FOO_HOSTNAME', 'foo.example.com')
        monkeypatch.setenv('FOO_OIDC_CLIENT_SECRET', 'hidden')  # secret -> jamais expose
        monkeypatch.setenv('BAR_HOSTNAME', 'bar.example.com')   # pas de DEPLOY_BAR -> ignore
        r = client.get('/api/applications/portail-ui/capabilities', headers=ADMIN)
        assert r.status_code == 200
        d = r.get_json()
        assert d['generatedFrom'] == 'env'
        assert d['apps']['foo']['deployed'] is True
        assert d['apps']['foo']['hostname'] == 'foo.example.com'
        assert 'oidcClientSecret' not in d['apps']['foo']
        assert 'bar' not in d['apps']

    def test_dns_check_validation(self, client):
        r = client.get('/api/applications/portail-ui/dns-check', headers=USER)
        assert r.status_code == 400
        assert r.get_json() == {'error': 'hostname requis'}
        r = client.get('/api/applications/portail-ui/dns-check?hostname=bad host',
                       headers=USER)
        assert r.status_code == 400
        assert r.get_json() == {'error': 'hostname invalide'}


class TestApplicationState:
    def _api_v2_response(self, agents):
        resp = MagicMock()
        resp.ok = True
        resp.json.return_value = {'data': {'agents': agents}}
        return resp

    def test_state_requires_admin(self, client):
        r = client.get('/api/applications/guacamole/state', headers=USER)
        assert r.status_code == 403

    def test_state_projection_and_key_omission(self, client):
        agents = {'guacamole': {'reachable': True, 'metrics': {'containerList': [
            {'name': 'z-web', 'status': 'running', 'image': 'img', 'tag': 'v1'},
            {'name': 'a-db', 'status': 'running', 'health': 'healthy',
             'image': 'pg', 'tag': '15', 'conformance': 'ok', 'extra': 'dropped'},
        ]}}}
        with patch('routes.portal_apps.http_requests.get',
                   return_value=self._api_v2_response(agents)) as m:
            r = client.get('/api/applications/guacamole/state', headers=ADMIN)
        assert r.status_code == 200
        containers = r.get_json()
        # tri par nom + projection stricte (cle absente OMISE, comme le Node)
        assert [c['name'] for c in containers] == ['a-db', 'z-web']
        assert 'health' not in containers[1]
        assert 'extra' not in containers[0]
        # headers d'identite transmis a api-v2
        assert m.call_args.kwargs['headers']['X-Forwarded-User'] == 'admin.sys'

    def test_state_agent_unreachable_503(self, client):
        agents = {'guacamole': {'reachable': False}}
        with patch('routes.portal_apps.http_requests.get',
                   return_value=self._api_v2_response(agents)):
            r = client.get('/api/applications/guacamole/state', headers=ADMIN)
        assert r.status_code == 503
        assert r.get_json() == {'error': 'agent guacamole injoignable', 'code': 'agent_unreachable'}

    def test_state_upstream_error_502(self, client):
        resp = MagicMock()
        resp.ok = False
        resp.status_code = 500
        with patch('routes.portal_apps.http_requests.get', return_value=resp):
            r = client.get('/api/applications/guacamole/state', headers=ADMIN)
        assert r.status_code == 502
        assert r.get_json() == {'error': 'api-v2 a repondu 500', 'code': 'upstream_error'}

    def test_state_upstream_unreachable_502(self, client):
        with patch('routes.portal_apps.http_requests.get', side_effect=OSError('boom')):
            r = client.get('/api/applications/guacamole/state', headers=ADMIN)
        assert r.status_code == 502
        assert r.get_json() == {'error': 'api-v2 injoignable', 'code': 'upstream_unreachable'}

    def test_state_invalid_id_400(self, client):
        r = client.get('/api/applications/bad%20id/state', headers=ADMIN)
        assert r.status_code == 400
        assert r.get_json() == {'error': 'Identifiant d application invalide'}


class TestHaproxyConfigParse:
    SAMPLE_CFG = (
        "global\n    daemon\n"
        "frontend ft_https\n"
        "    acl host_guacamole hdr(host) -i guacamole.example.com\n"
        "    acl host_vault hdr(host) -i vault.example.com\n"
        "    acl is_oidc_native hdr(host) -i vault.example.com\n"
        "    acl guacamole_authorized var(req.auth_response_header.x_auth_request_groups) -m reg (^|,)[[:space:]]*example\\-user\\-guacamole[[:space:]]*(,|$)\n"
        "    acl guacamole_authorized var(req.auth_response_header.x_auth_request_groups) -m reg (^|,)[[:space:]]*example\\-team\\.a[[:space:]]*(,|$)\n"
        "    http-request deny deny_status 403 if host_guacamole !guacamole_authorized\n"
        "    use_backend bk_guacamole if host_guacamole\n"
        "    use_backend bk_vault if host_vault\n"
        "backend bk_guacamole\n"
        "    server guac guacamole-web:8080\n"
        "backend bk_vault\n"
        "    server vault vaultwarden:80\n"
    )

    def test_requires_admin(self, client):
        r = client.get('/api/applications/haproxy/config', headers=USER)
        assert r.status_code == 403

    def test_missing_cfg_500(self, client):
        with patch('routes.portal_apps.HAPROXY_CFG_PATH', '/nonexistent/haproxy.cfg'):
            r = client.get('/api/applications/haproxy/config', headers=ADMIN)
        assert r.status_code == 500
        assert r.get_json()['error'] == 'Lecture haproxy.cfg impossible'
        assert 'detail' in r.get_json()

    def test_parse_matrix(self, client, tmp_path):
        p = tmp_path / 'haproxy.cfg'
        p.write_text(self.SAMPLE_CFG, encoding='utf-8')
        with patch('routes.portal_apps.HAPROXY_CFG_PATH', str(p)):
            r = client.get('/api/applications/haproxy/config', headers=ADMIN)
        assert r.status_code == 200
        d = r.get_json()
        rows = {row['service']: row for row in d['rows']}
        assert rows['guacamole']['enforcement'] == 'oauth2-proxy + groupes'
        assert rows['guacamole']['groups'] == ['example-user-guacamole', 'example-team.a']
        assert rows['guacamole']['backend'] == 'bk_guacamole'
        assert rows['vault']['enforcement'] == 'OIDC natif (bypass)'
        assert rows['vault']['groups'] == ["Gere par l'app"]
        assert d['summary']['services_count'] == 2
        assert d['summary']['backends_count'] == 2
        assert d['summary']['backends_total_servers'] == 2
        assert d['summary']['oidc_native_count'] == 1
        assert d['summary']['group_gated_count'] == 1
        assert d['summary']['unique_groups'] == ['example-team.a', 'example-user-guacamole']
        assert d['backends']['bk_vault'] == [{'name': 'vault', 'target': 'vaultwarden:80'}]
        assert d['cfg'] == self.SAMPLE_CFG
        assert d['parsedAt'].endswith('Z')

    def test_unique_groups_accepts_any_naming_convention(self, client, tmp_path):
        p = tmp_path / 'haproxy.cfg'
        p.write_text(self.SAMPLE_CFG.replace('example\\-user\\-guacamole', 'Bastion Users'), encoding='utf-8')
        with patch('routes.portal_apps.HAPROXY_CFG_PATH', str(p)):
            r = client.get('/api/applications/haproxy/config', headers=ADMIN)
        assert r.get_json()['summary']['unique_groups'] == ['Bastion Users', 'example-team.a']

    def test_parse_matrix_accepts_legacy_sub_during_rollout(self, client, tmp_path):
        cfg = self.SAMPLE_CFG.replace(
            "acl guacamole_authorized var(req.auth_response_header.x_auth_request_groups) -m reg (^|,)[[:space:]]*example\\-user\\-guacamole[[:space:]]*(,|$)",
            "acl guacamole_authorized var(txn.groups) -m sub example-user-guacamole",
        ).replace(
            "    acl guacamole_authorized var(req.auth_response_header.x_auth_request_groups) -m reg (^|,)[[:space:]]*example\\-team\\.a[[:space:]]*(,|$)\n",
            "",
        )
        p = tmp_path / 'haproxy.cfg'
        p.write_text(cfg, encoding='utf-8')
        with patch('routes.portal_apps.HAPROXY_CFG_PATH', str(p)):
            r = client.get('/api/applications/haproxy/config', headers=ADMIN)
        assert r.status_code == 200
        rows = {row['service']: row for row in r.get_json()['rows']}
        assert rows['guacamole']['groups'] == ['example-user-guacamole']


# ---------------------------------------------------------------------------
# bastion self-launch : liste blanche saisie (admin/correspondant, plafonnee)
# ---------------------------------------------------------------------------

class TestBastionSelfLaunchDomaines:
    CORR = {'X-Forwarded-User': 'corr.un', 'X-Forwarded-Groups': 'example-correspondants-portail'}

    @pytest.fixture(autouse=True)
    def _cfg(self):
        import routes.bastion as b
        with patch.object(b, 'BASTION_SELFSERVICE_ENABLED', True), \
             patch.object(b, 'BASTION_GUAC_TOKEN_URL', 'http://x'), \
             patch.object(b, 'BASTION_GUAC_PUBLIC_URL', 'http://x'), \
             patch.object(b, 'BASTION_SELFSERVICE_URL', 'http://intranet.example.lan'), \
             patch.object(b, 'BASTION_SELFSERVICE_CUSTOM_DOMAINS', '["example.com","example.lan"]'), \
             patch.object(b, 'BASTION_SELFSERVICE_ALLOWED_DOMAINS', '["example.lan"]'):
            yield

    def test_utilisateur_simple_refuse(self, client):
        r = client.post('/api/applications/bastion/self-launch', headers=USER,
                        json={'allowedDomains': ['example.com']})
        assert r.status_code == 403

    def test_domaine_hors_plafond(self, client):
        r = client.post('/api/applications/bastion/self-launch', headers=self.CORR,
                        json={'allowedDomains': ['autre-domaine.org']})
        assert r.status_code == 400
        assert r.get_json()['code'] == 'domain_not_allowed'

    def test_suffixe_trompeur_refuse(self, client):
        r = client.post('/api/applications/bastion/self-launch', headers=self.CORR,
                        json={'allowedDomains': ['evilexample.com']})
        assert r.status_code == 400

    def test_url_hors_liste_saisie(self, client):
        r = client.post('/api/applications/bastion/self-launch', headers=self.CORR,
                        json={'url': 'https://a.example.lan/', 'allowedDomains': ['*.example.com']})
        assert r.status_code == 400
        assert r.get_json()['code'] == 'target_not_allowed'


class TestGrafanaDashboards:
    def test_admin_only_and_content(self, client, tmp_path):
        import json as _json
        p = tmp_path / 'policy-manifest.json'
        p.write_text(_json.dumps({'grafanaDashboards': [{'id': 'a', 'title': 'A', 'url': 'https://g/d/a'}]}), encoding='utf-8')
        with patch('routes.policy.POLICY_MANIFEST_PATH', str(p)):
            assert client.get('/api/policy/grafana-dashboards', headers=USER).status_code == 403
            r = client.get('/api/policy/grafana-dashboards', headers=ADMIN)
        assert r.status_code == 200 and r.get_json()['dashboards'][0]['id'] == 'a'

    def test_missing_manifest_is_503(self, client):
        with patch('routes.policy.POLICY_MANIFEST_PATH', '/nonexistent/m.json'):
            assert client.get('/api/policy/grafana-dashboards', headers=ADMIN).status_code == 503


def test_published_connection_ids_batch():
    # Une requete pour toute la liste ; liste vide = aucune requete.
    from db import published_connection_ids
    cur = MagicMock()
    assert published_connection_ids(cur, []) == set()
    cur.execute.assert_not_called()
    cur.fetchall.return_value = [{'connection_id': 600}]
    assert published_connection_ids(cur, [600, 601]) == {600}
    sql, args = cur.execute.call_args[0]
    assert 'ANY(%s)' in sql and args[0] == [600, 601]
