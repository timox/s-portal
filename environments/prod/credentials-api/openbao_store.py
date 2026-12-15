#!/usr/bin/env python3
"""openbao_store — coffre des secrets credential (login + mot de passe).

OpenBao EST le coffre : une seule couche. On NE double PAS avec un chiffrement
applicatif (l'AES-256-GCM legacy est retiré). Le secret vit uniquement dans
OpenBao (KV v2, chiffré au repos par le seal), jamais en clair ni chiffré côté
SQLite.

Arborescence (centrée utilisateur) :
    secret/data/users/<login>/creds/<account>  ->  {"login": ..., "password": ...}

- <login>   = identité OIDC (preferred_username), ex. « jdupont ».
- <account> = label du compte credential (DEFAULT_LABEL, connection-<id>, nom…).

Auth = AppRole (role_id/secret_id -> token court caché), motif identique à
api-v2 (uniforme). Aucun token statique. Aucun FALLBACK : si OpenBao est
indisponible, les opérations lèvent OpenBaoError — le credential_store propage
l'erreur, il ne retombe JAMAIS sur un store local (cf. règle « pas de fallback,
modéliser l'état »).
"""

import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

# --- Configuration (env, comme api-v2) ---------------------------------------
OPENBAO_ADDR = os.environ.get('OPENBAO_ADDR', '').rstrip('/')
OPENBAO_ROLE_ID = os.environ.get('OPENBAO_ROLE_ID', '')
OPENBAO_SECRET_ID = os.environ.get('OPENBAO_SECRET_ID', '')
OPENBAO_MOUNT = os.environ.get('OPENBAO_MOUNT', 'secret')          # mount KV v2
OPENBAO_USERS_PREFIX = os.environ.get('OPENBAO_USERS_PREFIX', 'users')

# Listener OpenBao en TLS wildcard (CN != IP interne) -> skip-verify pour l'accès
# interne direct (10.0.1.84:8200), exactement comme api-v2.
_BAO_CTX = ssl.create_default_context()
_BAO_CTX.check_hostname = False
_BAO_CTX.verify_mode = ssl.CERT_NONE

_token = {'value': None, 'exp': 0.0}

# Segments de chemin : on refuse tout ce qui n'est pas un identifiant sûr
# (pas de « / », « .. », caractères de contrôle) — anti-traversal côté Vault.
_SAFE_SEG = re.compile(r'^[A-Za-z0-9._@-]{1,128}$')


class OpenBaoError(RuntimeError):
    """Le coffre est indisponible ou refuse l'opération. Jamais silencieux."""


def is_configured():
    return bool(OPENBAO_ADDR and OPENBAO_ROLE_ID and OPENBAO_SECRET_ID)


def _safe(seg, kind):
    seg = (seg or '').strip()
    if not _SAFE_SEG.match(seg):
        raise OpenBaoError('segment %s invalide: %r' % (kind, seg))
    return seg


def _login():
    """AppRole -> token court mis en cache. Lève OpenBaoError si KO."""
    now = time.time()
    if _token['value'] and now < _token['exp']:
        return _token['value']
    if not is_configured():
        raise OpenBaoError('openbao_not_configured (OPENBAO_ADDR/ROLE_ID/SECRET_ID)')
    body = json.dumps({'role_id': OPENBAO_ROLE_ID, 'secret_id': OPENBAO_SECRET_ID}).encode()
    req = urllib.request.Request(OPENBAO_ADDR + '/v1/auth/approle/login', data=body,
                                 headers={'Content-Type': 'application/json'})
    try:
        auth = json.loads(urllib.request.urlopen(req, timeout=5, context=_BAO_CTX).read()).get('auth', {})
    except Exception as e:
        raise OpenBaoError('login AppRole échoué: %s' % e)
    tok, ttl = auth.get('client_token'), auth.get('lease_duration', 300)
    if not tok:
        raise OpenBaoError('login AppRole: pas de client_token')
    _token['value'], _token['exp'] = tok, now + max(30, ttl - 15)
    return tok


def _path(login, account):
    """<mount>/<kind>/<prefix>/<login>/creds/<account> — <kind> = data|metadata.
    OPENBAO_USERS_PREFIX EST déjà la racine 'users' : ne pas la redoubler."""
    login = _safe(login, 'login')
    account = _safe(account, 'account')
    return '%s/%s/creds/%s' % (OPENBAO_USERS_PREFIX, login, account)


