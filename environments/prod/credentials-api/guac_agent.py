#!/usr/bin/env python3
"""Client de l'agent hote-Guacamole (port 9098).

L'agent est le SEUL composant en droit d'ecrire dans les partages : ils vivent sur
le systeme de fichiers local de l'hote Guacamole et appartiennent a l'uid dedie de
guacd. Le portail ne les touche jamais directement — il passe par cet agent, comme
il le fait deja pour lister, telecharger, purger et scanner.

Ce module ne porte que le transport (URL, jeton) et le provisionnement. La vue
utilisateur du drive (routes/drive.py) reutilise le meme transport.
"""
import logging

import requests as http_requests

from config import GUAC_AGENT_URL, GUAC_AGENT_TOKEN

logger = logging.getLogger(__name__)


def agent_url(path):
    return GUAC_AGENT_URL.rstrip('/') + path


def agent_headers():
    return {'X-Guac-Agent-Token': GUAC_AGENT_TOKEN}


def provision_drive(username):
    """Cree le partage de `username` s'il manque. Idempotent.

    Retourne (True, detail) si le partage existe a l'issue de l'appel, sinon
    (False, raison). Pas de repli : si l'agent ne repond pas, le partage n'est PAS
    provisionne et l'appelant doit le dire — un utilisateur sans partage verra ses
    telechargements disparaitre, mieux vaut un echec visible qu'un succes en
    trompe-l'oeil."""
    if not username:
        return False, 'username vide'
    if not GUAC_AGENT_URL or not GUAC_AGENT_TOKEN:
        return False, 'agent hote-Guacamole non configure'
    import urllib.parse
    url = agent_url('/drives/' + urllib.parse.quote(username, safe='') + '/provision')
    try:
        r = http_requests.post(url, headers=agent_headers(), timeout=10)
    except Exception:
        logger.exception("provision_drive %s: agent injoignable", username)
        return False, 'agent hote-Guacamole injoignable'
    if not r.ok:
        logger.error("provision_drive %s: agent HTTP %s (%s)", username, r.status_code, r.text[:200])
        return False, 'agent a refuse (HTTP %s)' % r.status_code
    try:
        body = r.json()
    except ValueError:
        body = {}
    if body.get('created'):
        logger.info("Partage cree pour %s", username)
    return True, body
