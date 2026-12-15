#!/usr/bin/env python3
"""credential_store — Couche de stockage credential sur le modele v3.

Toutes les operations de credential (defaut, par-connexion, nommes, resolution
au lancement) sont servies par les 3 tables v3 :
  - pomeguac_credential_account  : identite chiffree (login + password GCM)
  - pomeguac_credential_binding  : preference utilisateur (compte <-> connexion)
  - pomeguac_connection_ownership : preuve de clone personnel modifiable

Les routes (connections.py, credentials.py, launch.py) gardent TOUTE leur
logique Guacamole (etats UI, dossiers, clone, anti-IDOR, requires_clone) ; seul
le STOCKAGE du credential transite desormais par ce module au lieu de la table
legacy user_connection_credentials.

Conforme README.md / MIGRATION-V3.md :
  - aucune ecriture du mot de passe dans une connexion partagee (le launch
    injecte a la volee via JSON Auth token) ;
  - une connexion n'est modifiable que si elle a une ownership (clone perso).

Les comptes "credential_account" sont identifies par leur label (unique par
utilisateur) :
  - DEFAULT_LABEL ('AD principal')        : credential AD par defaut ;
  - 'connection-<id>' / 'connection-<src>-<id>' : credential propre a une
    connexion (toujours appuye par un binding) ;
  - tout autre label                      : credential nomme (admins).
"""

import logging

import json

import psycopg2
from psycopg2.extras import RealDictCursor

import openbao_store
from db import get_db_connection, get_guacamole_connection, get_all_db_sources, get_effective_ttl_hours

logger = logging.getLogger(__name__)

# Label reserve du credential AD par defaut (aligne sur migrate-v3-data.sql).
DEFAULT_LABEL = 'AD principal'
# Labels non listables comme "credentials nommes".
_DEFAULT_ALIASES = (DEFAULT_LABEL, 'default')


def _per_connection_label(source, connection_id):
    """Label du compte propre a une connexion (aligne migration pour 'local')."""
    if source == 'local':
        return f"connection-{connection_id}"
    return f"connection-{source}-{connection_id}"


def _is_named_label(label):
    """Un compte est 'nomme' s'il n'est ni le defaut ni un compte per-connexion."""
    if label in _DEFAULT_ALIASES:
        return False
    # Labels techniques issus de la migration v2->v3 (per-connexion / imports).
    if label.startswith('connection-') or label.startswith('imported-'):
        return False
    return True


# ---------------------------------------------------------------------------
# Acces bas niveau credential_account (base locale : les tables v3 y vivent)
# ---------------------------------------------------------------------------

# TTL par compte. Convention : expires_in_hours = 0 => "jamais" (compte de
# service longue duree) -> expires_at NULL et is_valid toujours vrai (jamais
# bloque au lancement). Sinon expiration glissante depuis updated_at.
_ACCOUNT_COLS = """
    id, owner_username, label, login, encrypted_password, encryption_nonce,
    expires_in_hours, is_active, updated_at, cred_type, tags, auth_method,
    CASE WHEN expires_in_hours = 0 THEN NULL
         ELSE (updated_at + (expires_in_hours || ' hours')::INTERVAL) END AS expires_at,
    CASE WHEN expires_in_hours = 0 THEN TRUE
         ELSE (updated_at + (expires_in_hours || ' hours')::INTERVAL) > CURRENT_TIMESTAMP END AS is_valid
"""


def _fetch_account_by_id(cur, account_id):
    cur.execute(
        f"SELECT {_ACCOUNT_COLS} FROM pomeguac_credential_account WHERE id = %s",
        (account_id,),
    )
    return cur.fetchone()


def _fetch_account_by_label(cur, username, label):
    cur.execute(
        f"""SELECT {_ACCOUNT_COLS} FROM pomeguac_credential_account
            WHERE owner_username = %s AND label = %s AND is_active = TRUE""",
        (username, label),
    )
    return cur.fetchone()


def _store_secret(username, account_id, login, password, ttl_hours, private_key='', passphrase=''):
    """Écrit le secret dans le coffre PUIS y pose sa rétention.

    Un seul point de passage pour les deux opérations : un secret écrit sans
    `delete_version_after` resterait dans OpenBao indéfiniment, ce qui est
    exactement le défaut qu'on corrige. Le TTL du compte EST la durée de
    rétention du secret — il ne prétend rien sur la validité AD du mot de passe.

    ORDRE CRITIQUE — la rétention est posée AVANT l'écriture. La doc OpenBao le
    dit et le test le confirme : « Changes to delete-version-after apply to new
    versions ». Metadonnée d'abord puis écriture -> la version reçoit son
    `deletion_time` ; l'ordre inverse laisse la version fraîchement écrite SANS
    échéance, donc conservée indéfiniment — le défaut qu'on croyait corriger.
    Effet de bord favorable : si la pose de rétention échoue (policy absente),
    aucun secret n'est écrit.

    `private_key`/`passphrase` : vides par défaut (comptes password, dont le
    compte par défaut "AD principal" — jamais concerné par la clé SSH).
    """
    openbao_store.set_retention(username, str(account_id), ttl_hours)
    openbao_store.put_cred(username, str(account_id), login, password,
                            private_key=private_key, passphrase=passphrase)


