#!/usr/bin/env python3
"""Helpers de manipulation du schema Guacamole (connexions, groupes, permissions)
+ generation du token JSON Auth pour lancement direct."""

import base64
import hashlib
import hmac
import json
import logging
import os
import time

import requests

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from config import (TEMPLATES_GROUP_NAME, PACKS_GROUP_NAME, RDWEB_GROUP_NAME,
                    BASE_MODELES_GROUP_NAME,
                    SPECIFIQUE_GROUP_NAME, USERS_PARENT_GROUP,
                    GUACAMOLE_INTERNAL_URL, GUAC_ADMIN_USERNAME,
                    GUAC_ADMIN_PASSWORD, GUAC_DATASOURCE)

logger = logging.getLogger(__name__)


def update_single_connection(cur, connection_id: int, ad_login: str, password: str):
    """Met a jour une seule connexion Guacamole avec username ET password"""
    logger.info(f"Mise a jour connexion {connection_id} avec login {ad_login}")

    params = [
        ('username', ad_login),
        ('password', password),
    ]

    # Ajouter gateway credentials seulement si la connexion utilise un RD Gateway
    cur.execute("""
        SELECT 1 FROM guacamole_connection_parameter
        WHERE connection_id = %s AND parameter_name = 'gateway-hostname'
    """, (connection_id,))
    if cur.fetchone():
        params.extend([
            ('gateway-username', ad_login),
            ('gateway-password', password),
        ])

    for param_name, param_value in params:
        try:
            cur.execute("""
                INSERT INTO guacamole_connection_parameter (connection_id, parameter_name, parameter_value)
                VALUES (%s, %s, %s)
                ON CONFLICT (connection_id, parameter_name) DO UPDATE SET parameter_value = EXCLUDED.parameter_value
            """, (connection_id, param_name, param_value))
            logger.info(f"  - {param_name} = {'***' if 'password' in param_name else param_value}")
        except Exception as e:
            logger.error(f"Erreur insertion {param_name}: {e}")
            raise

    logger.info(f"Connexion {connection_id} mise a jour avec succes")


def set_connection_params(cur, connection_id, params):
    """Upsert un dict {parameter_name: value} dans guacamole_connection_parameter."""
    for name, value in params.items():
        cur.execute("""
            INSERT INTO guacamole_connection_parameter (connection_id, parameter_name, parameter_value)
            VALUES (%s, %s, %s)
            ON CONFLICT (connection_id, parameter_name) DO UPDATE SET parameter_value = EXCLUDED.parameter_value
        """, (connection_id, name, value))


def delete_connection_params(cur, connection_id, names):
    """Supprime une liste de parametres d'une connexion (no-op si absents)."""
    if not names:
        return
    cur.execute(
        "DELETE FROM guacamole_connection_parameter "
        "WHERE connection_id = %s AND parameter_name = ANY(%s)",
        (connection_id, list(names)),
    )


def clear_single_connection(cur, connection_id: int):
    """Vide les credentials d'une connexion Guacamole"""
    try:
        cur.execute("""
            DELETE FROM guacamole_connection_parameter
            WHERE connection_id = %s
            AND parameter_name IN ('username', 'password', 'gateway-username', 'gateway-password')
        """, (connection_id,))
        logger.info(f"Credentials supprimes pour connexion {connection_id}")
    except Exception as e:
        logger.error(f"Erreur clear Guacamole: {e}")
        raise


def _find_root_group_id(cur):
    """Trouve l'ID du groupe racine (ROOT) dans Guacamole.
    Le ROOT group a parent_id IS NULL."""
    cur.execute("""
        SELECT connection_group_id FROM guacamole_connection_group
        WHERE parent_id IS NULL
        LIMIT 1
    """)
    row = cur.fetchone()
    return row['connection_group_id'] if row else None


