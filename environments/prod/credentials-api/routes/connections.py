#!/usr/bin/env python3
"""Routes connexions Guacamole : liste user, templates, clonage, suppression."""

import logging
import os
import re

from flask import Blueprint, request, jsonify

from auth import verify_user_header, ADMIN_GROUPS
from db import (
    get_db_connection, get_all_db_sources, find_db_for_connection,
    user_can_read_connection, published_connection_ids,
)
from config import BASE_MODELES_GROUP_NAME, GUACAMOLE_DEFAULT_SOURCE, GUACAMOLE_USER_GROUP
from guacamole import (
    _find_root_group_id, _find_templates_group_id, find_base_modeles_group_id,
    _find_or_create_user_group, _grant_read_permission, _grant_group_read_permission,
    strip_template_secrets, TEMPLATE_SECRET_PARAMS, set_connection_params,
    delete_connection_params, sync_user_groups,
)
import credential_store as store
import roles
from guac_agent import provision_drive

# Domaine AD par defaut pose sur les copies de connexions (username + gateway).
# Meme source que la synchro RDWeb (RDWEB_DOMAIN), defaut EXAMPLE.
from guac_folders import (  # sous-chemin et miroir des dossiers (clone)
    template_subpath,
    ensure_subfolders,
    validate_template_snapshot,
)

_AD_DOMAIN = os.environ.get('RDWEB_DOMAIN', 'EXAMPLE')


class _BatchAborted(Exception):
    """Un element d'un lot a echoue : le lot entier est annule. Porte l'element
    fautif pour que le rapport le designe, au lieu d'un compte d'erreurs."""

    def __init__(self, item, reason):
        super().__init__(f'{item}: {reason}')
        self.item = item
        self.reason = reason

logger = logging.getLogger(__name__)

connections_bp = Blueprint('connections', __name__)


def _templates_subtree_gids(cur, tpl_gid):
    """Ids de groupe du SOUS-ARBRE TEMPLATES (le groupe ET ses descendants).
    Un template RDWeb vit sous TEMPLATES/RDWEB/<dossier> : le flag is_template ne
    peut pas se limiter au parent direct == TEMPLATES, sinon aucun template RDWeb
    n'est reconnu (et le menu « Copier vers un user » n'apparait jamais)."""
    if tpl_gid is None:
        return set()
    cur.execute("""
        WITH RECURSIVE sub AS (
            SELECT connection_group_id FROM guacamole_connection_group
            WHERE connection_group_id = %s
            UNION ALL
            SELECT g.connection_group_id FROM guacamole_connection_group g
            JOIN sub ON g.parent_id = sub.connection_group_id
        )
        SELECT connection_group_id FROM sub
    """, (tpl_gid,))
    return {r['connection_group_id'] for r in cur.fetchall()}


def _list_connections_admin():
    """Vue ADMIN enrichie de la liste des connexions Guacamole : arborescence
    complete (toutes sources) avec dossiers, connexions, utilisateurs READ,
    credentials lies, sessions actives et etats login/mdp. Servie par
    GET /api/applications/guacamole-web/connections quand l'appelant est admin
    (l'« admin » est un DROIT qui enrichit la reponse, pas une URL distincte)."""
    all_data = []
    errors = []

    for src in get_all_db_sources():
        conn = None
        cur = None
        try:
            conn = get_db_connection(src['db_info'])
            cur = conn.cursor()

            # Dossiers (connection_groups)
            cur.execute("""
                SELECT connection_group_id, connection_group_name, type, parent_id
                FROM guacamole_connection_group
                ORDER BY connection_group_name
            """)
            folders = cur.fetchall()
            # Source sur chaque folder : le front en a besoin pour regrouper les
            # connexions multi-source. Sans ca, les connexions d'une source != local
            # sont aplaties hors de leur dossier (« Sans dossier »).
            for _f in folders:
                _f['source'] = src['name']
            # Groupe des modeles (templates) de cette source -> flag is_template.
            _tpl_gid = _find_templates_group_id(cur)
            _tpl_sub = _templates_subtree_gids(cur, _tpl_gid)

            # Connexions avec utilisateurs affectes
            cur.execute("""
                SELECT
                    c.connection_id,
                    c.connection_name,
                    c.protocol,
                    c.parent_id,
                    cg.connection_group_name AS folder_name
                FROM guacamole_connection c
                LEFT JOIN guacamole_connection_group cg
                    ON cg.connection_group_id = c.parent_id
                ORDER BY cg.connection_group_name NULLS FIRST, c.connection_name
            """)
            connections = cur.fetchall()

            # Permissions READ par connexion
            cur.execute("""
                SELECT cp.connection_id, e.name AS username
                FROM guacamole_connection_permission cp
                JOIN guacamole_entity e ON e.entity_id = cp.entity_id
                WHERE e.type = 'USER' AND cp.permission = 'READ'
            """)
            perms = {}
            for row in cur.fetchall():
                perms.setdefault(row['connection_id'], []).append(row['username'])

            # Credentials actifs par connexion (modele v3 : bindings + comptes).
            # Ces tables (sportal_credential_binding / _account) vivent dans la
            # base PORTAIL, pas dans la base Guacamole que pointe `cur` : on ouvre
            # une connexion PORTAIL dediee. Le filtre `b.source = src['name']`
            # rattache les bindings a la source Guacamole courante.
            creds = {}
            pconn = None
            pcur = None
            try:
                pconn = get_db_connection()  # base portail (defaut)
                pcur = pconn.cursor()
                pcur.execute("""
                    SELECT EXISTS (
                        SELECT 1 FROM information_schema.tables
                        WHERE table_name = 'sportal_credential_binding'
                    )
                """)
                if pcur.fetchone()['exists']:
                    pcur.execute("""
                        SELECT b.connection_id, b.owner_username AS username, a.login AS ad_login
                        FROM sportal_credential_binding b
                        JOIN sportal_credential_account a ON a.id = b.credential_account_id
                        WHERE a.is_active = TRUE AND b.source = %s
                    """, (src['name'],))
                    for row in pcur.fetchall():
                        creds.setdefault(row['connection_id'], []).append({
                            'username': row['username'],
                            'ad_login': row['ad_login'],
                        })
            finally:
                if pcur:
                    pcur.close()
                if pconn:
                    pconn.close()

            # Connexions actives (end_date IS NULL dans l'historique)
            cur.execute("""
                SELECT h.connection_id, h.username, h.remote_host, h.start_date
                FROM guacamole_connection_history h
                WHERE h.end_date IS NULL
            """)
            active = {}
            for row in cur.fetchall():
                active.setdefault(row['connection_id'], []).append({
                    'username': row['username'],
                    'remote_host': row['remote_host'],
                    'since': row['start_date'].isoformat() if row['start_date'] else None,
                })

            # Etat login/mdp par connexion (en dur / variable / vide) + login_value
            if connections:
                cids_admin = [c['connection_id'] for c in connections]
                cur.execute("""
                    SELECT connection_id, parameter_name, parameter_value
                    FROM guacamole_connection_parameter
                    WHERE connection_id = ANY(%s)
                      AND parameter_name IN ('username', 'password', 'hostname', 'gateway-hostname', 'security')
                """, (cids_admin,))
                _states_admin = {cid: {'login': 'empty', 'password': 'empty', 'login_value': None} for cid in cids_admin}
                _net_admin = {cid: {'hostname': None, 'has_gateway': False, 'security': None} for cid in cids_admin}
                for row in cur.fetchall():
                    cid = row['connection_id']
                    pname = row['parameter_name']
                    pval = row['parameter_value'] or ''
                    if pname == 'hostname':
                        _net_admin[cid]['hostname'] = pval or None
                        continue
                    if pname == 'gateway-hostname':
                        _net_admin[cid]['has_gateway'] = bool(pval)
                        continue
                    if pname == 'security':
                        _net_admin[cid]['security'] = pval or None
                        continue
                    key = 'login' if pname == 'username' else 'password'
                    if pval.startswith('${GUAC_') and pval.endswith('}'):
                        _states_admin[cid][key] = 'variable'
                    elif pval:
                        _states_admin[cid][key] = 'hardcoded'
                        if key == 'login':
                            _states_admin[cid]['login_value'] = pval
                    else:
                        _states_admin[cid][key] = 'empty'
            else:
                _states_admin = {}
                _net_admin = {}

            # Compte credential lie par l'ADMIN APPELANT a chaque connexion
            # (selecteur "Compte utilise" + bouton Lancer cote admin : l'admin
            # teste avec SON compte, jamais celui d'un autre).
            bound_admin = store.get_bound_credentials(
                request.username, [c['connection_id'] for c in connections], src['name']
            ) if connections else {}

            _published = published_connection_ids(cur, [c['connection_id'] for c in connections])

            # Assembler
            for c in connections:
                cid = c['connection_id']
                c['users_read'] = perms.get(cid, [])
                c['credentials'] = creds.get(cid, [])
                c['bound_credential'] = bound_admin.get(cid)
                c['active_sessions'] = active.get(cid, [])
                c['source'] = src['name']
                _st = _states_admin.get(cid, {'login': 'empty', 'password': 'empty', 'login_value': None})
                c['login_state'] = _st['login']
                c['password_state'] = _st['password']
                c['login_value'] = _st.get('login_value')
                _net = _net_admin.get(cid, {'hostname': None, 'has_gateway': False, 'security': None})
                c['hostname'] = _net['hostname']
                c['has_gateway'] = _net['has_gateway']
                # Mode d'auth deduit du 'security' : rdp = NTLM (downgrade), sinon Kerberos.
                c['auth_mode'] = 'ntlm' if _net.get('security') == 'rdp' else 'kerberos'
                # Modele = connexion du groupe Templates (clonable, sans creds).
                c['is_template'] = c.get('parent_id') in _tpl_sub
                c['published'] = cid in _published

            all_data.append({
                'source': src['name'],
                'folders': folders,
                'connections': connections,
            })

        except Exception as e:
            logger.error(f"Erreur list_connections (admin) sur {src['name']}: {e}")
            errors.append(f"{src['name']}: {str(e)}")
        finally:
            if cur:
                cur.close()
            if conn:
                conn.close()

    result = {'sources': all_data}
    if errors:
        result['errors'] = errors
    return jsonify(result)


