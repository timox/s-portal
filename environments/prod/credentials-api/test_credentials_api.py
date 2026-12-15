#!/usr/bin/env python3
"""Tests unitaires credentials-api (Phase 1 consolidation).

Couvre les fonctions critiques modifiees : chiffrement AES-256-GCM, scrubber de
logs, modele d'erreur unifie, parsing .rdp. Volontairement sans DB : les
fonctions touchant PostgreSQL (user_can_read_connection, routes) relevent de
tests d'integration (Phase 2).

Lancement :
    cd environments/prod/credentials-api
    CREDAPI_SKIP_BOOTSTRAP=1 pytest -q
"""

import os
import base64

# Secrets factices + skip du bootstrap DB AVANT l'import du module applicatif
# (app.py fait sys.exit(1) si ENCRYPTION_KEY/DB_PASS absents et tente une
# connexion DB au boot).
os.environ.setdefault('ENCRYPTION_KEY', 'unit-test-encryption-key-0123456789')
os.environ.setdefault('DB_PASS', 'unit-test')
os.environ.setdefault('JSON_SECRET_KEY', '0123456789abcdef0123456789abcdef')
os.environ['CREDAPI_SKIP_BOOTSTRAP'] = '1'

import pytest  # noqa: E402
import app  # noqa: E402  (objet Flask `app.app` + entrypoint gunicorn)
from crypto import encrypt_password, decrypt_password  # noqa: E402
from log_filter import _redact_secret_text  # noqa: E402
from responses import error_response  # noqa: E402


# ---------------------------------------------------------------------------
# Chiffrement AES-256-GCM
# ---------------------------------------------------------------------------

def test_encrypt_decrypt_roundtrip():
    secret = "Sup3r-S3cret_Pass!éàü"
    enc, iv = encrypt_password(secret)
    assert decrypt_password(enc, iv) == secret


def test_encrypt_uses_unique_nonce_per_message():
    e1, iv1 = encrypt_password("identique")
    e2, iv2 = encrypt_password("identique")
    # Nonce GCM aleatoire par chiffrement -> jamais le meme IV ni le meme blob
    assert iv1 != iv2
    assert e1 != e2


def test_decrypt_rejects_non_gcm_iv():
    enc, _ = encrypt_password("x")
    cbc_like_iv = base64.b64encode(b"\x00" * 16).decode()  # 16 bytes = ancien CBC, retire
    with pytest.raises(ValueError):
        decrypt_password(enc, cbc_like_iv)


def test_decrypt_tampered_ciphertext_fails_auth():
    enc, iv = encrypt_password("integrite")
    raw = bytearray(base64.b64decode(enc))
    raw[-1] ^= 0x01  # corrompt le tag GCM
    tampered = base64.b64encode(bytes(raw)).decode()
    with pytest.raises(Exception):
        decrypt_password(tampered, iv)


# ---------------------------------------------------------------------------
# Scrubber de logs
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [
    "POST data password=Sup3rSecret! suite",
    '{"client_secret": "abcd1234"}',
    "token=eyJhbGciOiJ done",
    "db_pass=hunter2",
])
def test_log_scrubber_redacts_secrets(raw):
    out = _redact_secret_text(raw)
    assert "[REDACTED]" in out
    for leak in ("Sup3rSecret", "abcd1234", "eyJhbGciOiJ", "hunter2"):
        assert leak not in out


def test_log_scrubber_keeps_non_sensitive():
    assert _redact_secret_text("username=bob login ok") == "username=bob login ok"


# ---------------------------------------------------------------------------
# Modele d'erreur unifie
# ---------------------------------------------------------------------------

def test_error_response_simple():
    with app.app.test_request_context():
        resp, status = error_response("Acces refuse", 403)
    assert status == 403
    assert resp.get_json() == {"error": "Acces refuse"}


def test_error_response_with_code_and_extra():
    with app.app.test_request_context():
        resp, status = error_response("Connexion partagee", 409,
                                          code="requires_clone", connection_id=42)
    assert status == 409
    body = resp.get_json()
    assert body["error"] == "requires_clone"
    assert body["message"] == "Connexion partagee"
    assert body["connection_id"] == 42


# ---------------------------------------------------------------------------
# Parsing .rdp (entree potentiellement non fiable)
# ---------------------------------------------------------------------------

def test_parse_rdp_content_basic():
    import rdweb
    content = (
        "full address:s:rds.example.local\r\n"
        "server port:i:3389\r\n"
        "username:s:DOMAIN\\jdoe\r\n"
        "screen mode id:i:2\r\n"
    )
    params = rdweb.parse_rdp_content(content)
    assert params.get("full address") == "rds.example.local"
    assert params.get("server port") == "3389"


def test_parse_rdp_content_ignores_garbage_lines():
    import rdweb
    content = "ligne sans separateur\r\nfull address:s:host\r\n\r\n"
    params = rdweb.parse_rdp_content(content)
    assert params.get("full address") == "host"