def _find_templates_group_id(cur):
    """Trouve l'ID du groupe 'Templates' dans Guacamole.
    Retourne None si le groupe n'existe pas."""
    # ILIKE = insensible a la casse : tolere "TEMPLATES"/"Templates"/"templates"
    # (le groupe a pu etre renomme avec une casse differente cote Guacamole) sans
    # dependre d'un alignement exact de GUAC_TEMPLATES_GROUP.
    cur.execute("""
        SELECT connection_group_id FROM guacamole_connection_group
        WHERE connection_group_name ILIKE %s
        LIMIT 1
    """, (TEMPLATES_GROUP_NAME,))
    row = cur.fetchone()
    return row['connection_group_id'] if row else None


def _find_child_group_id(cur, parent_id, name):
    """ID d'un sous-groupe (ORGANIZATIONAL) nomme `name` sous `parent_id`.
    Insensible a la casse. None si absent."""
    if parent_id is None:
        return None
    cur.execute("""
        SELECT connection_group_id FROM guacamole_connection_group
        WHERE parent_id = %s AND connection_group_name ILIKE %s
        LIMIT 1
    """, (parent_id, name))
    row = cur.fetchone()
    return row['connection_group_id'] if row else None


def _find_packs_group_id(cur):
    """ID du conteneur des packs : TEMPLATES/<PACKS>. None si l'un des deux manque."""
    tpl_gid = _find_templates_group_id(cur)
    if tpl_gid is None:
        return None
    return _find_child_group_id(cur, tpl_gid, PACKS_GROUP_NAME)


def _count_connections_in_subtree(cur, group_id):
    """Nombre de connexions sous le sous-arbre d'un groupe (recursif)."""
    cur.execute("""
        WITH RECURSIVE sub AS (
            SELECT connection_group_id FROM guacamole_connection_group WHERE connection_group_id = %s
            UNION ALL
            SELECT g.connection_group_id FROM guacamole_connection_group g
            JOIN sub ON g.parent_id = sub.connection_group_id
        )
        SELECT count(*) AS n FROM guacamole_connection c
        JOIN sub ON c.parent_id = sub.connection_group_id
    """, (group_id,))
    row = cur.fetchone()
    return int(row['n']) if row else 0


def list_packs(cur):
    """Detecte les packs = sous-groupes directs de TEMPLATES/PACKS.
    Retourne [{'name', 'connection_group_id', 'connection_count'}] trie par nom.
    Liste vide si le conteneur PACKS n'existe pas."""
    packs_gid = _find_packs_group_id(cur)
    if packs_gid is None:
        return []
    cur.execute("""
        SELECT connection_group_id, connection_group_name
        FROM guacamole_connection_group
        WHERE parent_id = %s
        ORDER BY connection_group_name
    """, (packs_gid,))
    rows = cur.fetchall()
    packs = []
    for r in rows:
        packs.append({
            'name': r['connection_group_name'],
            'connection_group_id': r['connection_group_id'],
            'connection_count': _count_connections_in_subtree(cur, r['connection_group_id']),
        })
    return packs


def find_pack_group_id(cur, name):
    """Resout un nom de pack -> connection_group_id sous TEMPLATES/PACKS.
    None si le pack n'existe pas. Sert a valider une affectation et a la copie."""
    packs_gid = _find_packs_group_id(cur)
    if packs_gid is None:
        return None
    return _find_child_group_id(cur, packs_gid, name)


def find_base_modeles_group_id(cur):
    """ID de TEMPLATES/<BASE_MODELES>, le dossier des cinq modeles fondateurs.
    None si absent. Frere de RDWEB : un menage cote imports RDWeb ne touche pas
    aux modeles, et les deux restent clonables (meme sous-arbre TEMPLATES)."""
    tpl_gid = _find_templates_group_id(cur)
    if tpl_gid is None:
        return None
    return _find_child_group_id(cur, tpl_gid, BASE_MODELES_GROUP_NAME)


def find_rdweb_group_id(cur):
    """ID du vivier RDWeb : TEMPLATES/<RDWEB>. None si absent."""
    tpl_gid = _find_templates_group_id(cur)
    if tpl_gid is None:
        return None
    return _find_child_group_id(cur, tpl_gid, RDWEB_GROUP_NAME)


def find_specifique_group_id(cur):
    """ID du groupe SPECIFIQUE (a la racine ROOT). None si absent."""
    return _find_child_group_id(cur, _find_root_group_id(cur), SPECIFIQUE_GROUP_NAME)


