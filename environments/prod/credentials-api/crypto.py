#!/usr/bin/env python3
"""Chiffrement AES-256-GCM des mots de passe credentials."""

import base64
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from config import ENCRYPTION_KEY


def encrypt_password(password: str) -> tuple:
    """Chiffre un mot de passe avec AES-256-GCM (authenticated encryption)"""
    nonce = secrets.token_bytes(12)  # 96 bits pour GCM
    aesgcm = AESGCM(ENCRYPTION_KEY)
    ciphertext = aesgcm.encrypt(nonce, password.encode(), None)
    return base64.b64encode(ciphertext).decode(), base64.b64encode(nonce).decode()


def decrypt_password(encrypted_password: str, iv: str) -> str:
    """Dechiffre un mot de passe (AES-256-GCM, nonce 12 bytes).

    Le fallback AES-CBC legacy a ete RETIRE : verification faite (2026-06-09)
    que 100% des credentials live sont en GCM (nonce 12 bytes). Le CBC n'etait
    pas authentifie et etait selectionne d'apres la longueur de l'IV (donnee) ->
    chemin de padding-oracle potentiel. On rejette desormais tout format non-GCM.
    """
    encrypted_data = base64.b64decode(encrypted_password)
    iv_bytes = base64.b64decode(iv)
    if len(iv_bytes) != 12:
        raise ValueError("Format de chiffrement non supporte (nonce GCM 12 bytes attendu)")
    aesgcm = AESGCM(ENCRYPTION_KEY)
    return aesgcm.decrypt(iv_bytes, encrypted_data, None).decode()
