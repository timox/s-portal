"""Rôles à périmètre : capacités et règle de visibilité (roles.py).

Rôles de test (pytest.ini, PORTAL_ROLES) : `correspondants` sans périmètre,
`role-a` limité à GG-POP-A et GG-ROLE-A, sans logs.read ni fleet.view.
"""

from unittest import mock

import pytest

import roles

ADMIN = ['GG-ADMIN-PORTAIL']
CORR = ['GG-CORRESPONDANTS-PORTAIL']
ROLE_A = ['GG-ROLE-A']
USER = ['GG-USER-PORTAIL']


class TestCatalogue:
    def test_reserved_groups_derived_from_scopes(self):
        assert roles.RESERVED_GROUPS == {'GG-POP-A', 'GG-ROLE-A'}

    def test_unknown_capability_is_a_programming_error(self):
        with pytest.raises(ValueError):
            roles.has_capability('logs.reed', CORR)

    @pytest.mark.parametrize('raw', ['', '{}', '[{"id":"x","group":"G","capabilities":["nope"]}]'])
    def test_invalid_portal_roles_fails_at_load(self, raw):
        with pytest.raises((RuntimeError, ValueError)):
            roles._load_roles(raw)


class TestCapabilities:
    def test_admin_has_everything(self):
        assert roles.has_capability('fleet.view', ADMIN)

    def test_correspondant_keeps_logs_and_fleet(self):
        assert roles.has_capability('logs.read', CORR)
        assert roles.has_capability('fleet.view', CORR)

    def test_scoped_role_has_no_logs_nor_fleet(self):
        assert roles.has_capability('sessions.view', ROLE_A)
        assert not roles.has_capability('logs.read', ROLE_A)
        assert not roles.has_capability('fleet.view', ROLE_A)

    def test_plain_user_has_nothing(self):
        assert not roles.has_capability('users.search', USER)

    def test_role_capability_has_no_admin_bypass(self):
        assert not roles.role_has_capability('anomaly.declare', ADMIN)
        assert roles.role_has_capability('anomaly.declare', CORR)


class TestVisibility:
    @pytest.mark.parametrize('target,expected', [
        (['GG-USER-PORTAIL'], True),
        (['GG-USER-PORTAIL', 'GG-POP-A'], False),   # réservé, même avec GG-USER-PORTAIL
        (['GG-ROLE-A'], False),
    ])
    def test_ordinary_role(self, target, expected):
        assert roles.target_visible(target, CORR) is expected

    @pytest.mark.parametrize('target,expected', [
        (['GG-USER-PORTAIL', 'GG-POP-A'], True),
        (['GG-ROLE-A'], True),
        (['GG-USER-PORTAIL'], False),
        ([], False),
    ])
    def test_scoped_role(self, target, expected):
        assert roles.target_visible(target, ROLE_A) is expected

    def test_admin_sees_reserved(self):
        assert roles.target_visible(['GG-POP-A'], ADMIN)

    def test_user_without_role_sees_nobody(self):
        assert not roles.target_visible(['GG-USER-PORTAIL'], USER)

    def test_two_roles_union(self):
        both = CORR + ROLE_A
        assert roles.target_visible(['GG-USER-PORTAIL'], both)
        assert roles.target_visible(['GG-POP-A'], both)

    def test_groups(self):
        assert roles.visible_groups_filter(['GG-USER-PORTAIL', 'GG-POP-A'], CORR) == ['GG-USER-PORTAIL']
        assert roles.visible_groups_filter(['GG-USER-PORTAIL', 'GG-POP-A'], ROLE_A) == ['GG-POP-A']


class TestInScope:
    def test_admin_without_keycloak_call(self):
        with mock.patch.object(roles, 'resolve_user') as r:
            assert roles.in_scope('qui', ADMIN)
            r.assert_not_called()

    def test_unknown_target_refused(self):
        with mock.patch.object(roles, 'resolve_user', return_value=None):
            assert not roles.in_scope('fantome', CORR)

    def test_reserved_target_refused_to_ordinary(self):
        with mock.patch.object(roles, 'resolve_user',
                               return_value={'groups': {'GG-USER-PORTAIL', 'GG-POP-A'}}):
            assert not roles.in_scope('presta', CORR)
            assert roles.in_scope('presta', ROLE_A)

    def test_keycloak_unavailable_propagates(self):
        with mock.patch.object(roles, 'resolve_user', side_effect=roles.KeycloakUnavailable):
            with pytest.raises(roles.KeycloakUnavailable):
                roles.in_scope('qui', CORR)


class TestListPredicate:
    MEMBERS = {'GG-POP-A': {'presta1'}, 'GG-ROLE-A': {'chef.a'}}

    def _members(self, name):
        return self.MEMBERS.get(name, set())

    def test_ordinary_excludes_reserved_members(self):
        with mock.patch.object(roles, 'group_member_logins', side_effect=self._members):
            see = roles.login_visible_predicate(CORR)
        assert see('jean.dupont') and not see('Presta1') and not see('chef.a')

    def test_scoped_sees_only_its_population(self):
        with mock.patch.object(roles, 'group_member_logins', side_effect=self._members):
            see = roles.login_visible_predicate(ROLE_A)
        assert see('presta1') and see('chef.a') and not see('jean.dupont')

    def test_admin_sees_all_without_lookup(self):
        with mock.patch.object(roles, 'group_member_logins') as m:
            see = roles.login_visible_predicate(ADMIN)
            m.assert_not_called()
        assert see('presta1')


class TestResponses:
    def test_codes_of_the_contract(self):
        from app import app
        with app.test_request_context('/', headers={'X-Forwarded-User': 'x',
                                                    'X-Forwarded-Groups': 'GG-USER-PORTAIL'}):
            from flask import request
            request.groups = ['GG-USER-PORTAIL']
            resp, status = roles.require_capability('users.search')
            assert status == 403 and resp.get_json()['code'] == 'capability_required'
            with mock.patch.object(roles, 'resolve_user', return_value=None):
                resp, status = roles.check_target('fantome', CORR)
            assert status == 404 and resp.get_json()['code'] == 'target_not_found'
            with mock.patch.object(roles, 'resolve_user', return_value={'groups': {'GG-POP-A'}}):
                resp, status = roles.check_target('presta', CORR)
            assert status == 403 and resp.get_json()['code'] == 'out_of_scope'
