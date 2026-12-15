#!/usr/bin/env python3
"""Trace des evenements de cycle de vie des sessions.

Un evenement de session (ouverture, avertissement d'inactivite, verrou, deverrou,
deconnexion...) est une LIGNE DE LOG structuree, ni un objet metier ni un stockage :
on l'emet vers rsyslog (du coeur) au format RFC5424, avec un payload JSON. La source
de verite est rsyslog ; la LECTURE se fait via l'API des logs
(GET /api/logs?category=session), jamais via un journal local.

Payload JSON d'une ligne :
    {"ts": "<ISO8601 UTC>", "type": "<event_type>",
     "username": "<str|null>", "client": "<str|null>", "ip": "<str|null>",
     "detail": {<objet libre>}}
"""

import json
import logging
import os
import socket
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Cible d'emission RFC5424 = rsyslog du COEUR : il STOCKE la ligne dans
# /data/syslog/logs (lue par /api/logs?category=session) ET la forwarde vers Loki
# en preservant le HOSTNAME 'portail-session-trace' (filtrable dans Grafana). Rendu
# par l'inventaire (SESSION_TRACE_SYSLOG_TARGET). Vide -> pas d'emission.
_SYSLOG_TARGET = os.environ.get('SESSION_TRACE_SYSLOG_TARGET', '').strip()
_SYSLOG_HOSTNAME = (os.environ.get('SESSION_TRACE_SYSLOG_HOSTNAME', '').strip()
                    or 'portail-session-trace')
# local0.info = facility 16 * 8 + severity 6.
_SYSLOG_PRI = 134


def _now_iso():
    """Horodatage ISO 8601 en UTC, suffixe 'Z' (ex: 2026-07-17T09:12:34.567Z)."""
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'


def _syslog_emit(line, app_name='session-trace'):
    """Envoie l'evenement en UDP vers _SYSLOG_TARGET au format RFC5424, avec
    HOSTNAME impose (_SYSLOG_HOSTNAME) et APP-NAME = `app_name` (= PROGRAMNAME dans
    le store rsyslog, donc le filtre de `category`). Best-effort : jamais bloquant,
    jamais d'exception remontee. No-op si _SYSLOG_TARGET est vide."""
    if not _SYSLOG_TARGET:
        return
    try:
        host, _, port_s = _SYSLOG_TARGET.partition(':')
        host = host.strip()
        port = int(port_s) if port_s.strip() else 514
        if not host:
            return
        msgid = (str(line.get('type') or '-') or '-')[:32]
        # RFC5424: <PRI>1 TIMESTAMP HOSTNAME APP-NAME PROCID MSGID SD MSG
        # APP-NAME = le PROGRAMNAME cote rsyslog, donc le filtre de `category`.
        # Une affectation n'est pas un evenement de session : elle porte son propre
        # programme pour rester filtrable telle quelle (cf. LOG_CATEGORY_PROGRAM).
        msg = '<%d>1 %s %s %s - %s - %s' % (
            _SYSLOG_PRI, line['ts'], _SYSLOG_HOSTNAME, app_name, msgid,
            json.dumps(line, ensure_ascii=False))
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(0.5)
            sock.sendto(msg.encode('utf-8'), (host, port))
        finally:
            sock.close()
    except Exception as e:  # pragma: no cover - best-effort
        logger.debug("session_trace: emission syslog impossible (%s): %s", _SYSLOG_TARGET, e)


def record(event_type, username=None, client=None, ip=None, detail=None,
           app_name='session-trace'):
    """Emet un evenement comme une ligne de log structuree vers rsyslog.

    `app_name` = le programme syslog, donc la CATEGORIE de relecture
    (GET /api/logs?category=...). Defaut : les evenements de session. Les
    affectations passent 'affectation-trace' : elles n'ont rien a voir avec le
    cycle de vie d'une session et doivent se filtrer separement.

    Best-effort : ne leve JAMAIS (une trace qui echoue ne doit pas interrompre
    l'appelant : deconnexion, changement de politique, publication...)."""
    line = {
        'ts': _now_iso(),
        'type': str(event_type),
        'username': username,
        'client': client,
        'ip': ip,
        'detail': detail if isinstance(detail, dict) else ({} if detail is None else {'value': detail}),
    }
    _syslog_emit(line, app_name)
