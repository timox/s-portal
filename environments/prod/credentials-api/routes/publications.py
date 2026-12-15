#!/usr/bin/env python3
"""Publication d'une connexion Guacamole comme application (tuile de l'accueil).

Reservee aux ADMINS : ils creent et gerent les publications depuis la
Configuration, onglet « Liens ». Les utilisateurs et les correspondants lancent
les applications publiees, ils ne les publient pas (decision du 10/11/2026).

Toute publication est TRACEE (categorie de log dediee) : qui a publie quoi, aupres
de quel groupe, quand. Le retrait l'est autant que l'ajout.

Routes :
  GET    /api/links/connections                              -> publications (liste)
  GET    /api/connections/<source>/<id>/application          -> identite d'application
  PUT    /api/connections/<source>/<id>/application          -> publier / modifier
  DELETE /api/connections/<source>/<id>/application          -> retirer
"""
import json
import logging
import re

from flask import Blueprint, request, jsonify

import db
import roles
import session_trace
from auth import verify_user_header
from guacamole import clear_single_connection

logger = logging.getLogger(__name__)

publications_bp = Blueprint('publications', __name__)


def _refus_admin():
    """403 si l'appelant n'est pas admin, sinon None."""
    if roles.is_admin():
        return None
    return jsonify({'error': 'Reserve aux administrateurs', 'code': 'admin_required'}), 403


# Attributs portant l'identite d'application d'une connexion. Ranges dans
# guacamole_connection_attribute : l'information voyage avec la connexion, et on ne
# cree pas un catalogue concurrent de l'inventaire. Une connexion est PUBLIEE si et
# seulement si elle porte des groupes cibles (ATTR_GROUPS, liste JSON non vide).
ATTR_LABEL = db.PUBLICATION_LABEL_ATTR
ATTR_ICON = db.PUBLICATION_ICON_ATTR
ATTR_CATEGORY = db.PUBLICATION_CATEGORY_ATTR
ATTR_GROUPS = db.PUBLICATION_GROUPS_ATTR
_ATTRS = (ATTR_LABEL, ATTR_ICON, ATTR_CATEGORY, ATTR_GROUPS)

# Nom de groupe accepte comme cible (AD/Keycloak : lettres, chiffres, - _ . / @).
_GROUPE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/@ -]{0,120}$')

# Categorie de log des publications (api-v2 : LOG_CATEGORY_PROGRAM['affectation']).
TRACE_APP = 'affectation-trace'


def parse_groups(raw):
    """Groupes cibles stockes (liste JSON). Valeur illisible = aucun groupe :
    la connexion n'est alors servie a personne (fermer en cas de doute)."""
    try:
        val = json.loads(raw or '[]')
    except (TypeError, ValueError):
        return []
    return [g for g in val if isinstance(g, str) and g] if isinstance(val, list) else []


def _ouvrir(source):
    """Ouvre la base Guacamole de `source`.

    Retourne (conn, None), ou (None, reponse_d_erreur). Deux echecs DISTINCTS,
    jamais confondus : une source inconnue est une erreur d'appel (404), une base
    injoignable est une panne de dependance (502). Aucun repli : on ne fabrique pas
    une reponse vide qui ferait croire que la connexion n'est publiee nulle part."""
    try:
        return db.get_guacamole_connection(source), None
    except ValueError:
        return None, (jsonify({'error': 'Source Guacamole inconnue',
                               'code': 'not_found'}), 404)
    except Exception:
        logger.exception("Base Guacamole injoignable (source=%s)", source)
        return None, (jsonify({'error': 'Base Guacamole injoignable',
                               'code': 'guacamole_db_unreachable'}), 502)


def _nom_connexion(cur, connection_id):
    cur.execute("SELECT connection_name FROM guacamole_connection WHERE connection_id = %s",
                (connection_id,))
    row = cur.fetchone()
    return row['connection_name'] if row else None


