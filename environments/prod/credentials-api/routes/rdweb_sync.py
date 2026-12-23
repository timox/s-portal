#!/usr/bin/env python3
"""Synchro RDWeb <-> Guacamole — vue admin (blueprint rdweb_sync_bp).

Pilote la transposition des RemoteApp PUBLIEES sur RD Web Access vers des
connexions Guacamole sous le sous-groupe `TEMPLATES/RDWEB`. Admin-gated
(example-admin-portail). Les RemoteApp sont enumerees via un COMPTE DE SERVICE
(RDWEB_SA_USER/PASSWORD) qui voit toutes les collections, pas via le credential
de l'utilisateur courant.

Routes (relayees par HAProxy sous /api/agent/credential/...). « Admin » est un
DROIT verifie dans le handler, pas un prefixe d'URL :
  GET    /api/applications/guacamole-web/remoteapps/state      -> merge publie/transpose + statut par app
  POST   /api/applications/guacamole-web/remoteapps/transpose  -> fabrique/MAJ les connexions choisies
  DELETE /api/applications/guacamole-web/remoteapps/transpose  -> retire des connexions (sous TEMPLATES/RDWEB)

Invariants :
  - Secrets (password / gateway-password) JAMAIS bakes en base (injectes au
    lancement via le token JSON Auth). cf. map_rdp_to_guac_params + purge.
  - Idempotent (upsert ON CONFLICT, sous-groupes crees a la demande).
  - Erreurs fermees : RDWeb injoignable = 502, SA non configure = 503, pas de
    fallback silencieux.
"""

import logging
import time

import requests as http_requests
from flask import Blueprint, request, jsonify

from auth import verify_user_header, ADMIN_GROUPS
from config import RDWEB_SA_USER, RDWEB_SA_PASSWORD
from db import get_guacamole_connection
import rdweb
# TTL du cache d'enumeration : meme reglage que le module rdweb (RDWEB_CACHE_TTL).
from rdweb import RDWEB_CACHE_TTL

logger = logging.getLogger(__name__)

rdweb_sync_bp = Blueprint('rdweb_sync', __name__)

# Nom du sous-groupe Guacamole sous TEMPLATES qui recoit les transpositions RDWeb.
RDWEB_GROUP_NAME = 'RDWEB'
TEMPLATES_GROUP_NAME = 'TEMPLATES'

# Cache memoire simple de l'enumeration SA (login + N fetches RDWeb = lent).
# {'apps': [...], 'fetched_at': float}. TTL = RDWEB_CACHE_TTL.
_sa_cache = {}


class RdwebNotConfigured(Exception):
    """Compte de service RDWeb absent => 503."""


class RdwebUnreachable(Exception):
    """RDWeb injoignable ou login SA refuse => 502."""


# ============================================================================
# ENUMERATION COTE RDWEB (compte de service)
# ============================================================================

def _require_sa_configured():
    """Leve RdwebNotConfigured (=> 503) si le compte de service RDWeb est absent."""
    if not rdweb.RDWEB_URL or not RDWEB_SA_USER or not RDWEB_SA_PASSWORD:
        raise RdwebNotConfigured(
            'Compte de service RDWeb non configure (RDWEB_URL/RDWEB_SA_USER/RDWEB_SA_PASSWORD)'
        )


def _sa_enumerate(force=False):
    """Enumere les RemoteApp publiees via le compte de service (racine + tous
    les sous-dossiers). Cache memoire TTL RDWEB_CACHE_TTL.

    Retourne [{title, rdp_url, folder, icon_url}].
    Leve RdwebNotConfigured si RDWEB_SA_* manquant (=> 503).
    Leve RdwebUnreachable si RDWeb injoignable / login SA refuse (=> 502).
    """
    _require_sa_configured()

    cached = _sa_cache.get('apps')
    if not force and cached is not None and (time.time() - _sa_cache.get('fetched_at', 0)) < RDWEB_CACHE_TTL:
        return cached

    session = http_requests.Session()
    try:
        if not rdweb.rdweb_login(session, RDWEB_SA_USER, RDWEB_SA_PASSWORD):
            raise RdwebUnreachable('Echec authentification du compte de service RDWeb')
        apps = rdweb.fetch_rdweb_apps_all_folders(session)
    except http_requests.RequestException as e:
        logger.error(f"RDWeb injoignable (SA enumerate): {e}")
        raise RdwebUnreachable(f'Serveur RDWeb injoignable: {e}')
    finally:
        session.close()

    _sa_cache['apps'] = apps
    _sa_cache['fetched_at'] = time.time()
    return apps