def _upsert_account(cur, username, label, login, password, ttl_hours):
    """Cree/reactive un compte (par owner+label) et renvoie sa ligne complete.

    Le SECRET (mot de passe) va dans OpenBao (secret/data/users/<owner>/creds/<id>) ;
    les colonnes encrypted_password/encryption_nonce (NOT NULL) sont neutralisees
    a '' — OpenBao EST le coffre, plus de chiffrement applicatif. put_cred est
    appele DANS la transaction : s'il leve, le rollback annule aussi l'INSERT."""
    # Plafond TTL impose par la politique, UNIFORME pour TOUS les types de compte :
    # un TTL choisi > max (ou 0 = "jamais") est ramene a la duree max de la page
    # « Politique TTL » (get_effective_ttl_hours). On conserve le choix PAR COMPTE
    # (anticipe un futur changement de politique) mais le plafond est impose cote
    # serveur, pas seulement masque au front. _max falsy (policy "jamais") = pas de plafond.
    try:
        _max = get_effective_ttl_hours()
    except Exception:
        _max = 0
    if _max and (ttl_hours is None or ttl_hours == 0 or ttl_hours > _max):
        ttl_hours = _max
    cur.execute(
        """
        INSERT INTO pomeguac_credential_account
            (owner_username, label, login, encrypted_password, encryption_nonce,
             expires_in_hours, is_active)
        VALUES (%s, %s, %s, '', '', %s, TRUE)
        ON CONFLICT (owner_username, label) DO UPDATE SET
            login = EXCLUDED.login,
            expires_in_hours = EXCLUDED.expires_in_hours,
            is_active = TRUE,
            updated_at = CURRENT_TIMESTAMP
        RETURNING id
        """,
        (username, label, login, ttl_hours),
    )
    account_id = cur.fetchone()['id']
    row = _fetch_account_by_id(cur, account_id)
    _store_secret(username, account_id, login, password, row['expires_in_hours'])
    return row


def _update_account_secret(cur, username, account_id, login, password):
    cur.execute(
        """
        UPDATE pomeguac_credential_account
        SET login = %s, is_active = TRUE, updated_at = CURRENT_TIMESTAMP
        WHERE id = %s
        """,
        (login, account_id),
    )
    row = _fetch_account_by_id(cur, account_id)
    _store_secret(username, account_id, login, password, row['expires_in_hours'])
    return row


def _get_binding(cur, username, source, connection_id):
    cur.execute(
        """SELECT id, credential_account_id FROM pomeguac_credential_binding
           WHERE owner_username = %s AND source = %s AND connection_id = %s""",
        (username, source, connection_id),
    )
    return cur.fetchone()


def _upsert_binding(cur, username, source, connection_id, account_id, binding_type='explicit'):
    cur.execute(
        """
        INSERT INTO pomeguac_credential_binding
            (owner_username, source, connection_id, credential_account_id, binding_type)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (owner_username, source, connection_id) DO UPDATE SET
            credential_account_id = EXCLUDED.credential_account_id,
            binding_type = EXCLUDED.binding_type,
            updated_at = CURRENT_TIMESTAMP
        """,
        (username, source, connection_id, account_id, binding_type),
    )


# ---------------------------------------------------------------------------
# Credential par DEFAUT
# ---------------------------------------------------------------------------