def _request(method, sub, payload=None):
    tok = _login()
    url = '%s/v1/%s/%s' % (OPENBAO_ADDR, OPENBAO_MOUNT, sub)
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {'X-Vault-Token': tok}
    if data is not None:
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=5, context=_BAO_CTX)
        raw = r.read()
        return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise OpenBaoError('%s %s -> HTTP %s' % (method, sub, e.code))
    except Exception as e:
        raise OpenBaoError('%s %s -> %s' % (method, sub, e))


# --- API publique : CRUD du secret credential ---------------------------------

def put_cred(login, account, login_value, password, private_key='', passphrase=''):
    """Écrit/écrase le secret. KV v2 -> {"data": {...}} sous <mount>/data/….

    4 champs toujours présents (vide = non renseigné, jamais absent) : deux
    méthodes d'authentification mutuellement exclusives cohabitent dans le
    même document — `password` (login/mdp classique) ou `private_key` (+
    `passphrase` optionnelle, clé SSH). Laquelle est active se lit côté
    `credential_store` (`auth_method` en base), pas ici : ce module stocke,
    il n'arbitre pas.
    """
    p = _path(login, account)
    _request('POST', 'data/' + p, {'data': {
        'login': login_value or '',
        'password': password or '',
        'private_key': private_key or '',
        'passphrase': passphrase or '',
    }})


def set_retention(login, account, ttl_hours):
    """Pose la rétention du secret côté COFFRE : `delete_version_after` = TTL.

    À l'échéance, OpenBao périme la version : le GET sur `data/<path>` répond 404,
    donc get_cred() renvoie None et le portail ne peut plus rejouer le mot de
    passe — même si aucun job du portail ne tourne. C'est la borne dure.

    ATTENTION, ce n'est PAS une destruction : KV v2 fait un *soft delete*
    (la doc OpenBao le dit : « Soft deletes do not remove the underlying data,
    allowing versions to be undeleted »). L'effacement réel de la donnée passe
    par delete_cred() (DELETE sur metadata/), appelé par la purge des comptes
    échus. Les deux couches sont complémentaires, aucune ne remplace l'autre.

    ttl_hours falsy (0 / None) = pas de rétention ('0s' désactive la règle côté
    coffre). La doc précise que le changement ne vaut que pour les versions
    ÉCRITES ENSUITE : cette fonction s'appelle donc AVANT put_cred, jamais après
    (vérifié : posée après, la version écrite ressort avec deletion_time vide).
    """
    p = _path(login, account)
    after = '%dh' % int(ttl_hours) if ttl_hours else '0s'
    _request('POST', 'metadata/' + p, {'delete_version_after': after})


def get_cred(login, account):
    """Renvoie {'login', 'password', 'private_key', 'passphrase'} ou None si
    absent. Lève si coffre KO. Un document écrit avant l'ajout des champs clé
    SSH n'a que login/password : `.get('private_key')` y renvoie None, pas
    une erreur — l'appelant traite ça comme '' (cf. credential_store)."""
    p = _path(login, account)
    body = _request('GET', 'data/' + p)
    if not body:
        return None
    return (body.get('data') or {}).get('data') or None


def delete_cred(login, account):
    """Détruit toutes les versions (metadata delete). Idempotent."""
    p = _path(login, account)
    _request('DELETE', 'metadata/' + p)


def list_creds(login):
    """Liste les <account> d'un utilisateur (metadata list). [] si aucun."""
    login = _safe(login, 'login')
    sub = 'metadata/%s/%s/creds' % (OPENBAO_USERS_PREFIX, login)
    tok = _login()
    url = '%s/v1/%s?list=true' % (OPENBAO_ADDR, OPENBAO_MOUNT + '/' + sub)
    req = urllib.request.Request(url, headers={'X-Vault-Token': tok}, method='GET')
    try:
        r = urllib.request.urlopen(req, timeout=5, context=_BAO_CTX)
        return json.loads(r.read()).get('data', {}).get('keys', []) or []
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return []
        raise OpenBaoError('list users/%s -> HTTP %s' % (login, e.code))
    except Exception as e:
        raise OpenBaoError('list users/%s -> %s' % (login, e))