def list_source_connections(cur):
    """Connexions copiables pour composer un pack : tout le sous-arbre TEMPLATES
    (RDWEB, PACKS/*, modeles directs) + tout le sous-arbre SPECIFIQUE. Le chemin
    de dossier est prefixe par le nom du groupe racine (TEMPLATES/... ou
    SPECIFIQUE/...) pour lever l'ambiguite dans le picker. Liste triee, [] si rien."""
    out = []
    for gid, prefix in ((_find_templates_group_id(cur), TEMPLATES_GROUP_NAME),
                        (find_specifique_group_id(cur), SPECIFIQUE_GROUP_NAME)):
        if gid is None:
            continue
        for c in list_subtree_connections(cur, gid):
            folder = prefix + ('/' + c['folder'] if c['folder'] else '')
            out.append({
                'connection_id': c['connection_id'],
                'connection_name': c['connection_name'],
                'protocol': c['protocol'],
                'folder': folder,
                'remote_app': c.get('remote_app'),
            })
    out.sort(key=lambda c: (c['folder'], c['connection_name']))
    return out


def list_subtree_connections(cur, group_id):
    """Connexions sous le sous-arbre d'un groupe, avec le chemin de dossier
    (relatif au groupe), le protocole et le param remote-app (identite fonctionnelle
    RDWeb, = le lien de traduction). Retourne [] si group_id est None."""
    if group_id is None:
        return []
    cur.execute("""
        WITH RECURSIVE sub(gid, path) AS (
            SELECT connection_group_id, ''::text
            FROM guacamole_connection_group WHERE connection_group_id = %s
            UNION ALL
            SELECT g.connection_group_id,
                   CASE WHEN sub.path = '' THEN g.connection_group_name
                        ELSE sub.path || '/' || g.connection_group_name END
            FROM guacamole_connection_group g JOIN sub ON g.parent_id = sub.gid
        )
        SELECT c.connection_id, c.connection_name, c.protocol, sub.path AS folder,
               (SELECT parameter_value FROM guacamole_connection_parameter p
                 WHERE p.connection_id = c.connection_id AND p.parameter_name = 'remote-app') AS remote_app
        FROM guacamole_connection c JOIN sub ON c.parent_id = sub.gid
        ORDER BY sub.path, c.connection_name
    """, (group_id,))
    return [dict(r) for r in cur.fetchall()]


def copy_connection_into_group(cur, src_connection_id, target_group_id, name=None):
    """Copie une connexion vers un groupe cible (ex: RDWeb -> PACK-*). Copie le
    protocole et les parametres en STRIPPANT secrets + login (password,
    gateway-password, username, gateway-username), et en CONSERVANT remote-app
    (le lien de traduction). Idempotent : si une connexion du meme nom existe deja
    sous le groupe cible, ne recopie pas. Retourne (connection_id, created:bool).
    Leve ValueError si la connexion source est introuvable. Commit a la charge de
    l'appelant."""
    cur.execute("""
        SELECT connection_name, protocol, max_connections, max_connections_per_user
        FROM guacamole_connection WHERE connection_id = %s
    """, (src_connection_id,))
    src = cur.fetchone()
    if not src:
        raise ValueError('connexion source introuvable')
    cname = name or src['connection_name']

    cur.execute("""
        SELECT connection_id FROM guacamole_connection
        WHERE parent_id = %s AND connection_name = %s
    """, (target_group_id, cname))
    existing = cur.fetchone()
    if existing:
        return (existing['connection_id'], False)

    cur.execute("""
        INSERT INTO guacamole_connection
            (connection_name, parent_id, protocol, max_connections, max_connections_per_user)
        VALUES (%s, %s, %s, %s, %s) RETURNING connection_id
    """, (cname, target_group_id, src['protocol'], src['max_connections'], src['max_connections_per_user']))
    new_id = cur.fetchone()['connection_id']

    skip = set(TEMPLATE_SECRET_PARAMS) | {'username', 'gateway-username'}
    cur.execute("""
        SELECT parameter_name, parameter_value FROM guacamole_connection_parameter
        WHERE connection_id = %s
    """, (src_connection_id,))
    params = [(p['parameter_name'], p['parameter_value']) for p in cur.fetchall() if p['parameter_name'] not in skip]
    for pname, pval in params:
        cur.execute("""
            INSERT INTO guacamole_connection_parameter (connection_id, parameter_name, parameter_value)
            VALUES (%s, %s, %s)
        """, (new_id, pname, pval))
    return (new_id, True)