def _published_index(force=False):
    """Index des publiees par CLE (remote-app + dossier) avec params .rdp mappes.

    Enumere via _sa_enumerate (cache) puis telecharge CHAQUE .rdp dans UNE
    SEULE session SA (login unique, pas de N+1). Retourne
    {_pair_key(ref, folder): {ref, title, folder, rdp_url, mapped}} ou ref =
    remote-app (||alias) ou, a defaut (.rdp sans remoteapplicationprogram), le
    titre. La cle inclut le DOSSIER : une meme RemoteApp publiee dans deux
    collections (ex. ||ATAL_Production dans deux dossiers) donne deux entrees
    distinctes — claver sur ref seul en perdrait une silencieusement.
    Leve RdwebNotConfigured (503) / RdwebUnreachable (502)."""
    published = _sa_enumerate(force=force)

    session = http_requests.Session()
    try:
        if not rdweb.rdweb_login(session, RDWEB_SA_USER, RDWEB_SA_PASSWORD):
            raise RdwebUnreachable('Echec authentification du compte de service RDWeb')
        index = {}
        for pub in published:
            rdp_params = rdweb.download_rdp_file(session, pub['rdp_url'])
            mapped = rdweb.map_rdp_to_guac_params(rdp_params, RDWEB_SA_USER, RDWEB_SA_PASSWORD)
            ref = mapped.get('remote-app', '') or pub.get('title', '')
            folder = pub.get('folder', '/')
            index[_pair_key(ref, folder)] = {
                'ref': ref,
                'title': pub.get('title', ''),
                'folder': folder,
                'rdp_url': pub['rdp_url'],
                'mapped': mapped,
            }
        return index
    except http_requests.RequestException as e:
        logger.error(f"RDWeb injoignable (download .rdp): {e}")
        raise RdwebUnreachable(f'Serveur RDWeb injoignable: {e}')
    finally:
        session.close()


# ============================================================================
# COTE GUACAMOLE (groupe TEMPLATES/RDWEB)
# ============================================================================

def _find_rdweb_group_id(cur):
    """ID du sous-groupe 'RDWEB' dont le parent est le groupe 'TEMPLATES'.
    Retourne None si l'un ou l'autre est absent (insensible a la casse)."""
    cur.execute(
        """
        SELECT g.connection_group_id
        FROM guacamole_connection_group g
        JOIN guacamole_connection_group p ON p.connection_group_id = g.parent_id
        WHERE g.connection_group_name ILIKE %s
          AND p.connection_group_name ILIKE %s
        LIMIT 1
        """,
        (RDWEB_GROUP_NAME, TEMPLATES_GROUP_NAME),
    )
    row = cur.fetchone()
    return row['connection_group_id'] if row else None


def _target_group_paths(cur, rdweb_group_id):
    """Arbre des connection-groups Guacamole SOUS RDWEB (côté cible), chemins
    relatifs façon 'folder' (/A, /A/B...). Inclut les groupes VIDES (sans
    connexion) — c'est le but : voir l'arbo cible complète, pas juste les
    dossiers portant une RemoteApp. CTE récursive à partir de RDWEB (path '')."""
    if not rdweb_group_id:
        return []
    cur.execute(
        """
        WITH RECURSIVE sub AS (
            SELECT connection_group_id, ''::text AS path
            FROM guacamole_connection_group WHERE connection_group_id = %s
            UNION ALL
            SELECT g.connection_group_id, sub.path || '/' || g.connection_group_name
            FROM guacamole_connection_group g
            JOIN sub ON g.parent_id = sub.connection_group_id
        )
        SELECT path FROM sub WHERE path <> '' ORDER BY path
        """,
        (rdweb_group_id,),
    )
    return [r['path'] for r in cur.fetchall()]


