#!/usr/bin/env python3
"""`Catalogue` — projection en LECTURE SEULE des `Application`.

Le modèle d'objets (`docs/03-architecture/MODELE-OBJETS.md`) range `Catalogue`
parmi les objets DÉRIVÉS : une projection qui lit les propriétés d'affichage des
`Application` (`name`, `icon`, `url`, `groups`). Une projection ne possède pas
d'état propre — elle ne persiste rien, elle n'écrit rien, elle n'a pas de table.

Les `Application` sont déclarées par l'INVENTAIRE (`sportal_portal_apps` +
`sportal_access_matrix`) et rendues au déploiement dans le policy-manifest.
Ce qui est au manifeste est publié : l'API ne refiltre pas. Un lien qui ne
fonctionne pas se corrige dans l'inventaire — le masquer à la lecture ferait
disparaître le défaut au lieu de le montrer.

Ce que cette route NE fait pas, et pourquoi :

  - aucune écriture (ni publication, ni renommage, ni ordre, ni masquage). Ce
    serait un second état, concurrent de l'inventaire, n'appartenant à aucun
    objet du modèle. Et le portail ne modifie pas les `Application` : il les lit.
  - aucune mise en page. L'UI est portée par une `Application` à part entière,
    `portal` : ce qu'elle montre, dans quel ordre et replié ou non, relève de
    SES propriétés (cf. `/api/applications/portail/...`), pas du catalogue.

Le seul traitement fait ici est le filtrage par groupes, et ce n'est pas de
l'affichage : il est fait CÔTÉ SERVEUR sur `X-Forwarded-Groups` (posés par
oauth2-proxy, non usurpables) pour qu'un utilisateur ne reçoive jamais une ligne
qui ne le concerne pas.

Le catalogue fusionne TROIS sources en lecture :
  1. les `Application` de l'inventaire (authoritative, rendues au manifeste) ;
  2. les `LienLibre` possédés par le portail (`routes/links.py`) — inventaire
     prioritaire sur collision d'`id` ;
  3. les connexions Guacamole PUBLIÉES comme applications (attribut
     `portail-groups`, posé par PUT .../application) — RemoteApp présentées en
     raccourci aux membres de leurs groupes cibles, tuiles `type: guacamole`
     lançables via /api/sessions.
Cette route reste sans état propre : les écritures (liens libres, publication
d'une connexion) vivent dans leurs objets respectifs, pas ici.

Route (relayée par HAProxy sous /api/agent/credential/...) :
  GET /api/catalogue  -> applications + liens libres + connexions publiées
"""
import json
import logging

from flask import Blueprint, request, jsonify

from auth import verify_user_header

logger = logging.getLogger(__name__)

app_links_bp = Blueprint('app_links', __name__)


def _projection():
    """Applications déclarées par l'inventaire, lues dans `arch.catalogue`.

    Le manifeste est rendu par Ansible à chaque déploiement : c'est lui qui porte
    l'adresse, le nom, l'icône et l'ordre. Rien n'en est recopié en base."""
    from config import POLICY_MANIFEST_PATH
    with open(POLICY_MANIFEST_PATH, encoding='utf-8') as f:
        manifest = json.load(f)
    out = []
    for a in ((manifest.get('arch') or {}).get('catalogue') or []):
        if not a.get('id') or not a.get('url'):
            continue
        out.append({
            'id': a['id'],
            'ref': a.get('ref') or ('app:%s' % a['id']),
            'label': a.get('name') or a['id'],
            'url': a['url'],
            'icon': a.get('icon') or 'link',
            'description': a.get('description') or '',
            'order': a.get('order', 0),
            'type': a.get('type') or 'oidc',
            'groups': list(a.get('userGroups') or []) + list(a.get('adminGroups') or []),
            'deployed': a.get('deployed', True) is not False,
        })
    out.sort(key=lambda x: (x.get('order') or 0, (x.get('label') or '').lower()))
    return out