def get_default(username):
    """Renvoie le compte par defaut (dict avec is_valid/expires_at) ou None."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            return _fetch_account_by_label(cur, username, DEFAULT_LABEL)
    finally:
        conn.close()


def get_default_decrypted(username):
    """(login, password_clair) du compte par defaut, ou (None, None)."""
    acc = get_default(username)
    if not acc:
        return None, None
    sec = openbao_store.get_cred(username, str(acc['id']))
    return acc['login'], (sec or {}).get('password')


def save_default(username, login, password):
    """Cree/met a jour le credential AD par defaut. Renvoie le login stocke."""
    ttl = get_effective_ttl_hours()
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            _upsert_account(cur, username, DEFAULT_LABEL, login, password, ttl)
        conn.commit()
        return login
    finally:
        conn.close()


def delete_default(username):
    """Desactive le credential par defaut et purge ses bindings 'default'.
    Renvoie True si une ligne touchee."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            acc = _fetch_account_by_label(cur, username, DEFAULT_LABEL)
            if not acc:
                return False
            cur.execute(
                "DELETE FROM pomeguac_credential_binding WHERE credential_account_id = %s",
                (acc['id'],),
            )
            cur.execute(
                "UPDATE pomeguac_credential_account SET is_active = FALSE WHERE id = %s",
                (acc['id'],),
            )
            openbao_store.delete_cred(username, str(acc['id']))
        conn.commit()
        return True
    finally:
        conn.close()


def apply_default_to_all(username):
    """Lie le credential par defaut a TOUTES les connexions lisibles par
    l'utilisateur (binding type 'default'), pour que chacune apparaisse 'Pret'
    cote front. Renvoie le nombre de connexions liees. No-op si pas de defaut."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            default_acc = _fetch_account_by_label(cur, username, DEFAULT_LABEL)
            if not default_acc:
                return 0
            # Connexions lisibles (permissions directes UNION via user_group),
            # memes regles que /api/connections (base locale). Ces tables
            # guacamole_* vivent dans la base GUACAMOLE, pas la base portail que
            # pointe `cur` : connexion GUACAMOLE dediee (les bindings, eux,
            # restent ecrits sur la base portail via `cur`).
            gconn = get_guacamole_connection()
            try:
                with gconn.cursor(cursor_factory=RealDictCursor) as gcur:
                    gcur.execute(
                        """
                        SELECT cp.connection_id
                        FROM guacamole_connection_permission cp
                        JOIN guacamole_entity e ON e.entity_id = cp.entity_id
                        WHERE e.name = %s AND e.type = 'USER' AND cp.permission = 'READ'
                        UNION
                        SELECT cp.connection_id
                        FROM guacamole_connection_permission cp
                        JOIN guacamole_entity e ON e.entity_id = cp.entity_id
                        JOIN guacamole_user_group ug ON ug.entity_id = e.entity_id
                        JOIN guacamole_user_group_member ugm ON ugm.user_group_id = ug.user_group_id
                        JOIN guacamole_entity ue ON ue.entity_id = ugm.member_entity_id
                        WHERE ue.name = %s AND ue.type = 'USER' AND cp.permission = 'READ'
                        """,
                        (username, username),
                    )
                    cids = [r['connection_id'] for r in gcur.fetchall()]
            finally:
                gconn.close()
            for cid in cids:
                # Ne pas ecraser un binding explicite existant vers un AUTRE compte.
                existing = _get_binding(cur, username, 'local', cid)
                if existing and existing['credential_account_id'] != default_acc['id']:
                    continue
                _upsert_binding(cur, username, 'local', cid, default_acc['id'], 'default')
        conn.commit()
        return len(cids)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Credential par CONNEXION (binding)
# ---------------------------------------------------------------------------

def save_connection_credential(username, source, connection_id, login, password):
    """Enregistre le credential d'une connexion = compte + binding (v3).

    N'ECRIT PAS dans Guacamole (le launch injecte via token). Met a jour le
    compte deja lie si un binding existe (ex: donnees migrees), sinon cree un
    compte per-connexion + le binding. Renvoie le TTL applique.
    """
    ttl = get_effective_ttl_hours()
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            binding = _get_binding(cur, username, source, connection_id)
            if binding:
                _update_account_secret(cur, username, binding['credential_account_id'], login, password)
            else:
                acc = _upsert_account(
                    cur, username, _per_connection_label(source, connection_id),
                    login, password, ttl,
                )
                _upsert_binding(cur, username, source, connection_id, acc['id'])
        conn.commit()
        return ttl
    finally:
        conn.close()


def delete_connection_credential(username, source, connection_id):
    """Supprime le binding d'une connexion (+ desactive le compte per-connexion
    devenu orphelin). Ne touche pas un compte nomme/defaut partage."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            binding = _get_binding(cur, username, source, connection_id)
            if not binding:
                return False
            account_id = binding['credential_account_id']
            cur.execute(
                """DELETE FROM pomeguac_credential_binding
                   WHERE owner_username = %s AND source = %s AND connection_id = %s""",
                (username, source, connection_id),
            )
            # Desactiver le compte uniquement s'il est per-connexion ET plus
            # reference par aucun autre binding.
            acc = _fetch_account_by_id(cur, account_id)
            if acc and acc['label'].startswith('connection-'):
                cur.execute(
                    "SELECT 1 FROM pomeguac_credential_binding WHERE credential_account_id = %s LIMIT 1",
                    (account_id,),
                )
                if not cur.fetchone():
                    cur.execute(
                        "UPDATE pomeguac_credential_account SET is_active = FALSE WHERE id = %s",
                        (account_id,),
                    )
                    openbao_store.delete_cred(username, str(account_id))
        conn.commit()
        return True
    finally:
        conn.close()