def _find_or_create_rdweb_group_id(cur):
    """Comme _find_rdweb_group_id mais cree TEMPLATES puis RDWEB si absents."""
    rdweb_gid = _find_rdweb_group_id(cur)
    if rdweb_gid is not None:
        return rdweb_gid

    # Groupe TEMPLATES (sous ROOT) ?
    cur.execute(
        "SELECT connection_group_id FROM guacamole_connection_group "
        "WHERE connection_group_name ILIKE %s AND parent_id IS NULL LIMIT 1",
        (TEMPLATES_GROUP_NAME,),
    )
    row = cur.fetchone()
    if row:
        tpl_gid = row['connection_group_id']
    else:
        cur.execute(
            "INSERT INTO guacamole_connection_group (connection_group_name, type, parent_id) "
            "VALUES (%s, 'ORGANIZATIONAL', NULL) RETURNING connection_group_id",
            (TEMPLATES_GROUP_NAME,),
        )
        tpl_gid = cur.fetchone()['connection_group_id']

    cur.execute(
        "INSERT INTO guacamole_connection_group (connection_group_name, type, parent_id) "
        "VALUES (%s, 'ORGANIZATIONAL', %s) RETURNING connection_group_id",
        (RDWEB_GROUP_NAME, tpl_gid),
    )
    return cur.fetchone()['connection_group_id']


def _rdweb_subtree_group_ids(cur, rdweb_gid):
    """IDs de tous les groupes du sous-arbre enracine en `rdweb_gid` (inclus).
    CTE recursive sur guacamole_connection_group.parent_id."""
    cur.execute(
        """
        WITH RECURSIVE sub AS (
            SELECT connection_group_id, parent_id
            FROM guacamole_connection_group
            WHERE connection_group_id = %s
            UNION ALL
            SELECT g.connection_group_id, g.parent_id
            FROM guacamole_connection_group g
            JOIN sub ON g.parent_id = sub.connection_group_id
        )
        SELECT connection_group_id FROM sub
        """,
        (rdweb_gid,),
    )
    return [r['connection_group_id'] for r in cur.fetchall()]


def _transposed(cur):
    """Connexions sous le sous-arbre TEMPLATES/RDWEB.

    Retourne [{connection_id, name, folder, remote_app}] :
      - folder  = nom du sous-groupe parent direct ('/' si la connexion est
        directement sous le groupe RDWEB) ;
      - remote_app = parametre 'remote-app' de la connexion (cle d'appariement).
    Liste vide si le groupe RDWEB n'existe pas encore."""
    rdweb_gid = _find_rdweb_group_id(cur)
    if rdweb_gid is None:
        return []

    cur.execute(
        """
        WITH RECURSIVE sub AS (
            SELECT connection_group_id, parent_id, connection_group_name
            FROM guacamole_connection_group
            WHERE connection_group_id = %s
            UNION ALL
            SELECT g.connection_group_id, g.parent_id, g.connection_group_name
            FROM guacamole_connection_group g
            JOIN sub ON g.parent_id = sub.connection_group_id
        )
        SELECT c.connection_id, c.connection_name AS name, c.parent_id,
               (SELECT parameter_value FROM guacamole_connection_parameter
                  WHERE connection_id = c.connection_id
                    AND parameter_name = 'remote-app') AS remote_app
        FROM guacamole_connection c
        JOIN sub ON c.parent_id = sub.connection_group_id
        """,
        (rdweb_gid,),
    )
    rows = cur.fetchall()

    out = []
    for r in rows:
        # folder = nom du sous-groupe direct ('/' si parent == groupe RDWEB lui-meme)
        if r['parent_id'] == rdweb_gid:
            folder = '/'
        else:
            cur.execute(
                "SELECT connection_group_name FROM guacamole_connection_group "
                "WHERE connection_group_id = %s",
                (r['parent_id'],),
            )
            grp = cur.fetchone()
            folder = grp['connection_group_name'] if grp else '/'
        out.append({
            'connection_id': r['connection_id'],
            'name': r['name'],
            'folder': folder,
            'remote_app': r['remote_app'] or '',
        })
    return out


