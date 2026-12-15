#!/usr/bin/env python3
"""Routes "Mes identifiants" (modele v3) — comptes credential reutilisables.

Un compte = libelle + login AD + secret (mot de passe OU cle SSH, mutuellement
exclusifs, cf. auth_method) + TTL propre. Reutilisable sur N connexions via un
binding (cf. binding_v3). Le compte de libelle 'AD principal' est le credential
par defaut (fallback au lancement) — TOUJOURS auth_method='password'.

  GET    /api/users/me/credentials/accounts       -> liste (defaut + nommes)
  POST   /api/users/me/credentials/accounts       -> creer
  PUT    /api/users/me/credentials/accounts/<id>  -> modifier
  DELETE /api/users/me/credentials/accounts/<id>  -> supprimer (soft) + bindings

TTL : entier en heures, borne [TTL_MIN_HOURS, TTL_MAX_HOURS], ou 0 = "jamais"
(le secret n'expire pas -- deconseille, jamais bloque au lancement).
"""

import logging
import re

from flask import Blueprint, request, jsonify
import psycopg2

from auth import verify_user_header
from responses import error_response
from config import TTL_MIN_HOURS, TTL_MAX_HOURS, CREDENTIALS_EXPIRY_HOURS
from db import get_effective_ttl_hours
import credential_store as store

logger = logging.getLogger(__name__)

credentials_v3_bp = Blueprint('credentials_v3', __name__, url_prefix='/api')

_LABEL_RE = re.compile(r'^.{1,100}$')

# "tags" = libelles libres AVEC couleur, multi-valeurs, purement cosmetiques (ne
# pilotent AUCUN comportement : le mode d'auth Kerberos/NTLM vient de FreeRDP/krb5,
# pas d'ici). On n'impose pas de nomenclature : libelles libres. Couleur = un ton
# du design system (Badge). Bornes : <= _MAX_TAGS tags, libelle 1..32 car.
_TAG_LABEL_MAXLEN = 32
_MAX_TAGS = 8
_TAG_COLORS = {'neutral', 'info', 'success', 'warning', 'danger', 'accent'}


def _validate_tags(raw):
    """Normalise une liste de tags. Retourne (list, None) ou (None, message).
    None/absent -> []. Chaque tag : {label (1..32), color (palette, defaut
    'neutral')}. Libelles vides ignores ; dedup (insensible a la casse)."""
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return None, "tags doit etre une liste"
    if len(raw) > _MAX_TAGS:
        return None, f"Trop de tags (max {_MAX_TAGS})"
    out, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            return None, "Chaque tag doit etre un objet {label, color}"
        label = (item.get('label') or '').strip()
        if not label:
            continue
        if len(label) > _TAG_LABEL_MAXLEN:
            return None, f"Tag trop long (max {_TAG_LABEL_MAXLEN} caracteres)"
        color = item.get('color') or 'neutral'
        if color not in _TAG_COLORS:
            return None, "Couleur de tag invalide"
        key = label.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({'label': label, 'color': color})
    return out, None


def _validate_ttl(raw, default):
    """Retourne (ttl_int, None) ou (None, message_erreur). 0 = jamais."""
    if raw is None or raw == '':
        return default, None
    try:
        ttl = int(raw)
    except (TypeError, ValueError):
        return None, "TTL invalide (entier d'heures, ou 0 = jamais)"
    if ttl == 0:
        return 0, None
    if ttl < TTL_MIN_HOURS or ttl > TTL_MAX_HOURS:
        return None, f"TTL hors bornes ({TTL_MIN_HOURS}-{TTL_MAX_HOURS} h, ou 0 = jamais)"
    return ttl, None


def _reserved(label):
    """Libelles techniques interdits a la creation manuelle."""
    return label.startswith('connection-') or label.startswith('imported-')


_AUTH_METHODS = {'password', 'ssh_key'}


def _validate_secret(data, is_create, current_auth_method=None):
    """Valide auth_method + le secret associe, mutuellement exclusifs.

    Retourne (auth_method, password, private_key, passphrase, err) — err non
    None -> 400. Repere PEM volontairement leger (non-vide + marqueur
    'PRIVATE KEY') : le parsing ASN.1 complet est le travail de guacd au
    lancement, pas de cette route (meme discipline que _LABEL_RE : forme, pas
    contenu).

    is_create=True : password OU private_key requis (l'un des deux, jamais
    les deux). is_create=False (update) : les deux optionnels (vide = ce
    champ ne change pas) — SAUF si auth_method CHANGE par rapport a
    current_auth_method : un switch de methode sans le secret correspondant
    laisserait un etat incoherent (type ssh_key, coffre encore sur l'ancien
    mot de passe) -> requis comme a la creation dans ce cas precis."""
    auth_method = data.get('auth_method')
    if auth_method is not None and auth_method not in _AUTH_METHODS:
        return None, None, None, None, "auth_method invalide (password ou ssh_key)"
    effective_method = auth_method or current_auth_method or 'password'
    method_switch = auth_method is not None and current_auth_method is not None \
        and auth_method != current_auth_method
    require_secret = is_create or method_switch

    password = data.get('password') or ''
    private_key = (data.get('private_key') or '').strip()
    passphrase = data.get('passphrase') or ''

    if password and private_key:
        return None, None, None, None, "password et private_key sont mutuellement exclusifs"

    if effective_method == 'ssh_key':
        if require_secret and not private_key:
            return None, None, None, None, "private_key requis pour auth_method=ssh_key"
        if private_key and 'PRIVATE KEY' not in private_key:
            return None, None, None, None, "private_key ne ressemble pas a une cle PEM"
        if password:
            return None, None, None, None, "password fourni pour auth_method=ssh_key"
    else:
        if require_secret and not password:
            return None, None, None, None, "password requis pour auth_method=password"
        if private_key:
            return None, None, None, None, "private_key fourni pour auth_method=password"

    return auth_method, (password or None), (private_key or None), (passphrase or None), None