@app_links_bp.route('/api/catalogue', methods=['GET'])
@verify_user_header
def my_app_links():
    """Applications visibles par l'appelant.

    Une application sans groupe est visible de tous ; sinon il faut une
    intersection avec les groupes de l'appelant.

    Manifeste absent ou illisible -> 503 : le portail n'invente pas un catalogue
    de repli, il dit que sa source est indisponible."""
    groups = request.groups
    if 'group' in request.args:
        import roles
        from routes.content import VIEW_AUDIENCES
        if not roles.is_admin():
            return jsonify({'error': 'Réservé aux administrateurs', 'code': 'admin_required'}), 403
        audience = request.args['group']
        if audience not in VIEW_AUDIENCES:
            return jsonify({'error': 'Audience inconnue', 'code': 'bad_request'}), 400
        groups = [audience]
    try:
        apps = _projection()
    except Exception:
        logger.error("catalogue: policy-manifest illisible", exc_info=True)
        return jsonify({'error': 'Catalogue indisponible : policy-manifest illisible. '
                                 'Verifier que deploy-core.yml a rendu le manifeste.',
                        'code': 'manifest_unavailable'}), 503

    from routes.links import load_free_links
    catalogue = apps + _free_as_catalogue(apps, load_free_links()) + _published_connections()
    catalogue.sort(key=lambda x: (x.get('order') or 0, (x.get('label') or '').lower()))
    visibles = [a for a in catalogue if served_to(a, groups)]
    return jsonify({'links': visibles})


def served_to(tile, groups):
    """Une application non deployee (`deployed: false` a l'inventaire) n'est servie a
    personne : sa tuile menerait a un service arrete. Sinon, une tuile sans groupe
    est servie a tous, et il faut une intersection avec ses groupes."""
    if tile.get('deployed') is False:
        return False
    return not tile['groups'] or bool(set(groups or []) & set(tile['groups']))


def _free_as_catalogue(apps, links):
    """Liens libres (objet du portail) projetés au format catalogue, fusionnés
    avec les applications de l'inventaire.

    L'INVENTAIRE PRIME : un lien libre de même `id` qu'une application est écarté
    (l'application authoritative gagne). `links` est fourni par l'appelant, qui
    choisit sa tenue face a une panne du store (le catalogue s'en passe, la vision
    reelle refuse de repondre)."""
    inv_ids = {a['id'] for a in apps}
    out = []
    for l in links:
        if l['id'] in inv_ids:
            continue  # supplanté par une application de l'inventaire
        out.append({
            'id': l['id'],
            'ref': 'link:%s' % l['id'],
            'label': l['label'],
            'url': l['url'],
            'icon': l['icon'] or 'link',
            'description': '',
            'order': l['order'],
            'type': 'link',
            'groups': l['groups'],
        })
    return out


def publication_tile(r, groups):
    """Tuile d'une connexion publiee (ligne de db.published_connections)."""
    return {
        'id': 'conn-%s' % r['connection_id'],
        'ref': 'conn:%s' % r['connection_id'],
        'label': r['label'] or r['connection_name'],
        'url': '',
        'icon': r['icon'] or 'app-window',
        'description': r['connection_name'] or '',
        'order': 0,
        'type': 'guacamole',
        'groups': groups,
    }


def _published_connections():
    """Connexions Guacamole publiées comme applications (RemoteApp présentées en
    raccourci). Une connexion est publiée si elle porte des GROUPES CIBLES
    (attribut `portail-groups`, posé par PUT /api/connections/<source>/<id>/application) ;
    seuls leurs membres reçoivent la tuile (filtre de my_app_links). Libellé à
    défaut : le nom de la connexion. Tuile `type: guacamole`, lançable via
    /api/sessions (ref = 'conn:<id>'). L'accès RÉEL reste arbitré par Guacamole
    au lancement : afficher n'ouvre aucun droit.

    Best-effort : DB Guacamole injoignable -> [] (le catalogue reste servi ;
    seules les connexions publiées manquent)."""
    import db
    from routes.publications import parse_groups
    conn = None
    out = []
    try:
        conn = db.get_guacamole_connection('guacamole')
        cur = conn.cursor()
        for r in db.published_connections(cur):
            groups = parse_groups(r['groups'])
            if not groups:
                continue  # sans groupe cible : servie à personne
            out.append(publication_tile(r, groups))
    except Exception:
        logger.warning("catalogue: connexions publiées indisponibles", exc_info=True)
    finally:
        if conn:
            conn.close()
    return out
