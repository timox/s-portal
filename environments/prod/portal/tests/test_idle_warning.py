#!/usr/bin/env python3
"""Garde-fous structurels du modèle A d'inactivité côté client."""

from pathlib import Path
import re
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "www/IdleWarning.jsx"


class IdleWarningModelATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SOURCE.read_text(encoding="utf-8")

    def test_local_clock_drives_lock_and_logout(self):
        self.assertIn(
            "const idle = Math.floor((Date.now() - lastActivity.current) / 1000)",
            self.source,
        )
        self.assertIn("if (idle >= budget) { forceLogout('idle_timeout');", self.source)
        self.assertIn("if (idle >= lockAt)", self.source)

    def test_keycloak_remaining_time_does_not_drive_idle_lock(self):
        ticker = re.search(
            r"// Horloge locale.*?React\.useEffect\(\(\) => \{(.*?)\n    \}, "
            r"\[forceLogout, postEvent\]\);",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(ticker, "bloc de l'horloge locale introuvable")
        self.assertNotIn("remainingSecs", ticker.group(1))
        self.assertNotIn("lastAccess", ticker.group(1))

    def test_stay_connected_rearms_before_polling_server(self):
        stay = re.search(
            r"const stay = React\.useCallback\(\(\) => \{(.*?)\n    \}, "
            r"\[base, busy, arm\]\);",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(stay, "callback stay introuvable")
        body = stay.group(1)
        self.assertLess(body.index("arm();"), body.index("fetch("))
        self.assertIn("/api/users/me/sessions", body)
        self.assertNotIn("/api/user'", body)

    def test_server_poll_is_limited_to_policy_and_sso_state(self):
        # La fin de session doit rester immédiate, même pendant une édition.
        inactive = self.source.split("if (d.active === false) {", 1)[1].split("}", 1)[0]
        self.assertIn("forceLogout(maxAtDetection != null && maxAtDetection <= 0 "
                      "? 'max_lifespan' : 'session_ended');", inactive)
        self.assertIn("return;", inactive)
        self.assertNotIn("confirm(", inactive)
        self.assertIn("inactivityLock.current = Number(d.inactivityLockSecs)", self.source)
        self.assertIn("lockCountdown.current = Number(d.lockCountdownSecs)", self.source)
        self.assertNotRegex(self.source, r"setRemaining\(d\.remainingSecs\)")


if __name__ == "__main__":
    unittest.main()
