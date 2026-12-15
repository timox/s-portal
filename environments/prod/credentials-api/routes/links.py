#!/usr/bin/env python3
"""`LienLibre` — objet possédé par le portail : un raccourci simple (libellé +
URL + icône + groupes) que l'admin ajoute DEPUIS l'interface, sans déploiement.

Distinction assumée avec une `Application` (MODELE-OBJETS.md) : une application
est un objet lourd de l'INVENTAIRE (backend, route HAProxy, client OIDC, flag de
déploiement) ; un lien libre n'a rien de tout ça — il ne fait qu'ouvrir une URL.
L'inventaire garde donc le monopole des applications ; le portail possède les
liens libres, exactement comme il possède déjà le masquage d'affichage.

Règle de priorité : **l'inventaire prime**. Le catalogue (`/api/catalogue`)
déduplique par `id` et une application de l'inventaire écrase un lien libre de
même `id`. Un lien libre promu en application (même slug ajouté à l'inventaire)
disparaît donc naturellement au profit de l'application.

Affichage : un lien libre a un `id`, il tombe donc sous le masquage par audience
(`content:<vue>:presentation:<groupe>`) comme n'importe quelle tuile — rien à
ajouter côté masquage. La visibilité de base suit les `groups` du lien (pas de
groupe = visible de tous, sinon intersection avec les groupes de l'appelant),
appliquée CÔTÉ SERVEUR par `/api/catalogue`.

Écritures réservées aux admins (X-Forwarded-Groups ∩ ADMIN_GROUPS). Chaque
création/modification/suppression est tracée dans la catégorie `affectation`
(programme `affectation-trace`) : elle apparaît dans le Journal des actions.

Stockage : pomeguac_settings, clé unique `links:free` (une liste JSON).

Routes (relayées par HAProxy sous /api/...) :
  GET    /api/links            -> liste (admin ; gestion)
  POST   /api/links            -> créer {label, url, icon, groups}
  PUT    /api/links/{id}       -> modifier
  DELETE /api/links/{id}       -> supprimer
"""
import json
import logging
import re
import unicodedata

from flask import Blueprint, request, jsonify

from auth import verify_user_header, ADMIN_GROUPS
from db import get_db_connection
import session_trace

TRACE_APP = 'affectation-trace'
STORE_KEY = 'links:free'

_MAX_LINKS = 100
_MAX_LABEL = 80
_MAX_URL = 2000
_MAX_ICON = 32
_MAX_GROUPS = 30

logger = logging.getLogger(__name__)
links_bp = Blueprint('links', __name__)


# --- Stockage (même pattern que content.py) --------------------------------
def _load():
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT value FROM pomeguac_settings WHERE key = %s", (STORE_KEY,))
        row = cur.fetchone()
        if row and row['value']:
            data = json.loads(row['value'])
            return data if isinstance(data, list) else []
    except Exception:
        logger.warning("links: lecture %s impossible", STORE_KEY, exc_info=True)
    finally:
        if conn:
            conn.close()
    return []