# --------------------------------------------------------------------------
# Sessions REELLEMENT actives (activeConnections) via un compte de service admin
# --------------------------------------------------------------------------
_guac_admin_token_cache = {'token': None, 'exp': 0.0}


def get_guac_admin_token():
    """authToken de l'API Guacamole obtenu par login LOCAL (JDBC) du compte de
    service admin. Sert a lire activeConnections. None si non configure ou echec.
    Cache court (les authTokens Guacamole expirent). Le login local fonctionne en
    parallele d'OIDC tant que le module JDBC reste actif (pas d'extension-priority
    exclusif)."""
    if not (GUAC_ADMIN_USERNAME and GUAC_ADMIN_PASSWORD):
        return None
    now = time.time()
    if _guac_admin_token_cache['token'] and now < _guac_admin_token_cache['exp']:
        return _guac_admin_token_cache['token']
    try:
        r = requests.post(f"{GUACAMOLE_INTERNAL_URL}/guacamole/api/tokens",
                          data={'username': GUAC_ADMIN_USERNAME, 'password': GUAC_ADMIN_PASSWORD},
                          timeout=8)
        if not r.ok:
            logger.warning("guac admin token: HTTP %s", r.status_code)
            return None
        tok = r.json().get('authToken')
        if tok:
            _guac_admin_token_cache['token'] = tok
            _guac_admin_token_cache['exp'] = now + 1800  # 30 min de marge
        return tok
    except Exception:
        logger.warning("guac admin token: indisponible", exc_info=True)
        return None


def count_user_tunnels(username):
    """Nombre de sessions Guacamole VIVANTES de `username`, lues dans l'HISTORIQUE
    JDBC (`guacamole_connection_history.end_date IS NULL`).

    MESURE DU 2026-08-11, faite deux fois, sur les deux cas :

      | Session ouverte...        | activeConnections | historique end_date NULL |
      |---------------------------|-------------------|--------------------------|
      | directement dans Guacamole| la voit           | la voit                  |
      | LANCEE DEPUIS LE PORTAIL  | {} — AVEUGLE      | la voit                  |

    Le second cas est le notre : le portail lance par jeton json-auth, et ces
    tunnels n'apparaissent pas dans l'etat in-memory interroge par l'API admin,
    alors que guacd a bien forke un enfant et que la ligne d'historique existe.
    Une premiere mesure, faite sur une session du PREMIER type sans en verifier
    l'origine, m'avait fait croire l'inverse et remplacer ce code : la v3.22.09 a
    ainsi rendu le verrou d'inactivite aveugle aux sessions du portail — celles de
    tout le monde. D'ou ce commentaire, plus long que la fonction.

    Les orphelins (tunnels morts apres un restart guacd) sont fermes au deploy
    (`sportal_guacamole` ferme les `end_date` NULL anterieurs au boot de guacd) :
    `end_date IS NULL` designe donc des tunnels REELLEMENT vivants.

    Retourne un int, ou None si la base est injoignable (l'appelant NE penalise PAS
    l'utilisateur : defaut = inactivite DOM)."""
    from db import get_guacamole_connection
    conn = None
    cur = None
    try:
        conn = get_guacamole_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT COUNT(*) AS n
            FROM guacamole_connection_history h
            JOIN guacamole_user u ON u.user_id = h.user_id
            JOIN guacamole_entity e ON e.entity_id = u.entity_id
            WHERE h.end_date IS NULL AND LOWER(e.name) = LOWER(%s)
        """, (username or '',))
        row = cur.fetchone()
        return int(row['n']) if row else 0
    except Exception:
        logger.warning("count_user_tunnels %s: historique Guac injoignable", username, exc_info=True)
        return None
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def close_user_tunnels(username):
    """Ferme (kill) les tunnels guacd ACTIFS de `username` via l'API admin
    (PATCH activeConnections, op remove). C'est la couche PORTAIL : on coupe le
    tunnel navigateur->guacd->hote. On NE ferme PAS la session RDS/RDP en aval —
    c'est le serveur RDS qui en decide. Retourne (closed:int, failed:list[str]), ou
    None si l'API admin est indisponible (l'appelant remonte alors l'indispo)."""
    tok = get_guac_admin_token()
    if not tok:
        return None
    base = f"{GUACAMOLE_INTERNAL_URL}/guacamole/api/session/data/{GUAC_DATASOURCE}/activeConnections"
    try:
        r = requests.get(base, params={'token': tok}, timeout=8)
        if not r.ok:
            return None
        ac = r.json() or {}
    except Exception:
        logger.warning("close_user_tunnels: activeConnections indisponible", exc_info=True)
        return None
    uuids = [uid for uid, s in (ac.items() if isinstance(ac, dict) else [])
             if (s.get('username') or '').lower() == (username or '').lower()]
    if not uuids:
        return (0, [])
    patch = [{'op': 'remove', 'path': '/' + uid} for uid in uuids]
    try:
        r = requests.patch(base, params={'token': tok}, json=patch, timeout=8)
        if r.ok or r.status_code == 204:
            return (len(uuids), [])
        logger.warning("close_user_tunnels %s: PATCH HTTP %s", username, r.status_code)
        return (0, uuids)
    except Exception:
        logger.warning("close_user_tunnels %s: PATCH échec", username, exc_info=True)
        return (0, uuids)