def _prune_empty_folder_groups(cur, rdweb_gid):
    """Supprime les sous-groupes de dossier DIRECTEMENT sous RDWEB qui n'ont plus
    ni connexion ni sous-groupe enfant. Ne touche JAMAIS le groupe RDWEB lui-meme
    ni TEMPLATES. Retourne la liste des noms de dossiers purges.

    Appele apres un retrait de connexions : un dossier RDWeb dont on a retire la
    derniere transposition ne doit pas laisser un groupe vide qui polluerait
    l'arbre Guacamole et la vue de synchro."""
    cur.execute(
        """
        SELECT g.connection_group_id, g.connection_group_name
        FROM guacamole_connection_group g
        WHERE g.parent_id = %s
          AND NOT EXISTS (SELECT 1 FROM guacamole_connection c
                          WHERE c.parent_id = g.connection_group_id)
          AND NOT EXISTS (SELECT 1 FROM guacamole_connection_group s
                          WHERE s.parent_id = g.connection_group_id)
        """,
        (rdweb_gid,),
    )
    empties = cur.fetchall()
    pruned = []
    for row in empties:
        cur.execute(
            "DELETE FROM guacamole_connection_group_permission WHERE connection_group_id = %s",
            (row['connection_group_id'],),
        )
        cur.execute(
            "DELETE FROM guacamole_connection_group WHERE connection_group_id = %s",
            (row['connection_group_id'],),
        )
        pruned.append(row['connection_group_name'])
    return pruned


def _get_connection_params(cur, connection_id):
    """dict {parameter_name: parameter_value} d'une connexion Guacamole."""
    cur.execute(
        "SELECT parameter_name, parameter_value FROM guacamole_connection_parameter "
        "WHERE connection_id = %s",
        (connection_id,),
    )
    return {r['parameter_name']: r['parameter_value'] for r in cur.fetchall()}


def _find_or_create_folder_group(cur, rdweb_gid, folder):
    """ID du sous-groupe de dossier sous RDWEB (cree si absent).
    folder = '/' => la racine RDWEB elle-meme (rdweb_gid)."""
    if not folder or folder == '/':
        return rdweb_gid
    # Nom de dossier RDWeb porte un '/' de tete ('/Microsoft Office') : on le
    # retire pour le nom de groupe Guacamole.
    name = folder.lstrip('/') or folder
    cur.execute(
        "SELECT connection_group_id FROM guacamole_connection_group "
        "WHERE connection_group_name = %s AND parent_id = %s LIMIT 1",
        (name, rdweb_gid),
    )
    row = cur.fetchone()
    if row:
        return row['connection_group_id']
    cur.execute(
        "INSERT INTO guacamole_connection_group (connection_group_name, type, parent_id) "
        "VALUES (%s, 'ORGANIZATIONAL', %s) RETURNING connection_group_id",
        (name, rdweb_gid),
    )
    return cur.fetchone()['connection_group_id']


# ============================================================================
# APPARIEMENT / STATUT
# ============================================================================

def _pair_key(remote_app, folder):
    """Cle d'appariement = remote-app (||alias) + dossier NORMALISE.
    RDWeb donne le dossier avec '/' de tete ('/Microsoft Office'), Guacamole le
    nom de sous-groupe sans ('Microsoft Office') ; on strippe pour aligner les deux
    (racine '/' -> '')."""
    return (remote_app or '', (folder or '/').lstrip('/'))


# Parametres comparés pour detecter le DRIFT : ce que map_rdp_to_guac_params
# DERIVE du .rdp (hors champs "poses par nous" qui sont constants/insensibles a
# RDWeb, et hors secrets jamais bakes). Si un de ces params differe entre le
# .rdp re-mappe et la connexion Guacamole stockee => drift.
_DRIFT_PARAMS = (
    'hostname', 'port', 'gateway-hostname', 'load-balance-info',
    'remote-app', 'remote-app-args', 'normalize-clipboard', 'enable-printing',
    'enable-drive', 'drive-path', 'create-drive-path', 'enable-audio-input',
)


def _params_drift(rdp_mapped, guac_stored):
    """True si les params .rdp re-mappes different des params Guacamole stockes
    (sur le sous-ensemble _DRIFT_PARAMS). Absence des 2 cotes = pas de drift."""
    for p in _DRIFT_PARAMS:
        if (rdp_mapped.get(p) or '') != (guac_stored.get(p) or ''):
            return True
    return False


# ============================================================================
# ENDPOINTS
# ============================================================================

def _admin_or_403():
    if not ADMIN_GROUPS.intersection(getattr(request, 'groups', [])):
        return jsonify({'error': 'Acces refuse'}), 403
    return None


def _error_status(exc):
    """Traduit une exception RDWeb en (jsonify, code)."""
    if isinstance(exc, RdwebNotConfigured):
        return jsonify({'error': str(exc)}), 503
    if isinstance(exc, RdwebUnreachable):
        return jsonify({'error': str(exc)}), 502
    raise exc