@connections_bp.route('/api/applications/guacamole-web/history', methods=['GET'])
@verify_user_header
def user_connection_history():
    """Dernieres connexions Guacamole d'un utilisateur (?user=<login>,
    guacamole_connection_history, toutes instances), recentes d'abord.
    Capacite users.search, cible dans le perimetre. Une instance injoignable est
    listee dans `unavailable`, jamais confondue avec « aucune connexion »."""
    login = (request.args.get('user') or '').strip()
    if not login:
        return jsonify({'error': 'parametre user requis', 'code': 'bad_request'}), 400
    try:
        limit = max(1, min(int(request.args.get('limit', 5)), 50))
    except ValueError:
        return jsonify({'error': 'limit invalide', 'code': 'bad_request'}), 400
    refus = roles.require_capability('users.search')
    if refus:
        return refus
    try:
        refus = roles.check_target(login)
    except roles.KeycloakUnavailable:
        return roles.kc_unavailable()
    if refus:
        return refus
    rows, unavailable = [], []
    for src in get_all_db_sources():
        conn = None
        try:
            conn = get_db_connection(src['db_info'])
            cur = conn.cursor()
            cur.execute(
                """SELECT connection_name, start_date, end_date
                   FROM guacamole_connection_history
                   WHERE LOWER(username) = LOWER(%s)
                   ORDER BY start_date DESC LIMIT %s""", (login, limit))
            for r in cur.fetchall():
                rows.append({
                    'connection': r['connection_name'],
                    'start': r['start_date'].isoformat() if r['start_date'] else None,
                    'end': r['end_date'].isoformat() if r['end_date'] else None,
                    'source': src['name']})
        except Exception:
            logger.warning("historique guacamole indisponible pour %s (source %s)",
                           login, src['name'], exc_info=True)
            unavailable.append(src['name'])
        finally:
            if conn:
                conn.close()
    rows.sort(key=lambda x: x['start'] or '', reverse=True)
    return jsonify({'user': login, 'connections': rows[:limit], 'unavailable': unavailable})


@connections_bp.route('/api/applications/guacamole-web/connections', methods=['GET'])
@verify_user_header
def list_connections():
    """Liste les connexions Guacamole, scopee par les DROITS de l'appelant.

    - Appelant ADMIN (example-admin-portail, example-admin-guacamole) : forme ENRICHIE
      {sources:[{source, folders, connections}]} — arborescence complete de
      toutes les connexions avec users_read, credentials, sessions actives et
      etats login/mdp (Administration > Connexions Guacamole).
    - Appelant USER (example-user-guacamole) : forme user {connections[], folders[]},
      filtre strict par les permissions READ de guacamole_connection_permission.

    « Admin » est un DROIT verifie ici qui enrichit la reponse — pas une URL
    distincte. Inclut has_guac_variables et has_credential (vue user)."""
    if ADMIN_GROUPS.intersection(request.groups):
        return _list_connections_admin()

    username = request.username
    all_connections = []
    errors = []

    # Connexions avec un credential (binding v3 actif) — calcule une fois.
    try:
        cids_with_cred = store.connection_ids_with_credential(username)
    except Exception as e:
        logger.warning(f"connection_ids_with_credential indisponible: {e}")
        cids_with_cred = set()

    # Strict : seul example-user-guacamole donne acces a "Mes connexions". Un admin
    # est deja parti sur la vue enrichie plus haut (_list_connections_admin) ;
    # ici on ne sert que la vue user filtree.
    # Cf docs/04-modules/portal/moncompte-ma-connexion-rdp.md.
    if GUACAMOLE_USER_GROUP not in request.groups:
        # Prerequis INVISIBLE jusqu'ici : l'ecran restait vide sans dire pourquoi.
        # On nomme le groupe manquant, pour que l'utilisateur — ou son
        # correspondant — sache quoi demander.
        return jsonify({
            'connections': [],
            'errors': [],
            'access_denied': True,
            'reason': 'no_guacamole_user_group',
            'requiredGroup': GUACAMOLE_USER_GROUP,
            'message': ("Vos connexions distantes ne s'affichent pas : votre compte "
                        "n'appartient pas au groupe " + GUACAMOLE_USER_GROUP + "."),
        })

    all_folders = []
    for src in get_all_db_sources():
        conn = None
        cur = None
        try:
            conn = get_db_connection(src['db_info'])
            cur = conn.cursor()

            # Projection des groupes du jeton dans Guacamole AVANT de lister : la
            # requete ci-dessous honore deja les droits portes par un groupe, mais
            # ils n'atteignent un utilisateur que si son appartenance existe en
            # base — et rien ne l'y met (le JSON d'authentification ne transporte
            # pas les groupes). Sans cette projection, publier une connexion aupres
            # d'un groupe ne se verrait nulle part.
            try:
                sync_user_groups(cur, username, getattr(request, 'groups', []))
                conn.commit()
            except Exception:
                logger.warning("Projection des groupes impossible sur %s pour %s",
                               src['name'], username, exc_info=True)

            # Liste des dossiers (pour permettre au frontend de construire
            # une arborescence hierarchique via parent_id). Tous les dossiers
            # sont renvoyes : filtrage cote front selon visibilite reelle.
            cur.execute("""
                SELECT connection_group_id, connection_group_name, type, parent_id
                FROM guacamole_connection_group
                ORDER BY connection_group_name
            """)
            src_folders = cur.fetchall()
            for f in src_folders:
                f['source'] = src['name']
            all_folders.extend(src_folders)

            # Vue user STRICTE : permissions READ uniquement (directes ou
            # via user_group Guacamole). Plus de by-pass admin ici : la vue
            # admin globale (enrichie) est servie par la meme URL via
            # _list_connections_admin lorsque l'appelant est admin.
            cur.execute("""
                SELECT DISTINCT c.connection_id, c.connection_name, c.protocol,
                       c.parent_id,
                       cg.connection_group_name AS folder_name,
                       EXISTS (
                           SELECT 1 FROM guacamole_connection_parameter p
                           WHERE p.connection_id = c.connection_id
                           AND p.parameter_value LIKE '${GUAC_%%}'
                       ) AS has_guac_variables
                FROM guacamole_connection c
                LEFT JOIN guacamole_connection_group cg ON cg.connection_group_id = c.parent_id
                WHERE c.connection_id IN (
                    -- Permissions directes sur l'utilisateur
                    SELECT cp.connection_id
                    FROM guacamole_connection_permission cp
                    JOIN guacamole_entity e ON e.entity_id = cp.entity_id
                    WHERE e.name = %s AND e.type = 'USER' AND cp.permission = 'READ'

                    UNION

                    -- Permissions via les groupes d'utilisateurs Guacamole
                    SELECT cp.connection_id
                    FROM guacamole_connection_permission cp
                    JOIN guacamole_entity e ON e.entity_id = cp.entity_id
                    JOIN guacamole_user_group ug ON ug.entity_id = e.entity_id
                    JOIN guacamole_user_group_member ugm ON ugm.user_group_id = ug.user_group_id
                    JOIN guacamole_entity ue ON ue.entity_id = ugm.member_entity_id
                    WHERE ue.name = %s AND ue.type = 'USER' AND cp.permission = 'READ'
                )
                ORDER BY c.connection_name
            """, (username, username))

            connections = cur.fetchall()
            _tpl_gid = _find_templates_group_id(cur)  # groupe des modeles (flag is_template)
            _tpl_sub = _templates_subtree_gids(cur, _tpl_gid)

            # Ajouter has_credential (binding v3) + etats login/mdp par connexion.
            if connections:
                cids = [c['connection_id'] for c in connections]

                # Etat du login/mdp par connexion : en dur / variable $GUAC_* / vide.
                # Permet au frontend d'afficher des badges sans deviner.
                cur.execute("""
                    SELECT connection_id, parameter_name, parameter_value
                    FROM guacamole_connection_parameter
                    WHERE connection_id = ANY(%s)
                      AND parameter_name IN ('username', 'password')
                """, (cids,))
                _param_states = {cid: {'login': 'empty', 'password': 'empty', 'login_value': None} for cid in cids}
                for row in cur.fetchall():
                    cid = row['connection_id']
                    pname = row['parameter_name']
                    pval = row['parameter_value'] or ''
                    key = 'login' if pname == 'username' else 'password'
                    if pval.startswith('${GUAC_') and pval.endswith('}'):
                        _param_states[cid][key] = 'variable'
                    elif pval:
                        _param_states[cid][key] = 'hardcoded'
                        # Expose la valeur du login en dur (non sensible) pour affichage.
                        # NE JAMAIS exposer le mot de passe en dur - seul l'etat 'hardcoded' est renvoye.
                        if key == 'login':
                            _param_states[cid]['login_value'] = pval
                    else:
                        _param_states[cid][key] = 'empty'

                # Compte credential lie par l'utilisateur a chaque connexion
                # (selecteur "Compte utilise" + bouton Lancer cote front).
                bound = store.get_bound_credentials(username, cids, src['name'])

                _published = published_connection_ids(cur, cids)
                for c in connections:
                    c['source'] = src['name']
                    c['published'] = c['connection_id'] in _published
                    c['has_credential'] = c['connection_id'] in cids_with_cred
                    c['bound_credential'] = bound.get(c['connection_id'])
                    st = _param_states.get(c['connection_id'], {'login': 'empty', 'password': 'empty', 'login_value': None})
                    c['login_state'] = st['login']
                    c['password_state'] = st['password']
                    c['login_value'] = st.get('login_value')
                    c['is_template'] = c['parent_id'] in _tpl_sub

            all_connections.extend(connections)

        except Exception as e:
            logger.error(f"Erreur list_connections sur {src['name']}: {e}")
            errors.append(f"{src['name']}: {str(e)}")
        finally:
            if cur:
                cur.close()
            if conn:
                conn.close()

    all_connections.sort(key=lambda c: c['connection_name'])
    result = {'connections': all_connections, 'folders': all_folders}
    if errors:
        result['errors'] = errors
    return jsonify(result)