def purge_connection(source, connection_id):
    """Supprime bindings + ownership lies a une connexion (suppression de la
    connexion Guacamole). Best-effort, tous utilisateurs confondus."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM pomeguac_credential_binding WHERE source = %s AND connection_id = %s",
                (source, connection_id),
            )
            cur.execute(
                "DELETE FROM pomeguac_connection_ownership WHERE source = %s AND connection_id = %s",
                (source, connection_id),
            )
        conn.commit()
    finally:
        conn.close()


def connection_ids_with_credential(username):
    """Ensemble des connection_id (toutes sources) pour lesquels l'utilisateur a
    un binding actif. Sert au flag has_credential de /api/connections."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT b.connection_id
                FROM pomeguac_credential_binding b
                JOIN pomeguac_credential_account a ON a.id = b.credential_account_id
                WHERE b.owner_username = %s AND a.is_active = TRUE
                """,
                (username,),
            )
            return {row['connection_id'] for row in cur.fetchall()}
    finally:
        conn.close()


def has_default(username):
    """True si l'utilisateur a un credential par defaut actif."""
    return get_default(username) is not None


# ---------------------------------------------------------------------------
# Listes / lecture (format compat front)
# ---------------------------------------------------------------------------

def _connection_names_for(source, connection_ids):
    """Map connection_id -> (connection_name, protocol) depuis la base de la
    source donnee. Best-effort (source injoignable -> map vide)."""
    if not connection_ids:
        return {}
    db_info = None
    for src in get_all_db_sources():
        if src['name'] == source:
            db_info = src['db_info']
            break
    conn = None
    try:
        conn = get_db_connection(db_info)
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """SELECT connection_id, connection_name, protocol
                   FROM guacamole_connection WHERE connection_id = ANY(%s)""",
                (list(connection_ids),),
            )
            return {r['connection_id']: (r['connection_name'], r['protocol']) for r in cur.fetchall()}
    except Exception as e:
        logger.warning(f"_connection_names_for({source}) best-effort: {e}")
        return {}
    finally:
        if conn:
            conn.close()


def list_connection_credentials(username):
    """Liste les credentials par-connexion de l'utilisateur (format /api/credentials).

    Un element par binding actif : { id, connection_id, connection_name,
    protocol, ad_login, updated_at, expires_in_hours, expires_at, is_valid,
    source }.
    """
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT b.connection_id, b.source,
                       a.id, a.login AS ad_login, a.expires_in_hours, a.updated_at,
                       CASE WHEN a.expires_in_hours = 0 THEN NULL
                            ELSE (a.updated_at + (a.expires_in_hours || ' hours')::INTERVAL) END AS expires_at,
                       CASE WHEN a.expires_in_hours = 0 THEN TRUE
                            ELSE (a.updated_at + (a.expires_in_hours || ' hours')::INTERVAL) > CURRENT_TIMESTAMP END AS is_valid
                FROM pomeguac_credential_binding b
                JOIN pomeguac_credential_account a ON a.id = b.credential_account_id
                WHERE b.owner_username = %s AND a.is_active = TRUE
                """,
                (username,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    # Resoudre les noms de connexion par source.
    by_source = {}
    for r in rows:
        by_source.setdefault(r['source'], set()).add(r['connection_id'])
    names = {}
    for source, cids in by_source.items():
        names[source] = _connection_names_for(source, cids)

    out = []
    for r in rows:
        name, proto = names.get(r['source'], {}).get(r['connection_id'], (None, None))
        out.append({
            'id': r['id'],
            'connection_id': r['connection_id'],
            'connection_name': name,
            'protocol': proto,
            'ad_login': r['ad_login'],
            'updated_at': r['updated_at'].isoformat() if r['updated_at'] else None,
            'expires_in_hours': r['expires_in_hours'],
            'expires_at': r['expires_at'].isoformat() if r['expires_at'] else None,
            'is_valid': bool(r['is_valid']) if r['is_valid'] is not None else None,
            'source': r['source'],
        })
    out.sort(key=lambda c: (c.get('connection_name') or ''))
    return out


def get_connection_credential(username, source, connection_id):
    """Detail du credential d'une connexion (ou None)."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            binding = _get_binding(cur, username, source, connection_id)
            if not binding:
                return None
            acc = _fetch_account_by_id(cur, binding['credential_account_id'])
            if not acc or not acc['is_active']:
                return None
    finally:
        conn.close()

    names = _connection_names_for(source, {connection_id})
    name, _proto = names.get(connection_id, (None, None))
    return {
        'id': acc['id'],
        'connection_id': connection_id,
        'connection_name': name,
        'ad_login': acc['login'],
        'is_valid': bool(acc['is_valid']) if acc['is_valid'] is not None else None,
        'updated_at': acc['updated_at'].isoformat() if acc['updated_at'] else None,
        'expires_at': acc['expires_at'].isoformat() if acc['expires_at'] else None,
        'source': source,
    }