def _persist(links, by):
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO pomeguac_settings (key, value, updated_by, updated_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (key) DO UPDATE
              SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by,
                  updated_at = CURRENT_TIMESTAMP
            """,
            (STORE_KEY, json.dumps(links, ensure_ascii=False), by),
        )
        conn.commit()
    finally:
        conn.close()


def load_free_links():
    """Liens libres normalisés, pour la fusion dans /api/catalogue.

    Best-effort : ne lève JAMAIS. Une panne du store ne doit pas faire tomber le
    catalogue (dont les applications, elles, viennent du manifeste)."""
    try:
        return [_clean_stored(l) for l in _load() if isinstance(l, dict) and l.get('id')]
    except Exception:
        logger.warning("links: normalisation impossible", exc_info=True)
        return []


def _clean_stored(l):
    return {
        'id': str(l.get('id')),
        'label': str(l.get('label') or l.get('id')),
        'url': str(l.get('url') or ''),
        'icon': str(l.get('icon') or 'link'),
        'order': int(l.get('order') or 0) if str(l.get('order') or '0').lstrip('-').isdigit() else 0,
        'groups': [str(g) for g in (l.get('groups') or []) if str(g).strip()],
    }


# --- Validation ------------------------------------------------------------
_SLUG_RE = re.compile(r'[^a-z0-9]+')


def _slug(label):
    """Slug kebab ASCII : base de l'`id`. « Portail RH » -> « portail-rh »."""
    ascii_ = unicodedata.normalize('NFKD', label).encode('ascii', 'ignore').decode()
    s = _SLUG_RE.sub('-', ascii_.lower()).strip('-')
    return s or 'lien'


def _unique_id(base, existing):
    """`id` stable et unique parmi les liens libres (base, base-2, base-3…)."""
    if base not in existing:
        return base
    n = 2
    while f'{base}-{n}' in existing:
        n += 1
    return f'{base}-{n}'


def _valid_url(url):
    """N'autorise que http/https : un lien est un raccourci de navigation, pas
    un vecteur (javascript:, data:… seraient une injection à l'ouverture)."""
    return isinstance(url, str) and re.match(r'^https?://', url.strip(), re.I) is not None


def _is_admin():
    return bool(ADMIN_GROUPS.intersection(request.groups or []))


def _parse_body():
    """Extrait et valide {label, url, icon, groups}. Retourne (dict, None) ou
    (None, (message, code))."""
    body = request.get_json(silent=True) or {}
    label = str(body.get('label') or '').strip()
    url = str(body.get('url') or '').strip()
    icon = str(body.get('icon') or 'link').strip()[:_MAX_ICON] or 'link'
    groups = body.get('groups') or []
    if not label:
        return None, ('« label » requis', 400)
    if len(label) > _MAX_LABEL:
        return None, (f'« label » trop long (max {_MAX_LABEL})', 400)
    if not _valid_url(url):
        return None, ('« url » doit commencer par http:// ou https://', 400)
    if len(url) > _MAX_URL:
        return None, ('« url » trop longue', 400)
    if not isinstance(groups, list):
        return None, ('« groups » doit être une liste', 400)
    groups = [str(g).strip() for g in groups if str(g).strip()][:_MAX_GROUPS]
    return {'label': label, 'url': url, 'icon': icon, 'groups': groups}, None


def _trace(action, link):
    session_trace.record(
        'modif_liens', username=getattr(request, 'username', None),
        detail={'action': action, 'id': link.get('id'), 'label': link.get('label'),
                'url': link.get('url'), 'groups': link.get('groups')},
        app_name=TRACE_APP,
    )


# --- Routes ----------------------------------------------------------------
@links_bp.route('/api/links', methods=['GET'])
@verify_user_header
def list_links():
    """Tous les liens libres (gestion admin). La visibilité par groupes est
    appliquée par /api/catalogue, pas ici : l'admin gère l'ensemble."""
    if not _is_admin():
        return jsonify({'error': 'Acces refuse'}), 403
    # `superseded` = un lien libre dont l'`id` existe aussi comme application de
    # l'inventaire : il est écarté du catalogue (l'inventaire prime). On le
    # signale à l'admin plutôt que de le faire disparaître en silence.
    inv_ids = set()
    try:
        from routes.app_links import _projection
        inv_ids = {a['id'] for a in _projection()}
    except Exception:
        logger.warning("links: ids inventaire indisponibles (superseded non calculé)", exc_info=True)
    out = []
    for l in sorted(load_free_links(), key=lambda x: (x['order'], x['label'].lower())):
        out.append({**l, 'superseded': l['id'] in inv_ids})
    return jsonify({'links': out})


@links_bp.route('/api/links', methods=['POST'])
@verify_user_header
def create_link():
    if not _is_admin():
        return jsonify({'error': 'Acces refuse'}), 403
    data, err = _parse_body()
    if err:
        return jsonify({'error': err[0]}), err[1]
    links = _load()
    if len(links) >= _MAX_LINKS:
        return jsonify({'error': f'Trop de liens (max {_MAX_LINKS})'}), 409
    existing = {str(l.get('id')) for l in links if isinstance(l, dict)}
    link = _clean_stored(data)
    link['id'] = _unique_id(_slug(data['label']), existing)
    link['order'] = (max([l.get('order', 0) for l in links], default=0) + 1) if links else 1
    links.append(link)
    _persist(links, getattr(request, 'username', None))
    _trace('create', link)
    logger.info("link CREATE %s par %s", link['id'], getattr(request, 'username', None))
    return jsonify(link), 201


@links_bp.route('/api/links/<link_id>', methods=['PUT'])
@verify_user_header
def update_link(link_id):
    if not _is_admin():
        return jsonify({'error': 'Acces refuse'}), 403
    data, err = _parse_body()
    if err:
        return jsonify({'error': err[0]}), err[1]
    links = _load()
    idx = next((i for i, l in enumerate(links)
                if isinstance(l, dict) and str(l.get('id')) == link_id), None)
    if idx is None:
        return jsonify({'error': 'Lien introuvable'}), 404
    # id immuable (l'affichage/masquage y est indexé) ; l'ordre existant est
    # conservé sauf demande explicite.
    order = links[idx].get('order', 0)
    if 'order' in (request.get_json(silent=True) or {}):
        try:
            order = int((request.get_json(silent=True) or {}).get('order'))
        except (TypeError, ValueError):
            pass
    link = _clean_stored(data)
    link['id'] = link_id
    link['order'] = order
    links[idx] = link
    _persist(links, getattr(request, 'username', None))
    _trace('update', link)
    logger.info("link UPDATE %s par %s", link_id, getattr(request, 'username', None))
    return jsonify(link)


@links_bp.route('/api/links/<link_id>', methods=['DELETE'])
@verify_user_header
def delete_link(link_id):
    if not _is_admin():
        return jsonify({'error': 'Acces refuse'}), 403
    links = _load()
    victim = next((l for l in links
                   if isinstance(l, dict) and str(l.get('id')) == link_id), None)
    if victim is None:
        return jsonify({'error': 'Lien introuvable'}), 404
    links = [l for l in links if not (isinstance(l, dict) and str(l.get('id')) == link_id)]
    _persist(links, getattr(request, 'username', None))
    _trace('delete', _clean_stored(victim))
    logger.info("link DELETE %s par %s", link_id, getattr(request, 'username', None))
    return jsonify({'deleted': link_id})