@connections_bp.route('/api/applications/guacamole-web/connection-groups/templates', methods=['GET'])
@verify_user_header
def list_templates():
    """Liste les connexions-templates disponibles (dans le groupe Templates ou ROOT).
    Supporte multi-DB via le parametre ?source= (defaut: toutes les sources)."""
    requested_source = request.args.get('source')
    all_templates = []
    errors = []

    for src in get_all_db_sources():
        if requested_source and src['name'] != requested_source:
            continue

        conn = None
        cur = None
        try:
            conn = get_db_connection(src['db_info'])
            cur = conn.cursor()

            # Chercher le groupe Templates
            templates_group_id = _find_templates_group_id(cur)

            if templates_group_id is not None:
                # Connexions de TOUT le SOUS-ARBRE Templates (le groupe ET ses
                # descendants : TEMPLATES/RDWEB/<collection>/…). Se limiter aux
                # enfants directs masquait les RemoteApp RDWeb (un niveau plus bas)
                # -> un user non-admin n'aurait aucun modele RemoteApp a copier.
                _tpl_sub = _templates_subtree_gids(cur, templates_group_id)
                cur.execute("""
                    SELECT c.connection_id, c.connection_name, c.protocol,
                           c.parent_id, c.max_connections, c.max_connections_per_user,
                           cg.connection_group_name AS folder_name
                    FROM guacamole_connection c
                    LEFT JOIN guacamole_connection_group cg ON cg.connection_group_id = c.parent_id
                    WHERE c.parent_id = ANY(%s)
                    ORDER BY c.connection_name
                """, (list(_tpl_sub),))
            else:
                # Fallback: connexions dans ROOT (parent_id = root_group_id ou NULL)
                root_id = _find_root_group_id(cur)
                if root_id is not None:
                    cur.execute("""
                        SELECT connection_id, connection_name, protocol,
                               parent_id, max_connections, max_connections_per_user
                        FROM guacamole_connection
                        WHERE parent_id = %s OR parent_id IS NULL
                        ORDER BY connection_name
                    """, (root_id,))
                else:
                    cur.execute("""
                        SELECT connection_id, connection_name, protocol,
                               parent_id, max_connections, max_connections_per_user
                        FROM guacamole_connection
                        WHERE parent_id IS NULL
                        ORDER BY connection_name
                    """)

            templates = cur.fetchall()
            for t in templates:
                # Recuperer quelques parametres utiles pour l'affichage
                cur.execute("""
                    SELECT parameter_name, parameter_value
                    FROM guacamole_connection_parameter
                    WHERE connection_id = %s
                    AND parameter_name IN ('hostname', 'port', 'gateway-hostname', 'security', 'domain',
                                           'username', 'password', 'gateway-username', 'gateway-password')
                """, (t['connection_id'],))
                params = {row['parameter_name']: row['parameter_value'] for row in cur.fetchall()}

                # Invariant : un modele ne porte ni identite ni secret. On le
                # SIGNALE (l'admin nettoie) sans rien supprimer d'autorite, et sans
                # exposer la moindre valeur — seuls les noms remontent.
                warnings = validate_template_snapshot({'parameters': params})

                all_templates.append({
                    'connection_id': t['connection_id'],
                    'connection_name': t['connection_name'],
                    'protocol': t['protocol'],
                    'source': src['name'],
                    'folder': t.get('folder_name') or '',
                    'hostname': params.get('hostname', ''),
                    'port': params.get('port', ''),
                    'has_gateway': 'gateway-hostname' in params,
                    'security': params.get('security', ''),
                    'domain': params.get('domain', ''),
                    'warnings': warnings,
                })

        except Exception as e:
            logger.error(f"Erreur list_templates sur {src['name']}: {e}")
            errors.append(f"{src['name']}: {str(e)}")
        finally:
            if cur:
                cur.close()
            if conn:
                conn.close()

    all_templates.sort(key=lambda t: t['connection_name'])
    result = {'templates': all_templates}
    if errors:
        result['errors'] = errors
    return jsonify(result)


def _connection_is_in_templates_subtree(cur, connection_id):
    """True si la connexion appartient au SOUS-ARBRE du groupe "Templates" : le
    groupe lui-meme OU n'importe quel sous-groupe (ex. TEMPLATES/RDWEB). Remplace
    l'ancien controle "parent direct == Templates" qui excluait a tort les
    templates RDWeb (un niveau plus bas). Fallback historique (templates a la
    racine) si aucun groupe Templates n'existe."""
    tpl_gid = _find_templates_group_id(cur)
    if tpl_gid is None:
        cur.execute("SELECT parent_id FROM guacamole_connection WHERE connection_id = %s", (connection_id,))
        row = cur.fetchone()
        if not row:
            return False
        return row['parent_id'] == _find_root_group_id(cur) or row['parent_id'] is None
    cur.execute("""
        WITH RECURSIVE sub AS (
            SELECT connection_group_id FROM guacamole_connection_group WHERE connection_group_id = %s
            UNION ALL
            SELECT g.connection_group_id FROM guacamole_connection_group g
            JOIN sub ON g.parent_id = sub.connection_group_id
        )
        SELECT 1 FROM guacamole_connection c
        JOIN sub ON c.parent_id = sub.connection_group_id
        WHERE c.connection_id = %s
        LIMIT 1
    """, (tpl_gid, connection_id))
    return cur.fetchone() is not None


def _resolved_clone_params(cur, template_id, login, auth_mode, override_hostname=None):
    """Parametres FINAUX qu'une copie portera, sans rien ecrire. SOURCE UNIQUE
    partagee par l'apercu (avant validation) et par l'ecriture : ce que l'admin
    voit est exactement ce qui sera pose.

    CATALOGUE COMPLET, puis copie fidele. On part du socle de TOUS les parametres
    documentes pour le protocole (guac_params, extrait de la doc Guacamole 1.6.0),
    a vide, puis on applique les valeurs du template par-dessus. Deux effets :
    le nombre de parametres devient CONSTANT pour un protocole donne, et un
    parametre non utilise reste VISIBLE au lieu de disparaitre — c'est ce qui
    rendait le reglage penible, il fallait connaitre le nom par coeur pour
    l'ajouter.

    Les valeurs du template sont reprises SANS exception — `security` (y compris
    `any`), `resize-method`, le cookie `load-balance-info`, la RemoteApp, tout.
    Seuls les VRAIS secrets (`password`, `gateway-password`, `sftp-password`...)
    ne sont ni stockes ni materialises : ils sont injectes au lancement.

    Par-dessus la copie fidele, on pose UNIQUEMENT l'identite du proprietaire
    selon le protocole choisi (NTLM : login nu + domaine NetBIOS ; Kerberos :
    UPN + domaine vide). On NE force PAS `security` : la valeur du template fait
    foi. Le lecteur reste isole par utilisateur."""
    from rdweb import guac_auth_params
    import guac_params

    # SOCLE COMPLET du protocole, AVANT les valeurs du template. Guacamole ne
    # stocke que les parametres explicitement renseignes : sans ce socle, une
    # copie ne porte que les lignes presentes sur le modele, le compte varie
    # d'une connexion a l'autre (64, 31, 29, 27... constate en base) et un
    # parametre laisse par defaut n'apparait nulle part — donc impossible a
    # renseigner sans le connaitre de tete. Vide = non renseigne pour Guacamole :
    # le comportement ne change pas, le parametre devient visible.
    cur.execute("SELECT protocol FROM guacamole_connection WHERE connection_id = %s", (template_id,))
    _row = cur.fetchone()
    params = guac_params.socle(_row['protocol'] if _row else '')

    cur.execute("""SELECT parameter_name, parameter_value
                   FROM guacamole_connection_parameter WHERE connection_id = %s""", (template_id,))
    params.update({r['parameter_name']: r['parameter_value']
                   for r in cur.fetchall() if r['parameter_name'] not in TEMPLATE_SECRET_PARAMS})

    # SEUL ajout par-dessus la copie fidele : l'identite du proprietaire. Elle est
    # indispensable car le lancement LIT le login dans les parametres de la
    # connexion (params['username']) et n'injecte que le mot de passe ; un
    # template est volontairement sans identite (le login est celui du copieur,
    # pas un compte partage). On ne touche NI security, NI resize, NI le cookie,
    # NI quoi que ce soit d'autre : le template en decide.
    ident = guac_auth_params(auth_mode, login)
    ident.pop('security', None)                       # le template decide de security
    params['username'] = ident.get('username', login)
    params['domain'] = ident.get('domain', '')
    if override_hostname:
        params['hostname'] = override_hostname
    if (params.get('gateway-hostname') or '').strip():
        gw = guac_auth_params(auth_mode, login, gateway=True)
        params['gateway-username'] = gw.get('gateway-username', login)
        params['gateway-domain'] = gw.get('gateway-domain', '')
    return params


