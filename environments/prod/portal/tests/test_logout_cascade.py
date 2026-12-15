#!/usr/bin/env python3
"""Garde-fous structurels de la cascade portail vers Guacamole et Keycloak."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
LOGOUT = (ROOT / "www/logout.html").read_text(encoding="utf-8")
EXTENSION = (
    ROOT.parents[2]
    / "contributions/guacamole-logout-redirect/src/main/resources/js/logout-redirect.js"
).read_text(encoding="utf-8")


class LogoutCascadeTests(unittest.TestCase):
    def test_portal_attempts_guacamole_before_oauth2_sign_out(self):
        iframe = LOGOUT.index("document.createElement('iframe')")
        guacamole = LOGOUT.index('"/guacamole/?slo=1"')
        sign_out = LOGOUT.index('"/oauth2/sign_out?rd="')
        self.assertLess(sign_out, iframe)  # URL préparée avant orchestration.
        self.assertLess(guacamole, iframe)
        self.assertIn("if (++loads >= 2) proceed();", LOGOUT)

    def test_portal_has_a_bounded_fallback(self):
        self.assertIn("setTimeout(proceed, 4000)", LOGOUT)
        self.assertIn("if (done) return", LOGOUT)
        self.assertIn("window.location.replace(signOut)", LOGOUT)

    def test_portal_runs_server_cascade_before_oauth2_sign_out(self):
        # Après sign_out, HAProxy refuse le DELETE (401) : la cascade (Keycloak, tunnels
        # Guacamole, session Filestash) ne doit partir QU'AVANT, et sign_out doit l'attendre.
        delete = LOGOUT.index('"/api/users/me/sessions", { method: "DELETE"')
        navigate = LOGOUT.index("window.location.replace(signOut)")
        self.assertLess(delete, navigate)
        self.assertIn("cascade.then(function () {", LOGOUT)

    def test_iframe_reentry_does_not_start_a_second_cascade(self):
        self.assertIn("if (window.top !== window.self) return", LOGOUT)

    def test_guacamole_extension_handles_slo_marker(self):
        self.assertIn("/[?&]slo=1(?:&|$)/", EXTENSION)
        self.assertIn("authenticationService.getCurrentToken", EXTENSION)
        self.assertIn("authenticationService.logout();", EXTENSION)
        self.assertIn("window.location.href = _portalLogoutUrl();", EXTENSION)


if __name__ == "__main__":
    unittest.main()