# ---------------------------------------------------------------------------
# Credentials NOMMES (comptes hors defaut/per-connexion)
# ---------------------------------------------------------------------------

def list_named(username):
    """Liste les credentials nommes : [{id, name, ad_login, updated_at}]."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """SELECT id, label, login, updated_at
                   FROM pomeguac_credential_account
                   WHERE owner_username = %s AND is_active = TRUE
                   ORDER BY label""",
                (username,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        if not _is_named_label(r['label']):
            continue
        out.append({
            'id': r['id'],
            'name': r['label'],
            'ad_login': r['login'],
            'updated_at': r['updated_at'].isoformat() if r['updated_at'] else None,
        })
    return out


def save_named(username, name, login, password):
    """Cree/met a jour un credential nomme (label = name). Renvoie son id."""
    ttl = get_effective_ttl_hours()
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            acc = _upsert_account(cur, username, name, login, password, ttl)
        conn.commit()
        return acc['id']
    finally:
        conn.close()


def get_named_decrypted(username, cred_id):
    """(login, password_clair) d'un credential nomme par id, ou (None, None)."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """SELECT id, label, login
                   FROM pomeguac_credential_account
                   WHERE id = %s AND owner_username = %s AND is_active = TRUE""",
                (cred_id, username),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row or not _is_named_label(row['label']):
        return None, None
    sec = openbao_store.get_cred(username, str(row['id']))
    return row['login'], (sec or {}).get('password')


def delete_named(username, cred_id):
    """Desactive un credential nomme (et ses bindings). Renvoie son nom ou None."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """SELECT label FROM pomeguac_credential_account
                   WHERE id = %s AND owner_username = %s AND is_active = TRUE""",
                (cred_id, username),
            )
            row = cur.fetchone()
            if not row or not _is_named_label(row['label']):
                return None
            cur.execute(
                "UPDATE pomeguac_credential_account SET is_active = FALSE WHERE id = %s",
                (cred_id,),
            )
            cur.execute(
                "DELETE FROM pomeguac_credential_binding WHERE credential_account_id = %s",
                (cred_id,),
            )
            openbao_store.delete_cred(username, str(cred_id))
        conn.commit()
        return row['label']
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Comptes credential ("Mes identifiants") — vue unifiee defaut + nommes
# ---------------------------------------------------------------------------

def _parse_tags(row):
    """Liste de tags [{'label','color'}]. Migration-au-read : si la colonne JSON
    'tags' est vide mais l'ancien 'cred_type' est present, on l'expose comme un
    tag unique (couleur neutre)."""
    raw = row.get('tags')
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [t for t in parsed if isinstance(t, dict) and t.get('label')]
        except (ValueError, TypeError):
            pass
    legacy = row.get('cred_type')
    if legacy:
        return [{'label': legacy, 'color': 'neutral'}]
    return []


def _account_to_dict(row):
    return {
        'id': row['id'],
        'label': row['label'],
        'login': row['login'],
        'expires_in_hours': row['expires_in_hours'],
        'expires_at': row['expires_at'].isoformat() if row['expires_at'] else None,
        'is_valid': bool(row['is_valid']) if row['is_valid'] is not None else None,
        'is_default': row['label'] == DEFAULT_LABEL,
        'updated_at': row['updated_at'].isoformat() if row['updated_at'] else None,
        'tags': _parse_tags(row),
        'auth_method': row['auth_method'],
    }


def list_accounts(username):
    """Comptes credential visibles de l'utilisateur (defaut + nommes), hors
    comptes techniques per-connexion ('connection-*' / 'imported-*'). Defaut
    en tete."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""SELECT {_ACCOUNT_COLS} FROM pomeguac_credential_account
                    WHERE owner_username = %s AND is_active = TRUE
                    ORDER BY (label = %s) DESC, label""",
                (username, DEFAULT_LABEL),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    return [_account_to_dict(r) for r in rows
            if r['label'] == DEFAULT_LABEL or _is_named_label(r['label'])]


def get_account(username, account_id):
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""SELECT {_ACCOUNT_COLS} FROM pomeguac_credential_account
                    WHERE id = %s AND owner_username = %s AND is_active = TRUE""",
                (account_id, username),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    return _account_to_dict(row) if row else None