def _attributs(cur, connection_id):
    cur.execute("""
        SELECT attribute_name, attribute_value
        FROM guacamole_connection_attribute
        WHERE connection_id = %s AND attribute_name IN (%s, %s, %s, %s)
    """, (connection_id,) + _ATTRS)
    return {r['attribute_name']: r['attribute_value'] for r in cur.fetchall()}


def _erreur_base(source):
    logger.exception("Base Guacamole en erreur (source=%s)", source)
    return jsonify({'error': 'Base Guacamole en erreur',
                    'code': 'guacamole_db_unreachable'}), 502


@publications_bp.route('/api/connections/<source>/<int:connection_id>/application',
                         methods=['GET'])
@verify_user_header
def get_application(source, connection_id):
    """Identite d'application d'une connexion : libelle, icone, categorie, groupes
    cibles (vides si jamais publiee)."""
    refus = _refus_admin()
    if refus:
        return refus
    conn, erreur = _ouvrir(source)
    if erreur:
        return erreur
    cur = None
    try:
        cur = conn.cursor()
        if _nom_connexion(cur, connection_id) is None:
            return jsonify({'error': 'Connexion inconnue', 'code': 'not_found'}), 404
        attrs = _attributs(cur, connection_id)
        groupes = parse_groups(attrs.get(ATTR_GROUPS))
        return jsonify({'label': attrs.get(ATTR_LABEL, ''),
                        'icon': attrs.get(ATTR_ICON, ''),
                        'category': attrs.get(ATTR_CATEGORY, ''),
                        'groups': groupes})
    except Exception:
        return _erreur_base(source)
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@publications_bp.route('/api/connections/<source>/<int:connection_id>/application',
                         methods=['PUT'])
@verify_user_header
def set_application(source, connection_id):
    """Publie une connexion comme application aupres de groupes cibles.

    `groups` est OBLIGATOIRE et non vide, admin compris : aucune visibilite « pour
    tous » n'est deduite. Chaque groupe doit exister dans Keycloak. Rien n'est
    ecrit en cas de refus.

    Libelle, icone, categorie : champ vide = retour au defaut (nom de la connexion,
    icone du protocole) : on RETIRE l'attribut au lieu d'en stocker un vide."""
    refus = _refus_admin()
    if refus:
        return refus
    body = request.get_json(silent=True) or {}
    groupes = body.get('groups')
    if not groupes:
        return jsonify({'error': 'Groupes cibles requis', 'code': 'groups_required'}), 400
    if (not isinstance(groupes, list)
            or not all(isinstance(g, str) and _GROUPE_RE.match(g.strip()) for g in groupes)):
        return jsonify({'error': '"groups" doit etre une liste de noms de groupes',
                        'code': 'bad_request'}), 400
    groupes = sorted({g.strip() for g in groupes})
    voulu = {
        ATTR_LABEL: (body.get('label') or '').strip(),
        ATTR_ICON: (body.get('icon') or '').strip(),
        ATTR_CATEGORY: (body.get('category') or '').strip(),
        ATTR_GROUPS: json.dumps(groupes),
    }

    conn, erreur = _ouvrir(source)
    if erreur:
        return erreur
    cur = None
    try:
        cur = conn.cursor()
        nom = _nom_connexion(cur, connection_id)
        if nom is None:
            return jsonify({'error': 'Connexion inconnue', 'code': 'not_found'}), 404
        anciens = parse_groups(_attributs(cur, connection_id).get(ATTR_GROUPS))
        try:
            absent = next((g for g in groupes if not roles.group_exists(g)), None)
        except roles.KeycloakUnavailable:
            return roles.kc_unavailable()
        if absent:
            return jsonify({'error': 'Groupe cible inexistant : %s' % absent,
                            'code': 'target_not_found'}), 404
        for attribut, valeur in voulu.items():
            if valeur:
                cur.execute("""
                    INSERT INTO guacamole_connection_attribute
                        (connection_id, attribute_name, attribute_value)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (connection_id, attribute_name)
                    DO UPDATE SET attribute_value = EXCLUDED.attribute_value
                """, (connection_id, attribut, valeur))
            else:
                cur.execute("""
                    DELETE FROM guacamole_connection_attribute
                    WHERE connection_id = %s AND attribute_name = %s
                """, (connection_id, attribut))
        # Publier = donner le droit de lancement aux groupes cibles, et le leur
        # seul : un groupe retire de la publication perd ce droit.
        db.revoke_publication_read(cur, connection_id, sorted(set(anciens) - set(groupes)))
        db.grant_publication_read(cur, connection_id, groupes)
        # Une application n'embarque aucune identite : login et mot de passe
        # stockes sont retires, chaque lanceur se connecte avec son propre compte.
        clear_single_connection(cur, connection_id)
        conn.commit()

        session_trace.record('publication_application', username=request.username,
                             client='portail',
                             detail={'connexion': nom, 'connexionId': connection_id,
                                     'source': source,
                                     'libelle': voulu[ATTR_LABEL],
                                     'icone': voulu[ATTR_ICON],
                                     'categorie': voulu[ATTR_CATEGORY],
                                     'groupes': groupes},
                             app_name=TRACE_APP)
        return jsonify({'label': voulu[ATTR_LABEL], 'icon': voulu[ATTR_ICON],
                        'category': voulu[ATTR_CATEGORY], 'groups': groupes})
    except Exception:
        return _erreur_base(source)
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@publications_bp.route('/api/connections/<source>/<int:connection_id>/application',
                         methods=['DELETE'])