@rdweb_sync_bp.route('/api/applications/guacamole-web/remoteapps/state', methods=['GET'])
@verify_user_header
def rdweb_state():
    """Etat mergé publiées <-> transposées + statut par app + compteurs."""
    guard = _admin_or_403()
    if guard:
        return guard

    try:
        pub_index = _published_index()
    except (RdwebNotConfigured, RdwebUnreachable) as e:
        return _error_status(e)

    # Cote Guacamole : connexions transposees + leurs params (pour le drift).
    conn = None
    transposed = []
    transposed_params = {}
    target_groups = []
    try:
        conn = get_guacamole_connection()
        cur = conn.cursor()
        transposed = _transposed(cur)
        for t in transposed:
            transposed_params[t['connection_id']] = _get_connection_params(cur, t['connection_id'])
        # Arbre des connection-groups cibles sous RDWEB (groupes vides inclus).
        target_groups = _target_group_paths(cur, _find_rdweb_group_id(cur))
    except Exception as e:
        logger.error(f"rdweb/state: erreur lecture Guacamole: {e}")
        return jsonify({'error': f'Erreur base Guacamole: {e}'}), 500
    finally:
        if conn:
            conn.close()

    # Index des transposees par cle (remote-app + dossier).
    transposed_by_key = {}
    for t in transposed:
        transposed_by_key[_pair_key(t['remote_app'], t['folder'])] = t

    apps = []
    counts = {'synced': 0, 'drift': 0, 'added': 0, 'removed': 0}
    seen_keys = set()

    # 1. Parcours des publiees : 'added' (pas de transposee) ou 'synced'/'drift'.
    # La cle de pub_index EST deja _pair_key(ref, folder) ; ref vient de info.
    for key, info in pub_index.items():
        ref = info['ref']
        folder = info['folder']
        seen_keys.add(key)

        match = transposed_by_key.get(key)
        if match is None:
            status = 'added'
            cid = None
        else:
            cid = match['connection_id']
            stored = transposed_params.get(cid, {})
            status = 'drift' if _params_drift(info['mapped'], stored) else 'synced'
        counts[status] += 1
        apps.append({
            'ref': ref,
            'title': info['title'],
            'folder': folder,
            'status': status,
            'connectionId': cid,
        })

    # 2. Transposees plus publiees => 'removed' (orphelins).
    for t in transposed:
        key = _pair_key(t['remote_app'], t['folder'])
        if key in seen_keys:
            continue
        counts['removed'] += 1
        apps.append({
            'ref': t['remote_app'] or t['name'],
            'title': t['name'],
            'folder': t['folder'],
            'status': 'removed',
            'connectionId': t['connection_id'],
        })

    # groups = arbre des connection-groups CIBLES (Guacamole) sous RDWEB, chemins
    # relatifs (/A, /A/B). Permet à l'UI d'afficher les groupes VIDES (sans app).
    return jsonify({'apps': apps, 'counts': counts, 'groups': target_groups})