def create_account(username, label, login, password, expires_in_hours, tags=None,
                    auth_method='password', private_key=None, passphrase=None):
    """Cree un compte credential.

    La contrainte d'unicite (owner_username, label) s'applique AUSSI aux comptes
    soft-deletes (is_active = FALSE). Un INSERT brut echouerait donc en doublon
    contre un compte supprime qui n'apparait plus dans la liste -> faux 409
    "existe deja" pour un libelle pourtant libre cote utilisateur.

    On REACTIVE donc un compte inactif portant le meme libelle (ON CONFLICT ...
    DO UPDATE ... WHERE is_active = FALSE) : ecrasement du secret/TTL/tag, remise
    a is_active = TRUE. Si le conflit porte sur un compte ACTIF, la clause WHERE
    bloque l'update -> aucune ligne retournee -> vrai doublon -> IntegrityError
    (gere en 409 par la route).

    auth_method='password' (defaut) ou 'ssh_key' — mutuellement exclusif,
    valide par la route (credentials_v3.py). Assertion ici en defense en
    profondeur : un appelant qui violerait l'exclusivite est un bug appelant,
    pas une entree utilisateur (deja filtree en amont)."""
    if auth_method == 'ssh_key' and password:
        raise ValueError("auth_method='ssh_key' incompatible avec password")
    tags_json = json.dumps(tags or [])
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""INSERT INTO pomeguac_credential_account
                    (owner_username, label, login, encrypted_password, encryption_nonce,
                     expires_in_hours, tags, auth_method, is_active)
                    VALUES (%s, %s, %s, '', '', %s, %s, %s, TRUE)
                    ON CONFLICT (owner_username, label) DO UPDATE SET
                        login = EXCLUDED.login,
                        expires_in_hours = EXCLUDED.expires_in_hours,
                        tags = EXCLUDED.tags,
                        auth_method = EXCLUDED.auth_method,
                        is_active = TRUE,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE pomeguac_credential_account.is_active = FALSE
                    RETURNING {_ACCOUNT_COLS}""",
                (username, label, login, expires_in_hours, tags_json, auth_method),
            )
            row = cur.fetchone()
            if row is not None:
                _store_secret(username, row['id'], login, password, row['expires_in_hours'],
                               private_key=private_key or '', passphrase=passphrase or '')
        conn.commit()
        if row is None:
            # Conflit sur un compte ACTIF -> vrai doublon de libelle.
            raise psycopg2.IntegrityError(f"label '{label}' deja actif pour cet utilisateur")
        return _account_to_dict(row)
    finally:
        conn.close()


def update_account(username, account_id, label=None, login=None, password=None,
                   expires_in_hours=None, tags=None,
                   auth_method=None, private_key=None, passphrase=None):
    """Met a jour un compte (champs optionnels). Renvoie le compte ou None si
    introuvable/pas le proprietaire. Leve IntegrityError si nouveau label pris.

    auth_method=None => methode inchangee. Fourni, il remplace la colonne ;
    l'exclusivite avec le secret fourni est validee par la route en amont
    (meme discipline que create_account)."""
    if auth_method == 'ssh_key' and password:
        raise ValueError("auth_method='ssh_key' incompatible avec password")
    sets, params = [], []
    if label is not None:
        sets.append("label = %s"); params.append(label)
    if login is not None:
        sets.append("login = %s"); params.append(login)
    if expires_in_hours is not None:
        sets.append("expires_in_hours = %s"); params.append(expires_in_hours)
    if tags is not None:
        sets.append("tags = %s"); params.append(json.dumps(tags))
    if auth_method is not None:
        sets.append("auth_method = %s"); params.append(auth_method)
    sets.append("updated_at = CURRENT_TIMESTAMP")
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""UPDATE pomeguac_credential_account SET {', '.join(sets)}
                    WHERE id = %s AND owner_username = %s AND is_active = TRUE
                    RETURNING {_ACCOUNT_COLS}""",
                params + [account_id, username],
            )
            row = cur.fetchone()
            # Le secret (mot de passe OU cle) va dans OpenBao, jamais en base.
            # _store_secret REECRIT LE DOCUMENT ENTIER : changer la passphrase
            # SEULE (sans renvoyer private_key) l'effacerait avec elle -> pas
            # de trigger sur passphrase seule. Renvoyer private_key a chaque
            # changement de passphrase (meme discipline que "vide = inchange"
            # pour le mot de passe, etendue a la paire cle+passphrase).
            if row is not None and (password is not None or private_key is not None):
                _store_secret(username, row['id'], row['login'],
                               password if password is not None else '',
                               row['expires_in_hours'],
                               private_key=private_key or '', passphrase=passphrase or '')
        conn.commit()
        return _account_to_dict(row) if row else None
    finally:
        conn.close()


