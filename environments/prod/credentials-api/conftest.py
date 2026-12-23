"""Configuration commune des tests de credentials-api.

PORTAL_ROLES est lu à l'import de roles.py, donc avant toute route : les rôles
de test sont posés ici, une fois pour tous les fichiers. Deux rôles :
`correspondants` sans périmètre (toutes les capacités) et `role-a`, limité à
example-pop-a et example-role-a, sans logs.read ni fleet.view.
"""

import json
import os

TEST_PORTAL_ROLES = [
    {
        "id": "correspondants",
        "group": "example-correspondants-portail",
        "nav_section": "Correspondants",
        "capabilities": [
            "users.search",
            "sessions.view",
            "sessions.terminate",
            "drive.provision",
            "presentation.write",
            "announce.publish",
            "documents.manage",
            "anomaly.declare",
            "bastion.manage",
            "policy.read",
            "logs.read",
            "fleet.view"
        ]
    },
    {
        "id": "role-a",
        "group": "example-role-a",
        "nav_section": "Role A",
        "capabilities": [
            "users.search",
            "sessions.view",
            "sessions.terminate",
            "drive.provision",
            "presentation.write",
            "announce.publish",
            "documents.manage",
            "anomaly.declare",
            "bastion.manage",
            "policy.read"
        ],
        "scope": {
            "only_groups": [
                "example-pop-a",
                "example-role-a"
            ]
        }
    }
]

os.environ.setdefault('PORTAL_ADMIN_GROUP', 'example-admin-portail')
os.environ.setdefault('PORTAL_ROLES', json.dumps(TEST_PORTAL_ROLES))
os.environ.setdefault('ENCRYPTION_KEY', 'unit-test-encryption-key-0123456789')
os.environ.setdefault('DB_PASS', 'unit-test')
os.environ.setdefault('GUACAMOLE_DB_PASSWORD', 'unit-test')
os.environ.setdefault('CREDAPI_SKIP_BOOTSTRAP', '1')
