"""Couche Filestash de la cascade de deconnexion : revoke_filestash(). Les cas couverts sont
ceux du contrat (openapi.yaml, deleteUserSessions) : couche absente si non configuree, revoquee,
et injoignable ou reponse inattendue = etat inconnu, jamais « 0 revoquee » suppose."""
import os
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault('CREDAPI_SKIP_BOOTSTRAP', '1')
os.environ.setdefault('DB_PASS', 'unit-test')
os.environ.setdefault('GUACAMOLE_DB_PASSWORD', 'unit-test')
os.environ.setdefault('ENCRYPTION_KEY', 'unit-test-encryption-key-0123456789')
os.environ.setdefault('JSON_SECRET_KEY', 'unit-test-json-secret-key-0123456789')

from routes import session_lifecycle as sl  # noqa: E402


def _resp(code, body):
    r = MagicMock()
    r.status_code = code
    r.json.return_value = body
    return r


class RevokeFilestashTest(unittest.TestCase):
    def test_not_configured_means_layer_absent(self):
        with patch.object(sl, 'FILESTASH_AGENT_URL', ''), patch.object(sl.http_requests, 'post') as post:
            self.assertIsNone(sl.revoke_filestash('jdupont'))
            post.assert_not_called()

    def test_revoked_through_agent_app_proxy(self):
        with patch.object(sl, 'FILESTASH_AGENT_URL', 'http://10.0.1.89:9099'), \
             patch.object(sl.http_requests, 'post', return_value=_resp(200, {'status': 'ok', 'result': {'revoked': True}})) as post:
            self.assertEqual(sl.revoke_filestash('jdupont'), {'assessed': True, 'revoked': True})
            url = post.call_args.args[0]
            self.assertEqual(url, 'http://10.0.1.89:9099/api/applications/filestash/api/internal/revoke')
            self.assertEqual(post.call_args.kwargs['json'], {'login': 'jdupont'})

    def test_unreachable_agent_is_unknown_not_zero(self):
        with patch.object(sl, 'FILESTASH_AGENT_URL', 'http://10.0.1.89:9099'), \
             patch.object(sl.http_requests, 'post', side_effect=OSError('connection refused')):
            self.assertEqual(sl.revoke_filestash('jdupont'), {'assessed': False, 'revoked': False})

    def test_refusal_or_unexpected_body_is_unknown(self):
        with patch.object(sl, 'FILESTASH_AGENT_URL', 'http://10.0.1.89:9099'):
            for resp in (_resp(403, {'status': 'error'}), _resp(200, {'status': 'error'}), _resp(502, {})):
                with patch.object(sl.http_requests, 'post', return_value=resp):
                    self.assertEqual(sl.revoke_filestash('jdupont'), {'assessed': False, 'revoked': False})
            bad = MagicMock(status_code=200)
            bad.json.side_effect = ValueError('not json')
            with patch.object(sl.http_requests, 'post', return_value=bad):
                self.assertEqual(sl.revoke_filestash('jdupont'), {'assessed': False, 'revoked': False})


if __name__ == '__main__':
    unittest.main()