def delete_account(username, account_id):
    """Desactive un compte + supprime ses bindings. Renvoie True si touche."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE pomeguac_credential_account SET is_active = FALSE
                   WHERE id = %s AND owner_username = %s AND is_active = TRUE""",
                (account_id, username),
            )
            touched = cur.rowcount
            if touched:
                cur.execute(
                    "DELETE FROM pomeguac_credential_binding WHERE credential_account_id = %s",
                    (account_id,),
                )
                openbao_store.delete_cred(username, str(account_id))
        conn.commit()
        return touched > 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Binding : compte choisi par connexion (pour le selecteur "Compte utilise")
# ---------------------------------------------------------------------------

def get_bound_credentials(username, connection_ids, source='local'):
    """Map connection_id -> {id, label, is_valid} du compte lie par
    l'utilisateur pour ces connexions (source donnee). Pour piloter le
    selecteur + le bouton Lancer cote front (user ET admin = l'appelant)."""
    if not connection_ids:
        return {}
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT b.connection_id, a.id, a.label, a.login,
                       CASE WHEN a.expires_in_hours = 0 THEN TRUE
                            ELSE (a.updated_at + (a.expires_in_hours || ' hours')::INTERVAL) > CURRENT_TIMESTAMP
                       END AS is_valid
                FROM pomeguac_credential_binding b
                JOIN pomeguac_credential_account a ON a.id = b.credential_account_id
                WHERE b.owner_username = %s AND b.source = %s
                  AND b.connection_id = ANY(%s) AND a.is_active = TRUE
                """,
                (username, source, list(connection_ids)),
            )
            return {r['connection_id']: {
                'id': r['id'], 'label': r['label'], 'login': r['login'],
                'is_valid': bool(r['is_valid']) if r['is_valid'] is not None else None,
            } for r in cur.fetchall()}
    finally:
        conn.close()


def set_binding(username, source, connection_id, account_id):
    """Associe un compte (appartenant a l'utilisateur) a une connexion.
    Renvoie False si le compte n'existe pas / pas le proprietaire."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """SELECT 1 FROM pomeguac_credential_account
                   WHERE id = %s AND owner_username = %s AND is_active = TRUE""",
                (account_id, username),
            )
            if not cur.fetchone():
                return False
            _upsert_binding(cur, username, source, connection_id, account_id, 'explicit')
        conn.commit()
        return True
    finally:
        conn.close()


def clear_binding(username, source, connection_id):
    """Retire l'association compte<->connexion (le launch retombera sur le defaut)."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """DELETE FROM pomeguac_credential_binding
                   WHERE owner_username = %s AND source = %s AND connection_id = %s""",
                (username, source, connection_id),
            )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Ownership (preuve de clone personnel modifiable)
# ---------------------------------------------------------------------------

def create_ownership(source, connection_id, owner_username, origin_source=None,
                     origin_template_id=None, created_by=None):
    """Enregistre une ownership 'personal_clone' (idempotent par (source,
    connection_id)). Pose la garde de modification du modele v3."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO pomeguac_connection_ownership
                    (source, connection_id, owner_username, origin_source,
                     origin_template_id, ownership_type, created_by)
                VALUES (%s, %s, %s, %s, %s, 'personal_clone', %s)
                ON CONFLICT (source, connection_id) DO NOTHING
                """,
                (source, connection_id, owner_username, origin_source,
                 origin_template_id, created_by),
            )
        conn.commit()
    finally:
        conn.close()


def is_owner(owner_username, source, connection_id):
    """True si owner_username est le proprietaire (clone personnel) de la connexion.
    Sert a autoriser l'edition de ses propres connexions (PUT params cosmetiques)."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT 1 FROM pomeguac_connection_ownership
                   WHERE source = %s AND connection_id = %s AND owner_username = %s
                   LIMIT 1""",
                (source, connection_id, owner_username),
            )
            return cur.fetchone() is not None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Resolution au LANCEMENT
# ---------------------------------------------------------------------------

def resolve_for_launch(username, source, connection_id, account_id=None):
    """Resout le credential a injecter pour lancer. Renvoie un dict deja
    DECHIFFRE : { account_id, label, auth_method, ad_login, password,
    has_password, private_key, passphrase, has_private_key, expires_in_hours,
    is_valid, expires_at } ou None.

    - account_id fourni (picker au lancement) : ce compte PRECIS, qui DOIT
      appartenir a l'utilisateur (anti-IDOR). None sinon.
    - account_id absent : binding explicite sur la connexion, sinon defaut.

    IMPORTANT : password/private_key viennent d'OpenBao (le coffre). Vides si
    le secret n'existe pas (compte SQLite sans secret coffre) OU si le compte
    est de l'autre methode (un compte password a toujours private_key=''). On
    expose has_password/has_private_key -> le launch DOIT refuser bruyamment
    si aucun des deux (pas d'injection silencieuse de vide). Le TTL SQLite
    (is_valid) ne garantit PAS la presence du secret : has_password/
    has_private_key font foi cote coffre."""
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            acc = None
            if account_id:
                a = _fetch_account_by_id(cur, account_id)
                if a and a['owner_username'] == username and a['is_active']:
                    acc = a
                else:
                    return None  # compte inconnu / pas le proprietaire / inactif
            else:
                binding = _get_binding(cur, username, source, connection_id)
                if binding:
                    acc = _fetch_account_by_id(cur, binding['credential_account_id'])
                if not acc or not acc['is_active']:
                    acc = _fetch_account_by_label(cur, username, DEFAULT_LABEL)
                if not acc or not acc['is_active']:
                    return None
    finally:
        conn.close()

    sec = openbao_store.get_cred(username, str(acc['id'])) or {}
    password = sec.get('password') or ''
    private_key = sec.get('private_key') or ''
    passphrase = sec.get('passphrase') or ''
    return {
        'account_id': acc['id'],
        'label': acc['label'],
        'auth_method': acc['auth_method'],
        'ad_login': acc['login'],
        'password': password,
        'has_password': bool(password),
        'private_key': private_key,
        'passphrase': passphrase,
        'has_private_key': bool(private_key),
        'expires_in_hours': acc['expires_in_hours'],
        'is_valid': bool(acc['is_valid']) if acc['is_valid'] is not None else None,
        'expires_at': acc['expires_at'].isoformat() if acc['expires_at'] else None,
    }


# ---------------------------------------------------------------------------
# Purge des secrets echus (retention)
# ---------------------------------------------------------------------------

def purge_expired_secrets(apply=False):
    """Detruit DEFINITIVEMENT le secret des comptes dont le TTL est depasse.

    Deuxieme couche de la retention, complementaire du `delete_version_after`
    pose par _store_secret :
      - le coffre perime la version a l'echeance (soft delete) : le portail ne
        peut deja plus rejouer le mot de passe ;
      - cette purge appelle delete_cred (DELETE sur metadata/), qui DETRUIT
        toutes les versions. Irreversible, c'est le but : la donnee ne doit plus
        exister passe le TTL.

    Le COMPTE n'est pas supprime : label, login, tags et bindings survivent. Seul
    le secret disparait -> au prochain lancement, launch.py repond 409
    credential_no_password et l'utilisateur ressaisit son mot de passe.

    Les comptes a TTL 0 ("jamais") sont hors perimetre par construction.

    apply=False (defaut) : simulation, aucune ecriture dans le coffre.
    Renvoie {'apply', 'purged': [ {id, owner, label, expires_at} ], 'errors': [...]}
    """
    purged, errors = [], []
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT id, owner_username, label,
                       updated_at + (expires_in_hours || ' hours')::INTERVAL AS expires_at
                FROM pomeguac_credential_account
                WHERE is_active = TRUE
                  AND expires_in_hours > 0
                  AND updated_at + (expires_in_hours || ' hours')::INTERVAL <= CURRENT_TIMESTAMP
                ORDER BY owner_username, id
            """)
            rows = cur.fetchall()
    finally:
        conn.close()

    for r in rows:
        item = {
            'account_id': r['id'],
            'owner_username': r['owner_username'],
            'label': r['label'],
            'expires_at': r['expires_at'].isoformat() if r['expires_at'] else None,
        }
        if not apply:
            purged.append(item)
            continue
        try:
            openbao_store.delete_cred(r['owner_username'], str(r['id']))
            purged.append(item)
            logger.info("purge retention: secret detruit compte=%s owner=%s label=%s",
                        r['id'], r['owner_username'], r['label'])
        except Exception as e:
            errors.append(dict(item, error=str(e)))
            logger.warning("purge retention: echec compte=%s owner=%s: %s",
                           r['id'], r['owner_username'], e)

    return {'apply': bool(apply), 'purged': purged, 'errors': errors}