@rdweb_sync_bp.route('/api/applications/guacamole-web/remoteapps/transpose', methods=['POST'])
@verify_user_header
def rdweb_transpose():
    """Fabrique/MAJ les connexions Guacamole choisies sous TEMPLATES/RDWEB.

    Body (une des formes) :
      {items:[{ref, folder}]}  identite PRECISE (ref = remote-app ||alias +
                               dossier) — necessaire si une meme RemoteApp est
                               publiee dans plusieurs collections.
      {refs:[...]}             legacy : tous les dossiers pour ce remote-app.
      {apply:'added'|'changed'|'all'}  sous-ensemble du differentiel."""
    guard = _admin_or_403()
    if guard:
        return guard

    body = request.get_json(silent=True) or {}
    items = body.get('items')
    refs = body.get('refs')
    apply_mode = body.get('apply')
    if items is None and refs is None and apply_mode is None:
        return jsonify({'error': 'Corps invalide : "items"/"refs" (liste) ou "apply" requis'}), 400
    if items is not None and not isinstance(items, list):
        return jsonify({'error': '"items" doit etre une liste de {ref, folder}'}), 400
    if refs is not None and not isinstance(refs, list):
        return jsonify({'error': '"refs" doit etre une liste'}), 400
    if apply_mode is not None and apply_mode not in ('added', 'changed', 'all'):
        return jsonify({'error': 'apply doit valoir added|changed|all'}), 400

    # Index des publiees (ref -> mapped/.rdp).
    try:
        pub_index = _published_index()
    except (RdwebNotConfigured, RdwebUnreachable) as e:
        return _error_status(e)

    # Determiner les cibles = liste d'entrees publiees (info dicts).
    targets = []        # [info] a transposer
    errors = []
    if items is not None or refs is not None:
        # items {ref, folder} = identite precise ; refs = tous dossiers du ref.
        for it in (items or []):
            if not isinstance(it, dict):
                errors.append(f"item invalide (attendu objet {{ref, folder}}): {it}")
                continue
            ref = str(it.get('ref', ''))
            folder = it.get('folder', '/')
            info = pub_index.get(_pair_key(ref, folder))
            if info is None:
                errors.append(f"non publiee: {ref} @ {folder}")
            else:
                targets.append(info)
        for r in (refs or []):
            r = str(r)
            matches = [info for info in pub_index.values() if info['ref'] == r]
            if not matches:
                errors.append(f"ref non publiee: {r}")
            else:
                targets.extend(matches)
    else:
        # apply: calculer le differentiel via l'etat transpose.
        conn = None
        try:
            conn = get_guacamole_connection()
            cur = conn.cursor()
            transposed = _transposed(cur)
            tp_params = {t['connection_id']: _get_connection_params(cur, t['connection_id'])
                         for t in transposed}
        except Exception as e:
            return jsonify({'error': f'Erreur base Guacamole: {e}'}), 500
        finally:
            if conn:
                conn.close()
        tp_by_key = {_pair_key(t['remote_app'], t['folder']): t for t in transposed}
        for key, info in pub_index.items():
            match = tp_by_key.get(key)
            if match is None:
                status = 'added'
            else:
                stored = tp_params.get(match['connection_id'], {})
                status = 'drift' if _params_drift(info['mapped'], stored) else 'synced'
            if apply_mode == 'all' and status in ('added', 'drift'):
                targets.append(info)
            elif apply_mode == 'added' and status == 'added':
                targets.append(info)
            elif apply_mode == 'changed' and status == 'drift':
                targets.append(info)

    results = []
    conn = None
    try:
        conn = get_guacamole_connection()
        cur = conn.cursor()
        rdweb_gid = _find_or_create_rdweb_group_id(cur)

        for info in targets:
            ref = info['ref']
            try:
                folder_gid = _find_or_create_folder_group(cur, rdweb_gid, info['folder'])
                conn_name = f"{rdweb.RDWEB_SYNC_PREFIX}{info['title']}"
                params = dict(info['mapped'])
                # Secrets jamais bakes : on ne pose pas password/gateway-password.
                params.pop('password', None)
                params.pop('gateway-password', None)
                # LOGIN jamais bake sur un TEMPLATE : info['mapped'] porte le login
                # du COMPTE DE SERVICE (RDWEB_SA_USER, utilise pour telecharger les
                # .rdp) — il ne doit PAS devenir le login de la connexion. Un template
                # ne dicte pas le login ; il est fourni par le credential de l'user
                # au lancement (build_launch_payload) ou au clone. _update_connection_params
                # purge alors username/gateway-username cote base (nettoie l'existant).
                params.pop('username', None)
                params.pop('gateway-username', None)

                # Existe deja sous ce dossier ? (apparie par remote-app)
                cur.execute(
                    """
                    SELECT c.connection_id FROM guacamole_connection c
                    WHERE c.parent_id = %s AND EXISTS (
                        SELECT 1 FROM guacamole_connection_parameter p
                        WHERE p.connection_id = c.connection_id
                          AND p.parameter_name = 'remote-app'
                          AND p.parameter_value = %s
                    )
                    LIMIT 1
                    """,
                    (folder_gid, ref),
                )
                existing = cur.fetchone()

                # Upsert de la connexion (ON CONFLICT comme rdweb.sync).
                cur.execute(
                    """
                    INSERT INTO guacamole_connection (connection_name, protocol, parent_id)
                    VALUES (%s, 'rdp', %s)
                    ON CONFLICT (connection_name, parent_id)
                        DO UPDATE SET protocol = 'rdp'
                    RETURNING connection_id
                    """,
                    (conn_name, folder_gid),
                )
                cid = cur.fetchone()['connection_id']
                rdweb._update_connection_params(cur, cid, params)
                action = 'updated' if existing else 'created'
                results.append({'ref': ref, 'connectionId': cid, 'action': action})
                logger.info(f"RDWeb transpose: {action} '{conn_name}' (id={cid}) par {request.username}")
            except Exception as e:
                logger.error(f"RDWeb transpose: echec ref '{ref}': {e}")
                errors.append(f"{ref}: {e}")

        conn.commit()
        # Invalider le cache d'enumeration (l'etat a change).
        _sa_cache.pop('apps', None)
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"RDWeb transpose: erreur globale: {e}")
        return jsonify({'error': f'Erreur transpose: {e}'}), 500
    finally:
        if conn:
            conn.close()

    return jsonify({'results': results, 'errors': errors})