def _perform_clone(cur, template_id, effective_user, *, custom_name=None,
                   verbatim_name=False, ad_login=None, override_hostname=None,
                   fixed_subpath=None, auth_mode='ntlm'):
    """Coeur du clonage, partage par les endpoints qui l'exposent (clone,
    bulk-clone, et la resolution template->copie perso du launch). N'est PAS un
    utilitaire hors-API : c'est l'implementation commune de ces routes.

    Cree (ou retourne) la copie d'un template dans le dossier dedie de
    effective_user. IDEMPOTENT : si une connexion de meme nom existe deja dans le
    dossier, la retourne (created=False) sans recreer ni toucher ses parametres. L'appelant a deja valide
    que template_id est un template (_connection_is_in_templates_subtree) et gere
    la transaction (commit) + l'ownership/binding v3 (post-commit, autre base).

    Nom de la copie :
      custom_name fourni      -> custom_name
      verbatim_name=True      -> nom du template tel quel (converge avec la synchro
                                 RDWeb per-user et le bulk -> une seule copie/canon)
      sinon                   -> "<user> - <nom template>" (flux clone manuel)

    AUCUN SECRET n'est ecrit en base : ni le mot de passe du modele (jamais copie),
    ni celui fourni a la creation. Le credential vit dans le magasin chiffre et est
    injecte dans `password` et `gateway-password` au seul moment du lancement
    (build_launch_payload). Persister le secret ici le dupliquait en clair dans la
    base Guacamole, sans rien apporter.

    Retourne (connection_id, clone_name, created, protocol). Leve ValueError si le
    template est introuvable."""
    cur.execute("""
        SELECT connection_id, connection_name, protocol, parent_id,
               max_connections, max_connections_per_user
        FROM guacamole_connection WHERE connection_id = %s
    """, (template_id,))
    template = cur.fetchone()
    if template is None:
        raise ValueError('template introuvable')

    user_group_id = _find_or_create_user_group(cur, effective_user)
    _grant_group_read_permission(cur, effective_user, user_group_id)

    # Le partage de l'utilisateur naît ICI, avec son empreinte Guacamole — et non
    # par effet de bord d'une première session RDP ou d'un premier upload. Sans
    # cela, un utilisateur jamais connecté n'a pas de dossier, et le navigateur
    # éphémère (qui l'exige AVANT de démarrer) échoue. L'agent hôte est le seul à
    # pouvoir l'écrire ; l'opération est idempotente.
    # Non bloquant pour le clone : une connexion sans partage reste utilisable
    # (le partage sert au transfert de fichiers, pas à l'ouverture de session).
    ok, detail = provision_drive(effective_user)
    if not ok:
        logger.warning("Partage non provisionne pour %s : %s", effective_user, detail)

    # #17 : reproduire la sous-arborescence source (TEMPLATES/RDWEB/Microsoft
    # Office/…) SOUS le dossier de l'utilisateur, au lieu d'aplatir toutes les
    # copies à sa racine. target_gid = dossier feuille miroir (ou le dossier user
    # si le template est directement sous TEMPLATES).
    # fixed_subpath (ex. ['PRIVCONN']) : dossier IMPOSE sous le dossier user, a
    # la place du miroir — une copie de bac a sable ne suit pas le modele.
    if fixed_subpath is not None:
        target_gid = ensure_subfolders(cur, user_group_id, fixed_subpath, effective_user)
    else:
        tpl_gid = _find_templates_group_id(cur)
        target_gid = ensure_subfolders(
            cur, user_group_id, template_subpath(cur, template['parent_id'], tpl_gid), effective_user)

    if custom_name:
        clone_name = custom_name
    elif verbatim_name:
        clone_name = template['connection_name']
    else:
        clone_name = f"{effective_user} - {template['connection_name']}"

    cur.execute("""
        SELECT connection_id FROM guacamole_connection
        WHERE connection_name = %s AND parent_id = %s
    """, (clone_name, target_gid))
    existing = cur.fetchone()
    if existing:
        # Copie deja presente : on la RETOURNE telle quelle. Ses parametres ont pu
        # etre regles apres la copie (adresse, domaine, login) ; une recopie, ou le
        # lancement du modele, ne les ecrase pas. Pour repartir du modele :
        # supprimer la copie, puis recopier.
        eid = existing['connection_id']
        _grant_read_permission(cur, effective_user, eid)
        return eid, clone_name, False, template['protocol']

    cur.execute("""
        INSERT INTO guacamole_connection
            (connection_name, protocol, parent_id, max_connections, max_connections_per_user)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING connection_id
    """, (clone_name, template['protocol'], target_gid,
          template['max_connections'], template['max_connections_per_user']))
    new_id = cur.fetchone()['connection_id']

    # Parametres FINAUX de la copie : SOURCE UNIQUE _resolved_clone_params, celle
    # que l'apercu affiche avant validation. Aucun secret ; identite + securite
    # selon le protocole choisi (NTLM par defaut) ; lecteur isole ; gateway
    # projetee. Le mot de passe reste hors base (injecte au lancement).
    login = ad_login or effective_user
    resolved = _resolved_clone_params(cur, template_id, login, auth_mode,
                                      override_hostname=(override_hostname or None))
    for _pname, _pval in resolved.items():
        cur.execute("""
            INSERT INTO guacamole_connection_parameter (connection_id, parameter_name, parameter_value)
            VALUES (%s, %s, %s)
            ON CONFLICT (connection_id, parameter_name) DO UPDATE SET parameter_value = EXCLUDED.parameter_value
        """, (new_id, _pname, str(_pval)))

    _grant_read_permission(cur, effective_user, new_id)
    return new_id, clone_name, True, template['protocol']


#: Les cinq modeles fondateurs. Le constructeur vient de rdweb.py : c'est lui
#: qui sait ce qu'est une RemoteApp de ferme (bloc commun, gateway, trio
#: application/argument/cookie). Chacun pose le CATALOGUE COMPLET du protocole
#: (guac_params) : nombre de parametres constant, et un parametre non utilise
#: reste visible au lieu de disparaitre.
MODELES_DE_BASE = {
    'remoteapp':     ('rdp', "Modele RemoteApp (ferme RDS)"),
    'remotesession': ('rdp', "Modele session bureau (ferme RDS)"),
    'rdp':           ('rdp', "Modele RDP direct (hors ferme)"),
    'ssh':           ('ssh', "Modele SSH"),
    'vnc':           ('vnc', "Modele VNC"),
}


def _params_modele_de_base(kind, hostname, port=None, gateway_host=None):
    """Parametres du modele demande, sans rien ecrire. Les constructeurs vivent
    dans rdweb.py — un seul endroit sait composer un modele."""
    import rdweb
    if kind == 'remoteapp':
        # Modele VIERGE : le trio (application, argument, cookie) est propre a
        # chaque appli publiee et se renseigne ensuite, ou vient de la synchro
        # RDWeb qui, elle, le lit dans le .rdp.
        return rdweb.build_remoteapp_template('', '', '', hostname, gateway_host)
    if kind == 'remotesession':
        return rdweb.build_rds_session_template(hostname, gateway_host)
    if kind == 'rdp':
        return rdweb.build_direct_template(hostname)
    if kind == 'ssh':
        return rdweb.build_ssh_template(hostname, port)
    if kind == 'vnc':
        return rdweb.build_vnc_template(hostname, port)
    raise ValueError('modele inconnu')


