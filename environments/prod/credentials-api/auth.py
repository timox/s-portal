#!/usr/bin/env python3
"""Authentification : header oauth2-proxy + garde admin."""

import base64
import hashlib
import hmac
import time
from functools import wraps
from flask import request, jsonify

# SEUL groupe d'admin du portail — pas d'imbrication de groupes (choix assume :
# "un nid a emmerdes"). Un membre de example-admin-guacamole qui n'est PAS dans
# example-admin-portail n'a donc PAS l'admin portail. Match a plat sur X-Forwarded-Groups.
#
# La valeur vient de l'INVENTAIRE (PORTAL_ADMIN_GROUP). Elle etait ecrite en dur
# ici : changer le groupe dans l'inventaire n'aurait rien change au controle, et
# personne ne l'aurait vu avant de perdre ses droits.
from config import PORTAL_ADMIN_GROUP, ENCRYPTION_KEY  # noqa: E402

ADMIN_GROUPS = {PORTAL_ADMIN_GROUP}


def verify_user_header(arg):
    """Dual-mode: decorator ou fonction.
    - Comme decorator: @verify_user_header
    - Comme fonction: username = verify_user_header(request)
    """
    # Si arg est callable (une fonction), c'est un decorator
    if callable(arg) and hasattr(arg, '__name__'):
        @wraps(arg)
        def decorated(*args, **kwargs):
            username = request.headers.get('X-Forwarded-Preferred-Username') or \
                       request.headers.get('X-Forwarded-User') or \
                       request.headers.get('X-Forwarded-Email', '').split('@')[0]

            if not username:
                return jsonify({'error': 'Non authentifie'}), 401

            request.username = username
            groups_raw = request.headers.get('X-Forwarded-Groups', '')
            request.groups = [g.strip() for g in groups_raw.split(',') if g.strip()]
            return arg(*args, **kwargs)
        return decorated
    else:
        # Sinon, arg est un request object - retourner le username ou None
        request_obj = arg
        username = request_obj.headers.get('X-Forwarded-Preferred-Username') or \
                   request_obj.headers.get('X-Forwarded-User') or \
                   request_obj.headers.get('X-Forwarded-Email', '').split('@')[0]

        if username:
            request_obj.username = username
            groups_raw = request_obj.headers.get('X-Forwarded-Groups', '')
            request_obj.groups = [g.strip() for g in groups_raw.split(',') if g.strip()]

        return username or None


def _require_admin():
    """Retourne None si admin, sinon un tuple (response, status) pour 403"""
    if not ADMIN_GROUPS.intersection(getattr(request, 'groups', [])):
        return jsonify({'error': 'Admin requis'}), 403
    return None


# --- Ticket d'upload : auth propre des paths que HAProxy ne passe pas par lua.auth-request
# Un POST/PUT de plus d'environ 13 Kio ne passe pas l'auth-request (tune.bufsize=16K,
# cf haproxy.cfg.j2). Le path d'envoi est donc bypassé côté HAProxy mais protégé ici par
# un ticket HMAC court, lié à l'utilisateur, obtenu par un appel AUTH-GARDÉ (petit).
# L'utilisateur vient TOUJOURS du ticket signé, jamais du client. `purpose` sépare les
# usages : un ticket émis pour le drive ne vaut rien sur l'envoi d'un wildcard.
UPLOAD_TICKET_TTL = 120  # secondes


def _ticket_key(purpose):
    return hashlib.sha256(('upload-ticket-v2|%s|' % purpose).encode() + ENCRYPTION_KEY).digest()


def sign_upload_ticket(purpose, username):
    exp = int(time.time()) + UPLOAD_TICKET_TTL
    payload = '%s|%d' % (username, exp)
    sig = hmac.new(_ticket_key(purpose), payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode((payload + '|' + sig).encode()).decode()


def verify_upload_ticket(purpose, token):
    """Retourne le username si le ticket est valide, de cette finalité et non expiré, sinon None."""
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        username, exp_s, sig = raw.rsplit('|', 2)
        exp = int(exp_s)
    except Exception:
        return None
    expected = hmac.new(_ticket_key(purpose), ('%s|%d' % (username, exp)).encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected) or time.time() > exp:
        return None
    return username