@verify_user_header
def unpublish_application(source, connection_id):
    """Retire la publication : libelle, icone, categorie et groupes cibles
    effaces, droit de lancement retire aux groupes cibles. Idempotent."""
    refus = _refus_admin()
    if refus:
        return refus
    conn, erreur = _ouvrir(source)
    if erreur:
        return erreur
    cur = None
    try:
        cur = conn.cursor()
        nom = _nom_connexion(cur, connection_id)
        if nom is None:
            return jsonify({'error': 'Connexion inconnue', 'code': 'not_found'}), 404
        attrs = _attributs(cur, connection_id)
        groupes = parse_groups(attrs.get(ATTR_GROUPS))
        if not attrs:
            return jsonify({'unpublished': False})
        cur.execute("""
            DELETE FROM guacamole_connection_attribute
            WHERE connection_id = %s AND attribute_name IN (%s, %s, %s, %s)
        """, (connection_id,) + _ATTRS)
        db.revoke_publication_read(cur, connection_id, groupes)
        conn.commit()
        session_trace.record('retrait_publication_application', username=request.username,
                             client='portail',
                             detail={'connexion': nom, 'connexionId': connection_id,
                                     'source': source, 'groupes': groupes},
                             app_name=TRACE_APP)
        return jsonify({'unpublished': True})
    except Exception:
        return _erreur_base(source)
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


@publications_bp.route('/api/links/connections', methods=['GET'])
@verify_user_header
def list_publications():
    """Connexions publiees comme applications (source locale), pour la gestion
    dans la Configuration, onglet « Liens ». Base injoignable : 502, jamais une
    liste vide qui ferait croire qu'aucune connexion n'est publiee."""
    refus = _refus_admin()
    if refus:
        return refus
    source = 'local'
    conn, erreur = _ouvrir(source)
    if erreur:
        return erreur
    cur = None
    try:
        cur = conn.cursor()
        out = []
        for r in db.published_connections(cur):
            out.append({'source': source,
                        'connection_id': r['connection_id'],
                        'connection_name': r['connection_name'],
                        'label': r['label'] or '',
                        'icon': r['icon'] or '',
                        'category': r['category'] or '',
                        'groups': parse_groups(r['groups'])})
        out.sort(key=lambda x: (x['label'] or x['connection_name'] or '').lower())
        return jsonify({'connections': out})
    except Exception:
        return _erreur_base(source)
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