@connections_bp.route('/api/applications/guacamole-web/connections/base-templates', methods=['POST'])
@verify_user_header
def create_base_template():
    """Cree un des cinq modeles fondateurs dans TEMPLATES/BASE_MODELES (ADMIN).

    Range a part des imports RDWeb (TEMPLATES/RDWEB) pour qu'un menage cote
    RDWeb ne les emporte pas, mais DANS le sous-arbre TEMPLATES : c'est lui qui
    porte le droit de cloner et le drapeau is_template.

    Le modele porte le CATALOGUE COMPLET de son protocole, valeurs vides
    comprises — 80 parametres en RDP, 43 en SSH, 46 en VNC. Aucun secret n'est
    ecrit : ni mot de passe, ni cle, ni passphrase (injectes au lancement).

    Body: {kind, name, hostname, port?, gateway_host?}
      kind : remoteapp | remotesession | rdp | ssh | vnc
    Reponse: {connection_id, name, protocol, parameters}. IDEMPOTENT : un modele
    de meme nom deja present est retourne tel quel (created=false)."""
    if not ADMIN_GROUPS.intersection(request.groups):
        return jsonify({'error': 'Acces reserve aux admins'}), 403

    body = request.get_json(silent=True) or {}
    kind = (body.get('kind') or '').strip().lower()
    if kind not in MODELES_DE_BASE:
        return jsonify({'error': 'kind attendu parmi : %s' % ', '.join(sorted(MODELES_DE_BASE)),
                        'code': 'bad_request'}), 400
    # L'inventaire fournit le DEFAUT, il n'interdit rien. Pour un modele de
    # ferme, le broker et la gateway viennent de sportal_rdweb_broker_host /
    # _gateway_host : on ne les saisit pas a chaque fois. Mais un admin qui cree
    # SON modele sur un autre hote le pose dans la requete, et c'est sa valeur
    # qui s'applique — creer un modele est un geste manuel, pas une synchro.
    #
    # A ne pas confondre avec la synchro RDWeb : la, le .rdp est une OBSERVATION
    # et ne doit PAS redefinir la topologie (cf. map_rdp_to_guac_params). Ici
    # c'est une personne qui decide.
    import rdweb as _rdweb
    hostname = (body.get('hostname') or '').strip()
    if not hostname and kind in ('remoteapp', 'remotesession'):
        hostname = (_rdweb.RDWEB_BROKER_HOST or '').strip()
    if not hostname:
        return jsonify({'error': '"hostname" requis (aucun broker dans l\'inventaire)',
                        'code': 'bad_request'}), 400

    protocole, libelle = MODELES_DE_BASE[kind]
    nom = (body.get('name') or libelle).strip()[:120]

    try:
        params = _params_modele_de_base(kind, hostname, body.get('port'),
                                        body.get('gateway_host'))
    except ValueError as e:
        return jsonify({'error': str(e), 'code': 'bad_request'}), 400

    # La base VISEE est celle de GUACAMOLE, pas celle du portail : les tables
    # guacamole_* n'existent que la. `get_db_connection()` sans argument ouvre le
    # portail — c'est ce qui faisait echouer la creation sur « relation
    # guacamole_connection_group does not exist ».
    #
    # La source est NOMMEE (`local` = l'instance Guacamole locale, ou le nom
    # d'une base supplementaire), jamais choisie par position : plusieurs
    # instances peuvent coexister, et le premier de la liste n'est la definition
    # de personne. Le defaut vient de l'INVENTAIRE, pas d'une constante de code.
    source = (body.get('source') or GUACAMOLE_DEFAULT_SOURCE).strip()
    sources = {s['name']: s['db_info'] for s in get_all_db_sources()}
    if source not in sources:
        return jsonify({'error': 'source Guacamole inconnue : %s (connues : %s)'
                                 % (source, ', '.join(sorted(sources))),
                        'code': 'unknown_source'}), 400

    conn = cur = None
    try:
        conn = get_db_connection(sources[source])
        cur = conn.cursor()
        tpl_gid = _find_templates_group_id(cur)
        if tpl_gid is None:
            return jsonify({'error': 'Groupe TEMPLATES introuvable dans Guacamole',
                            'code': 'templates_missing'}), 503
        gid = ensure_subfolders(cur, tpl_gid, [BASE_MODELES_GROUP_NAME], request.username)

        cur.execute("""SELECT connection_id FROM guacamole_connection
                       WHERE connection_name = %s AND parent_id = %s""", (nom, gid))
        deja = cur.fetchone()
        if deja:
            conn.commit()
            return jsonify({'connection_id': deja['connection_id'], 'name': nom,
                            'protocol': protocole, 'created': False,
                            'parameters': len(params)}), 200

        cur.execute("""INSERT INTO guacamole_connection (connection_name, protocol, parent_id)
                       VALUES (%s, %s, %s) RETURNING connection_id""", (nom, protocole, gid))
        cid = cur.fetchone()['connection_id']
        for pn, pv in params.items():
            cur.execute("""INSERT INTO guacamole_connection_parameter
                               (connection_id, parameter_name, parameter_value)
                           VALUES (%s, %s, %s)""", (cid, pn, str(pv)))
        conn.commit()
        logger.info("Modele de base cree par %s : %s (%s, %d parametres)",
                    request.username, nom, protocole, len(params))
        return jsonify({'connection_id': cid, 'name': nom, 'protocol': protocole,
                        'created': True, 'parameters': len(params)}), 201
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error("Creation du modele de base impossible : %s", e, exc_info=True)
        return jsonify({'error': 'Creation impossible', 'code': 'db_error'}), 502
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@connections_bp.route('/api/applications/guacamole-web/connections/clone', methods=['POST'])
@connections_bp.route('/api/applications/guacamole-web/connections/<int:template_id>/clone', methods=['POST'])
@verify_user_header
def clone_template(template_id=None):
    """Clone une connexion-template pour l'utilisateur.
    template_id : en path (/api/connections/<id>/clone) OU dans le body.
    Body:
      - template_id: int (si absent du path)
      - source: string (optionnel)
      - name: string (optionnel) — nom du clone (defaut: "<user> - <template>")
      - hostname: string (optionnel) — override de l'hote cible. RESERVE ADMIN :
        un non-admin clone toujours vers l'hote cure du template (override ignore).
      - Soit : ad_login + password (explicites)
      - Soit : use_default_cred: true (reutilise le cred AD par defaut de l'user
        stocke dans user_connection_credentials, evite la double saisie)
    """
    data = request.get_json() or {}
    if template_id is None:
        if 'template_id' not in data:
            return jsonify({'error': 'template_id requis'}), 400
        template_id = int(data['template_id'])

    source = data.get('source', 'local')
    username = request.username
    is_admin = bool(ADMIN_GROUPS.intersection(request.groups))

    # ADMIN : copier le template POUR un autre utilisateur. Le clone atterrit dans
    # SON dossier, lui est accorde (READ) et lui appartient (ownership). L'admin
    # fournit le login+mdp cible (ad_login/password) ; use_default_cred/named_cred
    # (= creds de l'admin) ne s'appliquent pas a un clone vers autrui.
    target_user = (data.get('target_user') or '').strip()
    if target_user:
        if not is_admin:
            return jsonify({'error': 'target_user reserve aux admins'}), 403
        if not re.match(r'^[A-Za-z0-9._@-]{1,255}$', target_user):
            return jsonify({'error': 'target_user invalide'}), 400
    effective_user = target_user or username

    # name : nom custom du clone (sinon derive du template). Validation legere :
    # le nom finit dans guacamole_connection.connection_name + un client_id base64.
    custom_name = (data.get('name') or '').strip()
    if custom_name and (len(custom_name) > 255 or '\n' in custom_name or '\r' in custom_name):
        return jsonify({'error': 'Nom de connexion invalide'}), 400

    # hostname : override de l'hote cible. RESERVE ADMIN (anti-mouvement-lateral :
    # un non-admin ne retarget pas un template cure). Ignore (pas d'erreur) si
    # fourni par un non-admin -> le clone garde l'hote du template.
    override_hostname = (data.get('hostname') or '').strip()
    if override_hostname and not is_admin:
        logger.warning(f"clone: override hostname ignore (reserve admin) user={username}")
        override_hostname = ''
    if override_hostname and (len(override_hostname) > 255 or any(c in override_hostname for c in ' \t\n\r')):
        return jsonify({'error': 'Hostname invalide'}), 400
    use_default_cred = bool(data.get('use_default_cred', False))
    named_cred_id_raw = data.get('named_cred_id')

    # Protocole d'authentification choisi A LA COPIE. NTLM par defaut (marche pour
    # la quasi-totalite du parc ; seuls les rares comptes « Protected Users »
    # exigent Kerberos, choisi explicitement). Determine security + forme du login.
    auth_mode = (data.get('auth_mode') or 'ntlm').strip().lower()
    if auth_mode not in ('ntlm', 'kerberos'):
        return jsonify({'error': "auth_mode invalide (ntlm|kerberos)", 'code': 'bad_request'}), 400
    # preview=true : renvoie les parametres FINAUX sans rien creer, pour que
    # l'admin les valide avant la copie.
    preview = bool(data.get('preview'))

    ad_login = (data.get('ad_login') or '').strip()
    ad_password = (data.get('password') or '').strip()

    # named_cred_id est prioritaire sur use_default_cred (et reserve aux admins).
    # Ignores pour un clone vers autrui (creds = ceux de l'admin, pas de la cible).
    if not target_user and named_cred_id_raw is not None and named_cred_id_raw != '':
        if not ADMIN_GROUPS.intersection(request.groups):
            return jsonify({'error': 'Credentials nommes reserves aux admins'}), 403
        try:
            named_cred_id = int(named_cred_id_raw)
        except (TypeError, ValueError):
            return jsonify({'error': 'named_cred_id invalide'}), 400

        # Resoudre le cred nomme (compte v3) -> login + mdp clair
        try:
            n_login, n_password = store.get_named_decrypted(username, named_cred_id)
        except Exception:
            logger.exception("Erreur dechiffrement named credential pour clone")
            return jsonify({'error': 'Erreur interne (dechiffrement named credential)'}), 500
        if not n_login:
            return jsonify({'error': 'Credential nomme introuvable'}), 404
        ad_login, ad_password = n_login, n_password
        # Force l'enregistrement du binding post-clone comme pour use_default_cred
        use_default_cred = True

    # Si use_default_cred, recuperer login + mdp depuis le credential par defaut
    # stocke (table user_connection_credentials). Evite la double saisie lorsque
    # l'user a deja configure son cred AD par defaut.
    elif not target_user and use_default_cred:
        try:
            d_login, d_password = store.get_default_decrypted(username)
        except Exception:
            logger.exception("Erreur lecture/dechiffrement default credential pour clone")
            return jsonify({'error': 'Erreur lecture credential par defaut'}), 500

        if not d_login:
            return jsonify({
                'error': 'Aucun credential par defaut configure — veuillez en creer un depuis le portail'
            }), 400

        ad_login, ad_password = d_login, d_password

    # ad_login OPTIONNEL : on peut copier un template SANS credential. Le clone
    # garde alors le login du template (variable) et n'a pas de mot de passe ; la
    # connexion sera AJUSTEE par l'utilisateur (qui lie son propre credential, resolu
    # au lancement). Si fourni, le login/mdp sont injectes comme avant.

    # Trouver la base contenant le template
    try:
        db_info, src_name = find_db_for_connection(template_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400

    conn = None
    cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()

        # Anti-IDOR : n'autoriser le clonage QUE des connexions-templates, c.-a-d.
        # appartenant au SOUS-ARBRE du groupe "Templates" (le groupe lui-meme OU
        # tout sous-groupe, ex. TEMPLATES/RDWEB). Sans ce controle un user clonerait
        # une connexion arbitraire hors de son perimetre puis la lancerait avec ses
        # propres identifiants AD.
        if not _connection_is_in_templates_subtree(cur, template_id):
            logger.warning(f"Acces refuse clone: user={username} template_id={template_id} n'est pas une connexion-template")
            return jsonify({'error': 'Seules les connexions-templates peuvent etre clonees'}), 403

        # Belt-and-suspenders : aucun secret en dur ne doit subsister sur un template.
        _stripped = strip_template_secrets(cur)
        if _stripped:
            logger.info(f"clone: {_stripped} secret(s) en dur retire(s) des connexions-templates")

        # APERCU : renvoyer les parametres FINAUX (ceux que _perform_clone poserait)
        # sans rien creer. L'admin les valide, puis relance sans preview.
        if preview:
            resolved = _resolved_clone_params(
                cur, template_id, (ad_login or effective_user), auth_mode,
                override_hostname=(override_hostname or None))
            return jsonify({'preview': True, 'auth_mode': auth_mode, 'source': src_name,
                            'parameters': resolved})

        # Clone via l'implementation commune (idempotent par nom+dossier).
        # custom_name vide -> nom derive "<user> - <template>" (flux clone manuel).
        try:
            new_connection_id, clone_name, created, protocol = _perform_clone(
                cur, template_id, effective_user,
                custom_name=(custom_name or None),
                ad_login=(ad_login or None),
                override_hostname=(override_hostname or None),
                auth_mode=auth_mode,
            )
        except ValueError:
            return jsonify({'error': 'Template non trouve'}), 404
        # `created=False` : la copie existait deja, inchangee. Succes signale par
        # `existing`, sans 409.
        conn.commit()
        if not created:
            try:
                store.create_ownership(
                    source=src_name, connection_id=new_connection_id,
                    owner_username=effective_user, origin_source=src_name,
                    origin_template_id=template_id, created_by=username)
            except Exception:
                logger.exception("ownership copie existante")
            return jsonify({'success': True, 'connection_id': new_connection_id,
                            'connection_name': clone_name, 'protocol': protocol,
                            'source': src_name, 'existing': True})

        # 10. Modele v3 : enregistrer l'ownership (preuve de clone personnel
        # modifiable) + un binding credential si on a clone avec un cred connu,
        # pour que la connexion apparaisse "Pret" cote UI et que le launch
        # resolve le bon credential. Non bloquant (le clone est deja fait).
        try:
            store.create_ownership(
                source=src_name, connection_id=new_connection_id,
                owner_username=effective_user, origin_source=src_name,
                origin_template_id=template_id, created_by=username,
            )
        except Exception:
            logger.exception("Erreur enregistrement ownership post-clone")
        # Binding credential pour le DESTINATAIRE : si on a clone avec un cred connu
        # (use_default de l'user, ou login+mdp explicites fournis par l'admin pour
        # la cible) -> la connexion apparait "Pret" et le launch resout le bon cred.
        if (use_default_cred or target_user) and ad_login and ad_password:
            try:
                store.save_connection_credential(effective_user, src_name, new_connection_id, ad_login, ad_password)
            except Exception:
                logger.exception("Erreur enregistrement binding cred post-clone")

        logger.info(f"Clone cree: {clone_name} (id={new_connection_id}) pour {username} depuis template {template_id}")

        return jsonify({
            'success': True,
            'connection_id': new_connection_id,
            'connection_name': clone_name,
            'protocol': protocol,
            'source': src_name,
            'ad_login': ad_login
        }), 201

    except Exception:
        if conn:
            conn.rollback()
        logger.exception("Erreur clone_template")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@connections_bp.route('/api/applications/guacamole-web/connections/actions/bulk-clone', methods=['POST'])
@verify_user_header
def bulk_clone():
    """Copie EN MASSE des templates vers les dossiers dedies de plusieurs users
    (ADMIN). Matrice templates x users : chaque template est copie (idempotent)
    dans le dossier de chaque user. Les copies ne portent PAS de credential — au
    lancement, le launch resout le credential AD par defaut de chaque user (ou
    l'user lie son compte). Nom des copies = nom du template tel quel (converge
    avec la synchro RDWeb per-user : une seule copie canonique par template/user).

    Body:
      templates: [{source?, connection_id}] ou [connection_id]  (templates a copier)
      users:     [login, ...]                                    (destinataires)
    Reponse: {created, skipped, errors:[...], total}."""
    if not ADMIN_GROUPS.intersection(request.groups):
        return jsonify({'error': 'Acces reserve aux admins'}), 403

    body = request.get_json(silent=True) or {}
    raw_templates = body.get('templates')
    users = body.get('users')
    if not isinstance(raw_templates, list) or not raw_templates:
        return jsonify({'error': '"templates" (liste non vide) requis'}), 400
    if not isinstance(users, list) or not users:
        return jsonify({'error': '"users" (liste non vide) requis'}), 400

    # Normaliser templates -> [(source, connection_id)]
    tpls = []
    for t in raw_templates:
        if isinstance(t, dict):
            src, cid = (t.get('source') or 'local'), t.get('connection_id')
        else:
            src, cid = 'local', t
        try:
            cid = int(cid)
        except (TypeError, ValueError):
            return jsonify({'error': f'connection_id invalide: {t}'}), 400
        tpls.append((str(src), cid))

    # Valider les logins destinataires (meme regex que target_user du clone).
    clean_users = []
    for u in users:
        u = str(u).strip()
        if not re.match(r'^[A-Za-z0-9._@-]{1,255}$', u):
            return jsonify({'error': f'login invalide: {u}'}), 400
        clean_users.append(u)

    # UN LOT = UNE SOURCE. Deux bases Guacamole ne partagent aucune transaction :
    # composer a cheval sur deux sources exposerait un mode partiel (une source
    # commitee, l'autre non), que le contrat interdit.
    sources = {src for src, _cid in tpls}
    if len(sources) > 1:
        return jsonify({'error': "un lot ne peut porter que sur une seule source Guacamole",
                        'code': 'cross_source_batch_not_supported',
                        'sources': sorted(sources)}), 400
    src = sources.pop()
    cids = [cid for _s, cid in tpls]

    try:
        db_info, src_name = find_db_for_connection(cids[0], source_hint=src)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400

    created = skipped = 0
    ownerships = []  # (source, conn_id, owner, origin_template_id) — post-commit
    conn = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()
        for cid in cids:
            if not _connection_is_in_templates_subtree(cur, cid):
                raise _BatchAborted(f'{src_name}:{cid}', 'pas une connexion-template')
            for u in clean_users:
                try:
                    new_id, _name, was_created, _proto = _perform_clone(cur, cid, u, verbatim_name=True)
                except ValueError:
                    raise _BatchAborted(f'{src_name}:{cid}', 'template introuvable')
                if was_created:
                    created += 1
                    ownerships.append((src_name, new_id, u, cid))
                else:
                    skipped += 1
        conn.commit()
    except _BatchAborted as e:
        if conn:
            conn.rollback()
        logger.warning("bulk_clone annule (%s) : %s", e.item, e.reason)
        return jsonify({'error': f'lot annule : {e.item} — {e.reason}',
                        'code': 'batch_rolled_back', 'item': e.item, 'reason': e.reason,
                        'created': 0, 'skipped': 0,
                        'total': len(tpls) * len(clean_users)}), 409
    except Exception as e:
        if conn:
            conn.rollback()
        logger.exception("bulk_clone: erreur source %s", src_name)
        return jsonify({'error': f'lot annule : {e}', 'code': 'batch_rolled_back',
                        'created': 0, 'skipped': 0,
                        'total': len(tpls) * len(clean_users)}), 409
    finally:
        if conn:
            conn.close()

    # Ownership v3 post-commit (base credentials, idempotent). Elle vit dans une
    # AUTRE base : aucune transaction ne couvre les deux. Une provenance manquante
    # est rattrapee au passage suivant de la reconciliation, jamais silencieusement
    # comblee ici.
    for src_name, new_id, owner, origin_tid in ownerships:
        try:
            store.create_ownership(source=src_name, connection_id=new_id,
                                   owner_username=owner, origin_source=src_name,
                                   origin_template_id=origin_tid, created_by=request.username)
        except Exception:
            logger.exception("bulk_clone: ownership post-clone")

    logger.info(f"bulk_clone par {request.username}: {created} cree(s), {skipped} existant(s)")
    return jsonify({'created': created, 'skipped': skipped, 'errors': [],
                    'total': len(tpls) * len(clean_users)})


def _connection_under_user_folder(cur, connection_id, username):
    """True si la connexion est dans le dossier de l'utilisateur — RACINE ou
    n'importe quel SOUS-DOSSIER. Remplace le check « parent direct == login » qui
    cassait depuis #17 (les copies vivent dans jdupont/RDWEB/…). Anti-IDOR :
    un utilisateur ne gère que le sous-arbre de son propre dossier."""
    cur.execute("SELECT parent_id FROM guacamole_connection WHERE connection_id = %s", (connection_id,))
    r = cur.fetchone()
    gid = r['parent_id'] if r else None
    uname = (username or '').lower()
    guard = 0
    while gid is not None and guard < 32:
        cur.execute("SELECT connection_group_name, parent_id FROM guacamole_connection_group WHERE connection_group_id = %s", (gid,))
        g = cur.fetchone()
        if not g:
            break
        if (g['connection_group_name'] or '').lower() == uname:
            return True
        gid = g['parent_id']
        guard += 1
    return False


@connections_bp.route('/api/applications/guacamole-web/connections/<int:connection_id>', methods=['DELETE'])
@verify_user_header
def delete_connection(connection_id):
    """Supprime une connexion Guacamole.
    Regles :
      - Admin (example-admin-guacamole | example-admin-portail) : autorise sur toute connexion
      - Utilisateur : autorise uniquement si la connexion est dans son dossier perso
    """
    username = request.username
    is_admin = bool(ADMIN_GROUPS.intersection(request.groups))
    source = request.args.get('source', 'local')

    # Trouver la base contenant cette connexion
    try:
        db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400

    conn = None
    cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()

        # Verifier que la connexion est dans le dossier de l'utilisateur.
        # LEFT JOIN : une connexion SANS groupe parent (parent_id NULL, "sans
        # dossier") doit rester trouvable -> supprimable par un admin (sinon
        # 404 fantome). connection_group_name = NULL dans ce cas.
        cur.execute("""
            SELECT gc.connection_id, gc.connection_name, gc.parent_id,
                   gcg.connection_group_name
            FROM guacamole_connection gc
            LEFT JOIN guacamole_connection_group gcg ON gc.parent_id = gcg.connection_group_id
            WHERE gc.connection_id = %s
        """, (connection_id,))
        row = cur.fetchone()

        if not row:
            return jsonify({'error': 'Connexion non trouvee'}), 404

        # Un admin peut supprimer n'importe quelle connexion ; un user ordinaire
        # uniquement les siennes (dossier = son login).
        if not is_admin and not _connection_under_user_folder(cur, connection_id, username):
            return jsonify({'error': 'Cette connexion ne vous appartient pas'}), 403

        connection_name = row['connection_name']

        # Supprimer les permissions
        cur.execute("""
            DELETE FROM guacamole_connection_permission
            WHERE connection_id = %s
        """, (connection_id,))

        # Supprimer les parametres
        cur.execute("""
            DELETE FROM guacamole_connection_parameter
            WHERE connection_id = %s
        """, (connection_id,))

        # Supprimer la connexion
        cur.execute("""
            DELETE FROM guacamole_connection
            WHERE connection_id = %s
        """, (connection_id,))

        conn.commit()

        # Modele v3 : purger bindings + ownership lies a cette connexion.
        try:
            store.purge_connection(src_name, connection_id)
        except Exception:
            logger.exception("Erreur purge bindings/ownership post-delete")

        logger.info(f"Connexion supprimee: {connection_name} (id={connection_id}) par {username}")

        return jsonify({
            'success': True,
            'message': f'Connexion {connection_name} supprimee',
            'source': src_name
        })

    except Exception:
        if conn:
            conn.rollback()
        logger.exception("Erreur delete_connection")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@connections_bp.route('/api/applications/guacamole-web/connections/<int:connection_id>/static-password', methods=['DELETE'])
@verify_user_header
def delete_static_password(connection_id):
    """Supprime le parametre password 'en dur' d'une connexion Guacamole.
    Regles :
      - Admin (example-admin-guacamole | example-admin-portail) : autorise sur toute connexion
      - Utilisateur : autorise uniquement si la connexion est dans son dossier perso
        (connection_group_name == username)
    Apres suppression, Guacamole demandera le mdp au lancement (ou l'UCC perso le fournit).
    """
    username = request.username
    is_admin = bool(ADMIN_GROUPS.intersection(request.groups))
    source = request.args.get('source', 'local')

    try:
        db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400

    conn = None
    cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()

        # Verifier l'existence + recuperer le dossier parent
        cur.execute("""
            SELECT gc.connection_name, gcg.connection_group_name AS folder_name
            FROM guacamole_connection gc
            LEFT JOIN guacamole_connection_group gcg ON gc.parent_id = gcg.connection_group_id
            WHERE gc.connection_id = %s
        """, (connection_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({'error': 'Connexion non trouvee'}), 404

        folder_name = row['folder_name'] or ''
        is_in_user_folder = folder_name.lower() == (username or '').lower()

        if not is_admin and not is_in_user_folder:
            return jsonify({
                'error': 'Suppression autorisee uniquement sur vos connexions personnelles'
            }), 403

        # Secrets en dur a nettoyer : 'password' ET 'gateway-password' (RD Gateway).
        # On ne touche pas aux variables ${GUAC_*} ni aux valeurs vides.
        cur.execute("""
            SELECT parameter_name, parameter_value FROM guacamole_connection_parameter
            WHERE connection_id = %s AND parameter_name IN ('password', 'gateway-password')
        """, (connection_id,))

        def _is_hardcoded(v):
            v = v or ''
            return bool(v) and not (v.startswith('${GUAC_') and v.endswith('}'))

        to_clear = [r['parameter_name'] for r in cur.fetchall() if _is_hardcoded(r['parameter_value'])]
        if not to_clear:
            return jsonify({'message': 'Aucun mot de passe en dur, rien a supprimer'}), 200

        cur.execute("""
            DELETE FROM guacamole_connection_parameter
            WHERE connection_id = %s AND parameter_name = ANY(%s)
        """, (connection_id, to_clear))
        conn.commit()

        logger.info(
            f"Mdp en dur supprime ({','.join(to_clear)}): connection_id={connection_id} "
            f"name='{row['connection_name']}' folder='{folder_name}' by {username} (admin={is_admin})"
        )

        return jsonify({
            'success': True,
            'message': f"Mot de passe en dur supprime de '{row['connection_name']}' ({', '.join(to_clear)})",
            'source': src_name,
        })

    except Exception:
        if conn:
            conn.rollback()
        logger.exception("Erreur delete_static_password")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


# ===========================================================================
# CRUD connexions (cat A) — détail / création / mise à jour
# ===========================================================================
# Modèle de sécurité (extension de « hostname override = admin only ») :
#   GET  : détail, gated READ (anti-IDOR) ou admin, SECRETS MASQUÉS.
#   POST : création ex-nihilo = ciblage d'hôte arbitraire -> ADMIN ONLY ; crée un
#          template (groupe Templates) ; jamais de secret en dur.
#   PUT  : params cosmétiques/session éditables par le PROPRIÉTAIRE ; le ciblage
#          réseau (hostname, port, gateway, security, domain…) et tout le reste =
#          ADMIN ONLY ; secrets (password) interdits ici (flux credential dédié).

_VALID_PROTOCOLS = ('rdp', 'ssh', 'vnc', 'telnet', 'kubernetes')

# Params qu'un propriétaire non-admin peut modifier sur SA connexion (cosmétique/
# session). Tout ce qui touche au CIBLAGE réseau reste réservé aux admins.
_OWNER_EDITABLE_PARAMS = frozenset({
    'width', 'height', 'dpi', 'color-depth', 'resolution', 'read-only',
    'enable-drive', 'drive-name', 'create-drive-path',
    'disable-download', 'disable-upload',
    'enable-wallpaper', 'enable-theming', 'enable-font-smoothing',
    'enable-full-window-drag', 'enable-desktop-composition',
    'enable-menu-animations', 'disable-bitmap-caching',
})
# Tout ce qu'un non-admin peut changer : session/affichage + son login.
_NON_ADMIN_EDITABLE_PARAMS = _OWNER_EDITABLE_PARAMS | {'username', 'gateway-username'}


def _resolve_db_for_source(source):
    """db_info de la source nommée, ou None si inconnue."""
    for s in get_all_db_sources():
        if s['name'] == source:
            return s['db_info']
    return None


def _validate_param_values(params):
    """Valide un dict de params. Retourne un message d'erreur (str) ou None."""
    for k, v in params.items():
        if not isinstance(k, str) or not k or len(k) > 128:
            return f'Nom de parametre invalide: {k}'
        if not isinstance(v, (str, int, bool)):
            return f'Valeur invalide pour {k}'
        sv = str(v)
        if len(sv) > 4096 or '\n' in sv or '\r' in sv:
            return f'Valeur invalide pour {k}'
    return None


@connections_bp.route('/api/applications/guacamole-web/connections/<int:connection_id>', methods=['GET'])
@verify_user_header
def get_connection(connection_id):
    """Détail d'une connexion. Anti-IDOR : READ requis (ou admin). Secrets masqués."""
    source = request.args.get('source', 'local')
    username = request.username
    is_admin = bool(ADMIN_GROUPS.intersection(request.groups))
    try:
        db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400
    conn = cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()
        if not is_admin and not user_can_read_connection(cur, username, connection_id):
            return jsonify({'error': 'Acces refuse a cette connexion'}), 403
        cur.execute("""
            SELECT connection_name, protocol, parent_id
            FROM guacamole_connection WHERE connection_id = %s
        """, (connection_id,))
        c = cur.fetchone()
        if not c:
            return jsonify({'error': 'Connexion introuvable'}), 404
        cur.execute("""
            SELECT parameter_name, parameter_value
            FROM guacamole_connection_parameter WHERE connection_id = %s
        """, (connection_id,))
        params = {}
        for row in cur.fetchall():
            n = row['parameter_name']
            # NE JAMAIS exposer un secret stocke -> masque.
            params[n] = '********' if n in TEMPLATE_SECRET_PARAMS else row['parameter_value']
        tpl_gid = _find_templates_group_id(cur)
        return jsonify({
            'connection_id': connection_id,
            'name': c['connection_name'],
            'protocol': c['protocol'],
            'source': src_name,
            'is_template': c['parent_id'] in _templates_subtree_gids(cur, tpl_gid),
            'parameters': params,
            # Ce que l'appelant peut modifier, pour que l'ecran n'offre pas plus
            # que ce que update_connection accepte. 'all' : tout sauf secrets.
            'edit_scope': 'all' if is_admin else 'session',
            'editable_params': [] if is_admin else sorted(_NON_ADMIN_EDITABLE_PARAMS),
        })
    except Exception:
        logger.exception("Erreur get_connection")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@connections_bp.route('/api/applications/guacamole-web/connections', methods=['POST'])
@verify_user_header
def create_connection():
    """Crée une connexion ex-nihilo. ADMIN ONLY (ciblage d'hôte arbitraire) ;
    crée un template (groupe Templates) ; jamais de mot de passe en dur."""
    if not ADMIN_GROUPS.intersection(request.groups):
        return jsonify({'error': 'Creation de connexion reservee aux admins'}), 403
    data = request.get_json() or {}
    name = (data.get('name') or '').strip()
    protocol = (data.get('protocol') or '').strip().lower()
    source = data.get('source', 'local')
    params = data.get('parameters') or {}
    username = request.username

    if not name or len(name) > 255 or '\n' in name or '\r' in name:
        return jsonify({'error': 'Nom de connexion invalide'}), 400
    if protocol not in _VALID_PROTOCOLS:
        return jsonify({'error': 'Protocole invalide (attendu: ' + ', '.join(_VALID_PROTOCOLS) + ')'}), 400
    if not isinstance(params, dict):
        return jsonify({'error': 'parameters doit etre un objet'}), 400
    # Jamais de secret en dur sur une connexion creee (principe templates).
    for k in TEMPLATE_SECRET_PARAMS:
        params.pop(k, None)
    # RDP : cert-tofu=true par defaut (trust-on-first-use). Le CA store guacd est
    # vide -> sans ce param, guacd valide strictement et rejette le cert self-signed
    # de la RDS (ERRCONNECT_TLS_CONNECT_FAILED). Posable explicitement pour le forcer.
    if protocol == 'rdp':
        params.setdefault('cert-tofu', 'true')
    err = _validate_param_values(params)
    if err:
        return jsonify({'error': err}), 400

    db_info = _resolve_db_for_source(source)
    if db_info is None:
        return jsonify({'error': 'Source inconnue: ' + str(source)}), 400
    conn = cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()
        parent = _find_templates_group_id(cur)  # admin -> nouveau template
        cur.execute("""
            INSERT INTO guacamole_connection (connection_name, protocol, parent_id)
            VALUES (%s, %s, %s) RETURNING connection_id
        """, (name, protocol, parent))
        new_id = cur.fetchone()['connection_id']
        if params:
            set_connection_params(cur, new_id, {k: str(v) for k, v in params.items()})
        conn.commit()
        logger.info(f"create_connection: id={new_id} name='{name}' proto={protocol} by {username} (template)")
        return jsonify({
            'success': True, 'connection_id': new_id, 'name': name,
            'protocol': protocol, 'source': source, 'is_template': parent is not None,
        }), 201
    except Exception:
        if conn:
            conn.rollback()
        logger.exception("Erreur create_connection")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@connections_bp.route('/api/applications/guacamole-web/connections/<int:connection_id>', methods=['PUT'])
@verify_user_header
def update_connection(connection_id):
    """Met à jour les paramètres d'une connexion.
    admin : tout sauf secrets. propriétaire : params cosmétiques/session seulement.
    Les secrets (password/gateway-password) ne se modifient JAMAIS ici."""
    data = request.get_json() or {}
    source = data.get('source') or request.args.get('source', 'local')
    username = request.username
    is_admin = bool(ADMIN_GROUPS.intersection(request.groups))
    params = data.get('parameters')
    new_name = data.get('name')
    new_name = str(new_name).strip() if new_name is not None else None
    has_params = isinstance(params, dict) and bool(params)
    has_rename = bool(new_name)
    if not has_params and not has_rename:
        return jsonify({'error': 'parameters ou name requis'}), 400
    if has_rename and (len(new_name) > 128 or any(c in new_name for c in '\r\n/')):
        return jsonify({'error': 'Nom invalide (max 128, sans / ni saut de ligne)'}), 400
    params = params if has_params else {}

    # Secrets jamais via cet endpoint (flux credential dedie).
    if any(k in params for k in TEMPLATE_SECRET_PARAMS):
        return jsonify({'error': 'Les mots de passe ne se modifient pas ici (flux credential)'}), 400

    if has_params:
        err = _validate_param_values(params)
        if err:
            return jsonify({'error': err}), 400

    try:
        db_info, src_name = find_db_for_connection(connection_id, source_hint=source)
    except ValueError as e:
        return jsonify({'error': str(e), 'code': getattr(e, 'code', 'source_error')}), 400
    conn = cur = None
    try:
        conn = get_db_connection(db_info)
        cur = conn.cursor()
        if not is_admin and not user_can_read_connection(cur, username, connection_id):
            return jsonify({'error': 'Acces refuse a cette connexion'}), 403
        if not is_admin:
            # Gating = APPARTENANCE AU GROUPE de connexion (permission READ, ci-dessus).
            # On borne les CHAMPS : cosmetiques/session + le login (username /
            # gateway-username), valide plus bas contre ses comptes enregistres.
            # L'ecran d'edition renvoie TOUS les champs, ceux reserves aux admins
            # compris (hostname, port...) : une valeur INCHANGEE n'est pas une
            # modification, on l'ignore au lieu de refuser toute la demande.
            reserves = [k for k in params if k not in _NON_ADMIN_EDITABLE_PARAMS]
            if reserves:
                cur.execute("""SELECT parameter_name, parameter_value
                               FROM guacamole_connection_parameter
                               WHERE connection_id = %s AND parameter_name = ANY(%s)""",
                            (connection_id, reserves))
                stockes = {r['parameter_name']: (r['parameter_value'] or '') for r in cur.fetchall()}
                forbidden = [k for k in reserves if str(params[k]) != stockes.get(k, '')]
                if forbidden:
                    return jsonify({'error': 'Parametres reserves aux admins (ciblage reseau): '
                                    + ', '.join(forbidden)}), 403
                params = {k: v for k, v in params.items() if k not in reserves}
                if not params and not has_rename:
                    return jsonify({'success': True, 'connection_id': connection_id,
                                    'source': src_name, 'updated': [],
                                    'renamed': False, 'name': None})
        # Login (username / gateway-username) : un user NON-ADMIN ne peut le
        # pointer que vers UN DE SES comptes enregistres. La valeur INCHANGEE
        # (== celle deja stockee, eventuellement posee par un admin) reste
        # acceptee : on ne bloque que les CHANGEMENTS vers un login hors coffre.
        # Un admin peut poser n'importe quel username (ciblage pour un AUTRE
        # user, cf. clone/target_user) -- aucune restriction ici pour lui.
        login_params = {k: str(params[k]) for k in ('username', 'gateway-username') if k in params}
        current = {}
        if login_params:
            cur.execute("""SELECT parameter_name, parameter_value
                           FROM guacamole_connection_parameter
                           WHERE connection_id = %s AND parameter_name IN ('username', 'gateway-username')""",
                        (connection_id,))
            current = {r['parameter_name']: (r['parameter_value'] or '') for r in cur.fetchall()}
            accounts_by_login = {}
            for a in store.list_accounts(username):
                if a.get('login'):
                    accounts_by_login.setdefault(a['login'], []).append(a)
            if not is_admin:
                owned_logins = set(accounts_by_login)
                bad = [f'{k}={v}' for k, v in login_params.items()
                       if v != current.get(k, '') and v not in owned_logins]
                if bad:
                    return jsonify({'error': 'Login non enregistre au coffre (choisir un compte existant): '
                                    + ', '.join(bad)}), 403
            # Un login qui correspond a un compte du CALLEUR (admin ou pas --
            # pour un admin ce n'est jamais VALIDE contre le coffre plus haut,
            # mais ca reste vrai qu'un match existe) doit etre UTILISABLE tel
            # quel au lancement -- sinon la connexion affiche un username
            # coherent mais reste attachee au mot de passe du compte PAR
            # DEFAUT (constate : connexion 579, jdupont admin, mauvais mot de
            # passe injecte le 22/09/2026 -- le premier correctif ne visait
            # QUE le chemin non-admin, jamais execute ici). On lie donc
            # explicitement le compte au changement de 'username', qu'il
            # vienne d'un admin ou non, TOUJOURS dans le coffre du CALLEUR
            # (jamais celui d'un autre user) -- et UNIQUEMENT si ce login
            # designe un compte SANS AMBIGUITE (un seul compte du calleur
            # possede ce login) : plusieurs comptes partageant un login, on ne
            # devine pas lequel et on laisse l'etat (valide/pose sans binding)
            # inchange plutot que de choisir au hasard.
            new_username = login_params.get('username')
            if new_username and new_username != current.get('username', ''):
                matches = accounts_by_login.get(new_username) or []
                if len(matches) == 1:
                    store.set_binding(username, src_name, connection_id, matches[0]['id'])
        if params:
            # Valeur vide = parametre retire (comme dans l'ecran Guacamole) :
            # c'est ainsi qu'on vide un domaine herite d'un modele.
            vides = [k for k, v in params.items() if str(v) == '']
            delete_connection_params(cur, connection_id, vides)
            set_connection_params(cur, connection_id,
                                  {k: str(v) for k, v in params.items() if str(v) != ''})
        renamed = False
        if has_rename:
            # Renomme une CONNEXION (guacamole_connection). JAMAIS un groupe/dossier
            # (guacamole_connection_group : PACKS, RDWEB, UTILISATEURS, PACK-*...),
            # qui sont structurels. Admin : toute connexion. User : SES copies (is_owner).
            if not is_admin and not store.is_owner(username, src_name, connection_id):
                return jsonify({'error': 'Renommage reserve au proprietaire de la copie'}), 403
            cur.execute("UPDATE guacamole_connection SET connection_name = %s WHERE connection_id = %s",
                        (new_name, connection_id))
            renamed = True
        conn.commit()
        logger.info(f"update_connection: id={connection_id} params={list(params.keys())} rename={renamed} by {username} (admin={is_admin})")
        return jsonify({
            'success': True, 'connection_id': connection_id,
            'source': src_name, 'updated': list(params.keys()),
            'renamed': renamed, 'name': new_name if renamed else None,
        })
    except Exception:
        if conn:
            conn.rollback()
        logger.exception("Erreur update_connection")
        return jsonify({'error': 'Erreur interne du serveur'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
