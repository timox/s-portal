#!/usr/bin/env python3
"""Non-régression de la sémantique et du template des ACL de groupes HAProxy."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "ansible/roles/sportal_haproxy/templates/haproxy.cfg.j2"


def exact_group_pattern(group):
    """Équivalent Python du motif POSIX généré dans haproxy.cfg.j2."""
    return re.compile(r"(^|,)\s*" + re.escape(group) + r"\s*(,|$)")


class ExactGroupAclTests(unittest.TestCase):
    def test_exact_group_is_accepted_in_each_position(self):
        pattern = exact_group_pattern("example-admin-portail")
        accepted = (
            "example-admin-portail",
            "example-admin-portail,example-user-portail",
            "example-user-portail,example-admin-portail",
            "example-user-portail, example-admin-portail , example-autre",
        )
        for claim in accepted:
            with self.subTest(claim=claim):
                self.assertIsNotNone(pattern.search(claim))

    def test_prefix_suffix_and_empty_claim_are_rejected(self):
        pattern = exact_group_pattern("example-admin-portail")
        rejected = (
            "",
            "example-admin-portail-lecture",
            "AUTRE-example-admin-portail",
            "example-admin-portai",
            "example-user-portail",
        )
        for claim in rejected:
            with self.subTest(claim=claim):
                self.assertIsNone(pattern.search(claim))

    def test_regex_metacharacters_in_group_are_literals(self):
        pattern = exact_group_pattern("example.app+admin")
        self.assertIsNotNone(pattern.search("example-user,example.app+admin"))
        self.assertIsNone(pattern.search("example-user,examplexappadmin"))

    def test_template_uses_only_the_central_exact_match_macro(self):
        source = TEMPLATE.read_text(encoding="utf-8")
        self.assertNotRegex(
            source,
            r"x_auth_request_groups\).*?-m sub",
            "Une comparaison partielle de groupes subsiste dans le template",
        )
        self.assertIn("{% macro exact_group_acls(acl_name, groups) %}", source)
        self.assertIn("group | regex_escape", source)
        self.assertIn("(^|,)[[:space:]]*", source)
        self.assertIn("[[:space:]]*(,|$)", source)
        self.assertEqual(source.count("macro exact_group_acls"), 1)
        # Les routes déclarées (sportal_haproxy_routes) passent toutes par un
        # seul appel en boucle : le nombre d'appels ne mesure plus le nombre de
        # services contrôlés. On exige la boucle, plus les blocs restants.
        self.assertIn("exact_group_acls(r.id ~ '_authorized'", source)
        self.assertGreaterEqual(source.count("exact_group_acls("), 8)


if __name__ == "__main__":
    unittest.main()