# Parametres "secret" qui ne doivent JAMAIS persister sur une connexion-template :
# un template ne sert qu'a etre clone (le clone recoit le credential de l'user),
# il ne doit pas porter de mot de passe en clair.
TEMPLATE_SECRET_PARAMS = ('password', 'gateway-password')


def strip_template_secrets(cur):
    """Supprime tout mot de passe en dur (password / gateway-password) des
    connexions du groupe Templates. Idempotent. Retourne le nb de params supprimes.
    Le commit reste a la charge de l'appelant (s'inscrit dans sa transaction)."""
    tpl_gid = _find_templates_group_id(cur)
    if tpl_gid is None:
        return 0
    cur.execute("""
        DELETE FROM guacamole_connection_parameter
        WHERE parameter_name = ANY(%s)
          AND connection_id IN (
              SELECT connection_id FROM guacamole_connection WHERE parent_id = %s
          )
    """, (list(TEMPLATE_SECRET_PARAMS), tpl_gid))
    return cur.rowcount


def _find_or_create_users_parent_group(cur):
    """Trouve l'ID du groupe parent pour les dossiers utilisateurs.
    Si GUAC_USERS_PARENT_GROUP est defini (ex: UTILISATEURS), cherche ce groupe.
    Sinon, utilise le ROOT group."""
    if USERS_PARENT_GROUP:
        cur.execute("""
            SELECT connection_group_id FROM guacamole_connection_group
            WHERE connection_group_name = %s AND type = 'ORGANIZATIONAL'
            LIMIT 1
        """, (USERS_PARENT_GROUP,))
        row = cur.fetchone()
        if row:
            return row['connection_group_id']
        logger.warning(f"Groupe parent '{USERS_PARENT_GROUP}' non trouve, fallback ROOT")
    return _find_root_group_id(cur)


