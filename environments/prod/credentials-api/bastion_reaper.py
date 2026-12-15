#!/usr/bin/env python3
"""Menage des navigateurs self-service (bastion).

Deux actions par passe, UNIQUEMENT sur le self-service (mode='self' ; une
affectation ADMIN n'est JAMAIS reapee) :
  - reconciliation : purge du carnet les lignes dont le conteneur a disparu ;
  - TTL : ferme (conteneur + carnet) les navigateurs plus vieux que TTL minutes.

Tourne dans un thread de fond de credentials-api. Un verrou consultatif Postgres
garantit qu'UN SEUL worker reape par tick (pas de DELETE concurrents en
multi-gunicorn). Broker injoignable -> on ne conclut PAS a la mort d'un conteneur
(fail-safe : rien n'est purge)."""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

import requests as http_requests

from config import (
    BASTION_BROKER_URL, PORTAL_ADMIN_GROUP,
    BASTION_SELFSERVICE_TTL_MINUTES, BASTION_REAPER_INTERVAL_SECONDS,
)
import db

logger = logging.getLogger(__name__)

# ID de verrou consultatif (stable, arbitraire) pour dedup multi-worker.
_ADVISORY_LOCK_ID = 0x70626173  # 'pbas'


def _broker(method, path):
    """Appel broker (agent .90) hors contexte Flask : X-Forwarded-Groups = groupe
    admin portail (gate admin de l'agent), auth reseau = allowlist IP."""
    if not BASTION_BROKER_URL:
        return None
    url = BASTION_BROKER_URL.rstrip('/') + '/api/vms/self/agent/bastion' + path
    try:
        r = http_requests.request(method, url,
                                  headers={'X-Forwarded-Groups': PORTAL_ADMIN_GROUP},
                                  timeout=30)
    except Exception:
        logger.warning("bastion reaper: broker injoignable", exc_info=True)
        return None
    try:
        body = r.json()
    except ValueError:
        return r.status_code, {'raw': r.text}
    if r.ok and isinstance(body, dict) and 'data' in body:
        return r.status_code, body['data']
    return r.status_code, body


def _live_cnames():
    """Ensemble des cname vivants, ou None si le broker est injoignable."""
    res = _broker('GET', '/sessions')
    if res is None:
        return None
    code, body = res
    if code >= 400:
        return None
    sessions = body.get('sessions', []) if isinstance(body, dict) else body
    out = set()
    for s in sessions or []:
        if isinstance(s, dict):
            cn = s.get('cname') or s.get('container')
            if cn:
                out.add(cn)
    return out


def reap_once():
    """Une passe de menage. Retourne (orphelins_purges, fermes_ttl)."""
    rows = db.bastion_selfservice_rows()
    if not rows:
        return 0, 0
    live = _live_cnames()
    if live is None:
        return 0, 0  # broker injoignable -> fail-safe, on ne purge rien
    orphans = 0
    reaped = 0
    ttl = BASTION_SELFSERVICE_TTL_MINUTES
    now = datetime.now(timezone.utc)
    for r in rows:
        cname = r['cname']
        if cname not in live:
            db.bastion_assignment_delete(cname)      # conteneur disparu -> purge carnet
            orphans += 1
            continue
        if ttl and ttl > 0:
            created = r.get('created_at')
            if created is not None:
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                if now - created >= timedelta(minutes=ttl):
                    _broker('DELETE', '/sessions/' + cname)
                    db.bastion_assignment_delete(cname)
                    reaped += 1
    if orphans or reaped:
        logger.info(f"bastion reaper: {orphans} orphelin(s) purge(s), {reaped} ferme(s) sur TTL")
    return orphans, reaped


def _reap_with_lock():
    """reap_once() protege par un verrou consultatif : un seul worker agit."""
    conn = None
    try:
        conn = db.get_db_connection()
        cur = conn.cursor()
        try:
            cur.execute("SELECT pg_try_advisory_lock(%s) AS ok", (_ADVISORY_LOCK_ID,))
            row = cur.fetchone()
            got = bool(row and row['ok'])
        finally:
            cur.close()
        if not got:
            return  # un autre worker reape ce tick
        try:
            reap_once()
        finally:
            cur = conn.cursor()
            try:
                cur.execute("SELECT pg_advisory_unlock(%s)", (_ADVISORY_LOCK_ID,))
            finally:
                cur.close()
    except Exception:
        logger.warning("bastion reaper: passe en echec", exc_info=True)
    finally:
        if conn:
            conn.close()


def _loop():
    interval = BASTION_REAPER_INTERVAL_SECONDS
    while True:
        time.sleep(interval)
        _reap_with_lock()


_started = False


def start_reaper():
    """Demarre le thread de menage (idempotent). No-op si interval<=0."""
    global _started
    if _started:
        return
    if BASTION_REAPER_INTERVAL_SECONDS <= 0:
        logger.info("bastion reaper: desactive (interval<=0)")
        return
    _started = True
    threading.Thread(target=_loop, name='bastion-reaper', daemon=True).start()
    logger.info(f"bastion reaper: demarre (interval={BASTION_REAPER_INTERVAL_SECONDS}s, "
                f"TTL={BASTION_SELFSERVICE_TTL_MINUTES}min)")