@rdweb_sync_bp.route('/api/applications/guacamole-web/remoteapps/transpose', methods=['DELETE'])
@verify_user_header
def rdweb_untranspose():
    """Retire des connexions transposees (sous TEMPLATES/RDWEB uniquement).
    Body (une des formes) :
      {items:[{ref, folder}]}  identite PRECISE (recommande).
      {refs:[...]}             legacy : tous les dossiers pour ce remote-app.
    N'agit QUE sous le sous-arbre RDWEB ; une cible hors de ce sous-arbre est
    ignoree (=> 404 si aucune ne correspond). Purge les sous-dossiers vides."""
    guard = _admin_or_403()
    if guard:
        return guard

    body = request.get_json(silent=True) or {}
    items = body.get('items')
    refs = body.get('refs')
    if items is not None and not isinstance(items, list):
        return jsonify({'error': '"items" doit etre une liste de {ref, folder}'}), 400
    if refs is not None and not isinstance(refs, list):
        return jsonify({'error': '"refs" doit etre une liste'}), 400
    if not items and not refs:
        return jsonify({'error': 'Corps invalide : "items" ou "refs" (liste non vide) requis'}), 400

    removed = []
    pruned = []
    conn = None
    try:
        conn = get_guacamole_connection()
        cur = conn.cursor()
        rdweb_gid = _find_rdweb_group_id(cur)
        transposed = _transposed(cur)
        # Index des connexions transposees : precis (ref+dossier) et legacy (ref).
        by_pair = {}   # _pair_key(remote_app|name, folder) -> [cids]
        by_ref = {}    # remote_app|name -> [cids] (tous dossiers)
        for t in transposed:
            ident = t['remote_app'] or t['name']
            by_pair.setdefault(_pair_key(ident, t['folder']), []).append(t['connection_id'])
            by_ref.setdefault(ident, []).append(t['connection_id'])

        def _drop(cids, label):
            for cid in cids:
                cur.execute("DELETE FROM guacamole_connection_permission WHERE connection_id = %s", (cid,))
                cur.execute("DELETE FROM guacamole_connection_parameter WHERE connection_id = %s", (cid,))
                cur.execute("DELETE FROM guacamole_connection WHERE connection_id = %s", (cid,))
                logger.info(f"RDWeb untranspose: SUPPRIME {label} (id={cid}) par {request.username}")

        for it in (items or []):
            if not isinstance(it, dict):
                continue
            ref = str(it.get('ref', ''))
            cids = by_pair.get(_pair_key(ref, it.get('folder', '/')))
            if not cids:
                continue  # hors TEMPLATES/RDWEB ou inconnue
            _drop(cids, f"ref='{ref}' @ '{it.get('folder', '/')}'")
            removed.append(ref)
        for r in (refs or []):
            r = str(r)
            cids = by_ref.get(r)
            if not cids:
                continue
            _drop(cids, f"ref='{r}' (tous dossiers)")
            removed.append(r)

        # Purge des sous-dossiers devenus vides (pas de connexion ni de groupe enfant).
        if rdweb_gid is not None:
            pruned = _prune_empty_folder_groups(cur, rdweb_gid)
            if pruned:
                logger.info(f"RDWeb untranspose: sous-dossiers vides purges {pruned} par {request.username}")

        conn.commit()
        _sa_cache.pop('apps', None)
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"RDWeb untranspose: erreur: {e}")
        return jsonify({'error': f'Erreur suppression: {e}'}), 500
    finally:
        if conn:
            conn.close()

    if not removed:
        return jsonify({'error': 'Aucune ref correspondante sous TEMPLATES/RDWEB'}), 404
    return jsonify({'removed': removed, 'prunedFolders': pruned})