def _find_or_create_user_group(cur, username):
    """Trouve ou cree le dossier personnel de l'utilisateur.
    Le dossier est cree sous GUAC_USERS_PARENT_GROUP (ou ROOT si non defini)."""
    # Chercher un groupe existant pour cet utilisateur
    cur.execute("""
        SELECT connection_group_id FROM guacamole_connection_group
        WHERE connection_group_name = %s AND type = 'ORGANIZATIONAL'
        LIMIT 1
    """, (username,))
    row = cur.fetchone()
    if row:
        return row['connection_group_id']

    # Creer le groupe sous le parent configure
    parent_id = _find_or_create_users_parent_group(cur)
    cur.execute("""
        INSERT INTO guacamole_connection_group (connection_group_name, type, parent_id)
        VALUES (%s, 'ORGANIZATIONAL', %s)
        RETURNING connection_group_id
    """, (username, parent_id))
    group_id = cur.fetchone()['connection_group_id']
    logger.info(f"Dossier utilisateur cree: {username} sous {USERS_PARENT_GROUP or 'ROOT'} (group_id={group_id})")
    return group_id


def _ensure_user_entity(cur, username):
    """Garantit un compte Guacamole complet (entity + guacamole_user) et
    retourne son entity_id.

    POURQUOI. Une entity USER sans ligne guacamole_user casse le compte : a la
    connexion, postgresql-auto-create-accounts tente de recreer l'entity,
    heurte la contrainte unique guacamole_entity_name_scope et Guacamole ignore
    alors tout le provider postgresql -> aucune connexion affichee. Le mot de
    passe est aleatoire : le compte ne sert qu'aux droits, jamais a une
    connexion par mot de passe."""
    cur.execute("""
        INSERT INTO guacamole_entity (name, type) VALUES (%s, 'USER')
        ON CONFLICT (name, type) DO NOTHING
    """, (username,))
    cur.execute("SELECT entity_id FROM guacamole_entity WHERE name = %s AND type = 'USER'",
                (username,))
    row = cur.fetchone()
    if not row:
        return None
    entity_id = row['entity_id']
    cur.execute("""
        INSERT INTO guacamole_user (entity_id, password_hash, password_salt, password_date)
        VALUES (%s, %s, %s, now())
        ON CONFLICT (entity_id) DO NOTHING
    """, (entity_id, os.urandom(32), os.urandom(32)))
    return entity_id


def sync_user_groups(cur, username, token_groups):
    """Projette les groupes du JETON dans `guacamole_user_group_member`.

    POURQUOI. Un droit porte par un groupe Guacamole n'atteint un utilisateur que
    si une ligne d'appartenance existe en base — mesure du 2026-08-11 : sans elle,
    la connexion reste invisible. Et rien ne transporte les groupes jusqu'a
    Guacamole : le JSON d'authentification ne declare que `username`, `expires` et
    `connections`. Le portail, lui, les connait a chaque requete
    (`X-Forwarded-Groups`) : c'est donc a lui de les projeter.

    BORNEE aux groupes DEJA declares en base. Publier une connexion vers un groupe
    le cree ; on n'inonde pas Guacamole des dizaines de groupes AD que porte une
    personne, dont aucun ne sert ici.

    AUTORITAIRE : une appartenance qui n'est plus dans le jeton est RETIREE. Sinon
    un utilisateur sorti d'un groupe AD garderait ses acces — l'oubli le plus
    courant, et le plus couteux. Corollaire assume : une appartenance posee a la
    main dans Guacamole, pour un groupe que le jeton ne porte pas, ne survit pas.

    Retourne (ajoutees, retirees)."""
    voulus_noms = {g.strip() for g in (token_groups or []) if g and g.strip()}

    # L'entity de l'utilisateur : sans elle, aucune appartenance n'est possible.
    entity_id = _ensure_user_entity(cur, username)
    if entity_id is None:
        return 0, 0

    # Groupes declares en base (comparaison sensible a la casse, comme partout).
    cur.execute("""
        SELECT g.user_group_id, e.name
        FROM guacamole_user_group g
        JOIN guacamole_entity e ON e.entity_id = g.entity_id
    """)
    declares = {r['name']: r['user_group_id'] for r in cur.fetchall()}
    voulus = {gid for nom, gid in declares.items() if nom in voulus_noms}

    cur.execute("SELECT user_group_id FROM guacamole_user_group_member WHERE member_entity_id = %s",
                (entity_id,))
    actuelles = {r['user_group_id'] for r in cur.fetchall()}

    a_ajouter = voulus - actuelles
    a_retirer = actuelles - voulus
    for gid in a_ajouter:
        cur.execute("""
            INSERT INTO guacamole_user_group_member (user_group_id, member_entity_id)
            VALUES (%s, %s) ON CONFLICT DO NOTHING
        """, (gid, entity_id))
    for gid in a_retirer:
        cur.execute("""
            DELETE FROM guacamole_user_group_member
            WHERE user_group_id = %s AND member_entity_id = %s
        """, (gid, entity_id))
    if a_ajouter or a_retirer:
        logger.info("Groupes projetes pour %s : +%d -%d", username, len(a_ajouter), len(a_retirer))
    return len(a_ajouter), len(a_retirer)