@credentials_v3_bp.route('/users/me/credentials/accounts', methods=['GET'])
@verify_user_header
def list_accounts():
    username = request.username
    try:
        return jsonify({'credentials': store.list_accounts(username)}), 200
    except Exception:
        logger.exception("Erreur list_accounts")
        return error_response("Internal server error", 500)


@credentials_v3_bp.route('/users/me/credentials/accounts', methods=['POST'])
@verify_user_header
def create_account():
    username = request.username
    data = request.get_json() or {}
    label = (data.get('label') or '').strip()
    login = (data.get('login') or '').strip()

    if not label or not login:
        return error_response("label et login requis", 400)
    if not _LABEL_RE.match(label) or _reserved(label):
        return error_response("Libelle invalide ou reserve", 400)

    auth_method, password, private_key, passphrase, err = _validate_secret(data, is_create=True)
    if err:
        return error_response(err, 400)

    ttl, err = _validate_ttl(data.get('expires_in_hours'), get_effective_ttl_hours())
    if err:
        return error_response(err, 400)
    tags, err = _validate_tags(data.get('tags'))
    if err:
        return error_response(err, 400)

    try:
        acc = store.create_account(username, label, login, password, ttl, tags=tags,
                                    auth_method=auth_method or 'password',
                                    private_key=private_key, passphrase=passphrase)
        return jsonify({'credential': acc}), 201
    except psycopg2.IntegrityError:
        return error_response(f"Un identifiant nomme '{label}' existe deja", 409)
    except Exception:
        logger.exception("Erreur create_account")
        return error_response("Internal server error", 500)


@credentials_v3_bp.route('/users/me/credentials/accounts/<int:account_id>', methods=['PUT'])
@verify_user_header
def update_account(account_id):
    username = request.username
    data = request.get_json() or {}

    kwargs = {}
    if 'label' in data:
        label = (data.get('label') or '').strip()
        if not label or not _LABEL_RE.match(label) or _reserved(label):
            return error_response("Libelle invalide ou reserve", 400)
        kwargs['label'] = label
    if 'login' in data:
        login = (data.get('login') or '').strip()
        if not login:
            return error_response("login ne peut pas etre vide", 400)
        kwargs['login'] = login

    # Le fetch de la methode ACTUELLE ne se fait QUE si la requete touche au
    # secret : sinon inutile (le "compte introuvable" est deja gere par le
    # 404 sur le retour de store.update_account ci-dessous), et evite un
    # aller-retour DB de plus sur une simple modif de libelle/tags/TTL.
    if 'password' in data or 'private_key' in data or 'auth_method' in data:
        current = store.get_account(username, account_id)
        if not current:
            return error_response("Identifiant introuvable", 404)
        auth_method, password, private_key, passphrase, err = _validate_secret(
            data, is_create=False, current_auth_method=current['auth_method'])
        if err:
            return error_response(err, 400)
        if auth_method is not None:
            kwargs['auth_method'] = auth_method
        if password is not None:
            kwargs['password'] = password
        if private_key is not None:
            kwargs['private_key'] = private_key
            kwargs['passphrase'] = passphrase or ''

    if 'expires_in_hours' in data:
        ttl, err = _validate_ttl(data.get('expires_in_hours'), None)
        if err:
            return error_response(err, 400)
        kwargs['expires_in_hours'] = ttl
    if 'tags' in data:
        tags, err = _validate_tags(data.get('tags'))
        if err:
            return error_response(err, 400)
        kwargs['tags'] = tags

    try:
        acc = store.update_account(username, account_id, **kwargs)
        if not acc:
            return error_response("Identifiant introuvable", 404)
        return jsonify({'credential': acc}), 200
    except psycopg2.IntegrityError:
        return error_response("Libelle deja utilise", 409)
    except Exception:
        logger.exception("Erreur update_account")
        return error_response("Internal server error", 500)


@credentials_v3_bp.route('/users/me/credentials/accounts/<int:account_id>', methods=['DELETE'])
@verify_user_header
def delete_account(account_id):
    username = request.username
    try:
        if not store.delete_account(username, account_id):
            return error_response("Identifiant introuvable", 404)
        return '', 204
    except Exception:
        logger.exception("Erreur delete_account")
        return error_response("Internal server error", 500)