def _grant_read_permission(cur, username, connection_id):
    """Accorde la permission READ sur une connexion a un utilisateur.
    Cree le compte s'il n'existe pas."""
    _ensure_user_entity(cur, username)

    # Accorder READ
    cur.execute("""
        INSERT INTO guacamole_connection_permission (entity_id, connection_id, permission)
        SELECT entity_id, %s, 'READ'
        FROM guacamole_entity WHERE name = %s AND type = 'USER'
        ON CONFLICT DO NOTHING
    """, (connection_id, username))
    logger.info(f"Permission READ accordee: user={username}, connection={connection_id}")


def _grant_group_read_permission(cur, username, group_id):
    """Accorde la permission READ sur un groupe de connexions a un utilisateur."""
    _ensure_user_entity(cur, username)

    cur.execute("""
        INSERT INTO guacamole_connection_group_permission (entity_id, connection_group_id, permission)
        SELECT entity_id, %s, 'READ'
        FROM guacamole_entity WHERE name = %s AND type = 'USER'
        ON CONFLICT DO NOTHING
    """, (group_id, username))


def generate_json_auth_token(payload_dict, secret_key_hex):
    """Genere un token JSON Auth pour Guacamole.
    Format: base64(AES-128-CBC(HMAC-SHA256(json) || json))
    Compatible avec guacamole-auth-json (spec officielle).
    """
    key = bytes.fromhex(secret_key_hex)
    if len(key) != 16:
        raise ValueError("JSON_SECRET_KEY doit etre 32 caracteres hex (128 bits)")

    json_bytes = json.dumps(payload_dict, separators=(',', ':')).encode('utf-8')

    # HMAC-SHA256 sur le JSON brut
    signature = hmac.new(key, json_bytes, hashlib.sha256).digest()  # 32 bytes

    # Concatener: signature (32 bytes) + JSON
    signed_data = signature + json_bytes

    # Padding PKCS7 pour AES block size (16 bytes)
    pad_len = 16 - (len(signed_data) % 16)
    padded = signed_data + bytes([pad_len] * pad_len)

    # AES-128-CBC avec IV null (spec Guacamole)
    iv = b'\x00' * 16
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    encryptor = cipher.encryptor()
    encrypted = encryptor.update(padded) + encryptor.finalize()

    return base64.b64encode(encrypted).decode()


def _hostname_netbios(hostname):
    """Nom NetBIOS (1er label) d'un hostname, ou None si IP/vide.
    Ex: 'pc-admin-01.example.lan' -> 'pc-admin-01' ; '10.10.1.5' -> None."""
    if not hostname:
        return None
    nb = hostname.strip().split(':')[0].split('.')[0]
    if not nb or nb.replace('-', '').isdigit():  # IP (1er octet numerique)
        return None
    return nb


def split_domain_login(ad_login, hostname=None):
    """Separe un login en (domaine, utilisateur) a injecter cote RDP.

    Valeur de `domaine` :
      - un nom (domaine AD, ou NetBIOS machine pour un compte local) -> REMPLACE
        le parametre 'domain' de la connexion ;
      - '' -> VIDE le 'domain' (UPN user@domaine : le domaine est porte par le
        username) ;
      - None -> ne touche PAS au 'domain' de la connexion (login simple).

    Pourquoi : un login 'DOMAINE\\user' injecte tel quel dans 'username' alors
    que la connexion a deja 'domain=DOMAINE' donne 'DOMAINE\\DOMAINE\\user' cote
    RDP -> auth refusee. Cas '.\\user' = compte LOCAL : le '.' designe la machine
    cible -> on resout le NetBIOS depuis le hostname (comme mstsc remplace '.'
    par le nom de la machine)."""
    if '@' in ad_login and '\\' not in ad_login:
        return '', ad_login  # UPN : domaine dans le username, vider 'domain'
    if '\\' in ad_login:
        dom, _, user = ad_login.partition('\\')
        if dom and user:
            if dom == '.':
                # Compte local : '.' -> nom de la machine cible (NetBIOS).
                nb = _hostname_netbios(hostname)
                return (nb if nb else '.'), user
            return dom, user
    return None, ad_login


def session_identity(ad_login):
    """Identite de session Guacamole (= ${GUAC_USERNAME}, donc le dossier drive et
    l'identite vue par l'extension de transfert) derivee du login AD CHOISI :
    nom d'utilisateur nu, sans domaine ni realm.
      DOMAINE\\user / .\\user -> user ;  user@realm -> user ;  user -> user
    Regle (transfert securise) : le partage correspond a l'identite de la SESSION,
    c.-a-d. celle du credential utilise — PAS le compte portail. Le launch
    resolvant deja le credential (binding/defaut), la session porte cette identite."""
    s = (ad_login or '').strip()
    if '\\' in s:
        s = s.split('\\', 1)[1]
    if '@' in s:
        s = s.split('@', 1)[0]
    return s or (ad_login or '')


def build_launch_payload(username, connection_name, protocol, params, password,
                          private_key=None, passphrase=None, expires_minutes=5):
    """Construit le payload JSON Auth. Le LOGIN est celui STOCKE dans la connexion
    (pose au moment de la copie = login de l'utilisateur cible) : on ne le remplace
    JAMAIS par l'identite du lanceur. On injecte UNIQUEMENT le secret (mot de
    passe, ou cle SSH + passphrase) ; sans secret on n'injecte rien (le client
    le demande, ou echoue). Aucun fallback.

    private_key/passphrase : SSH uniquement (compte auth_method=ssh_key), et
    injectes SEULEMENT si protocol == 'ssh' — meme garde de principe que
    gateway-password ci-dessous : jamais de materiel secret dans un payload
    dont le protocole ne l'attend pas."""
    expires_ms = str(int((time.time() + expires_minutes * 60) * 1000))

    # Copier les params de la connexion DB
    conn_params = dict(params)

    # Normaliser DOMAINE\user du login STOCKE (evite le double-domaine RDP) sans
    # jamais changer d'identite.
    stored_user = (conn_params.get('username') or '').strip()
    if stored_user:
        domain, user = split_domain_login(stored_user, conn_params.get('hostname'))
        conn_params['username'] = user
        if domain is not None:
            conn_params['domain'] = domain  # '' = vide (UPN), sinon AD/NetBIOS
    if password:
        conn_params['password'] = password
    if protocol == 'ssh':
        if private_key:
            conn_params['private-key'] = private_key
        if passphrase:
            conn_params['passphrase'] = passphrase

    # RD Gateway : meme regle -- login gateway STOCKE (normalise), mot de passe seul.
    if conn_params.get('gateway-hostname'):
        stored_gw_user = (conn_params.get('gateway-username') or '').strip()
        if stored_gw_user:
            gw_domain, gw_user = split_domain_login(stored_gw_user, conn_params.get('hostname'))
            conn_params['gateway-username'] = gw_user
            # MEME regle que le plan hote : '' VIDE le domaine (UPN, le domaine est
            # porte par le login), None n'y touche pas. Tester la seule verite du
            # booleen laissait survivre un ancien 'gateway-domain' NetBIOS derriere
            # un login UPN -> la gateway voyait DOMAINE\user@realm.
            if gw_domain is not None:
                conn_params['gateway-domain'] = gw_domain
        if password:
            conn_params['gateway-password'] = password

    return {
        'username': username,
        'expires': expires_ms,
        'connections': {
            connection_name: {
                'protocol': protocol,
                'parameters': conn_params
            }
        }
    }


