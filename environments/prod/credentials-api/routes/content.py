#!/usr/bin/env python3
"""Contenu éditable du portail — textes (overrides) + pages d'aide PAR VUE.
Magasin de PRÉSENTATION (même esprit que app_links) : permet à l'admin de
modifier les zones de texte et de gérer des pages d'aide statiques PER-VIEW
SANS redéploiement. Ne change JAMAIS la logique ni la sécurité — uniquement des
libellés et du contenu affiché.
Vue = section du portail utilisateur (applications, connexions-distantes,
mes-identifiants, mes-fichiers, profil-keycloak, bastion-ephemere).
Stockage : sportal_settings
  - clé 'content:<viewId>' : {texts, helpPages}
  - clé 'content:<viewId>:presentation:<groupe>' : {hidden, labels, order}
    L'AFFICHAGE est porté par le GROUPE (l'audience), pas par le portail entier :
    trois groupes = trois vues, jamais une fusion. C'est ce qui le rend délégable
    aux correspondants sans qu'un masquage local devienne global.
    Exemple : 'content:applications', 'content:connexions-distantes', etc.
    texts : map {clé_texte: valeur} — OVERRIDES ; front fusionne avec défauts codés.
    helpPages : liste {slug,title,body_md,groups,order,enabled}.
    hidden : liste d'ids que la PAGE n'affiche pas.
    labels : map {id: libellé} — surcharge le nom venu de l'inventaire.
    order  : liste d'ids, dans l'ordre d'affichage voulu.
Masquer, renommer et réordonner vivent ICI et pas dans /api/catalogue : le catalogue est une PROJECTION
des `Application` (read-model, sans état propre — MODELE-OBJETS.md), tandis que
« ce que ma page montre » est une propriété du portail, qui est une `Application`
comme une autre et possède donc ses données. Masquer ne ferme aucun accès :
l'URL reste atteignable, la barrière est HAProxy et Keycloak.
Écritures réservées aux admins (X-Forwarded-Groups ∩ ADMIN_GROUPS, côté serveur ;
l'UI ne peut pas usurper). Markdown → HTML → bleach sanitize côté serveur.
Routes (relayées par HAProxy sous /api/applications/portail/content/...) :
  GET    /api/applications/portail/content/{viewId}
  GET    /api/applications/portail/content/{viewId}/presentation
  PUT    /api/applications/portail/content/{viewId}/presentation
  GET    /api/applications/portail/content/{viewId}/texts
  PUT    /api/applications/portail/content/{viewId}/texts
  GET    /api/applications/portail/content/{viewId}/help-pages
  POST   /api/applications/portail/content/{viewId}/help-pages
  PUT    /api/applications/portail/content/{viewId}/help-pages/{slug}
  DELETE /api/applications/portail/content/{viewId}/help-pages/{slug}
"""
import os
import json
import datetime
import logging
import re
import markdown as _markdown
import bleach
from flask import Blueprint, request, jsonify
from auth import verify_user_header, ADMIN_GROUPS
from db import get_db_connection
from config import PORTAL_ADMIN_GROUP, PORTAL_USER_GROUP
import session_trace
import roles

TRACE_APP = 'affectation-trace'

logger = logging.getLogger(__name__)
content_bp = Blueprint('content', __name__)
# Clés de stockage par vue (format: 'content:<viewId>')
def _content_key(view_id):
    """Clé de stockage pour une vue donnée (textes, pages d'aide)."""
    return f'content:{view_id}'
def _presentation_key(view_id, groupe):
    """Clé de l'AFFICHAGE d'une vue POUR UNE AUDIENCE.
    L'audience est un groupe — y compris les trois niveaux, qui sont eux-mêmes des
    groupes (example-admin-portail, example-correspondants-portail, example-user-portail). Une
    seule notion, donc, et pas deux mécanismes paralleles.
    Pourquoi par groupe : un document unique et global obligeait a reserver
    l'ecriture aux admins — un correspondant qui masquait une tuile la masquait
    pour tout le monde, sites compris dont il ne s'occupe pas. Rattache au
    groupe, l'affichage devient delegable.
    Corollaire assume : quelqu'un qui appartient a trois groupes a TROIS VUES, on
    ne fusionne pas. Il n'y a donc aucun conflit a arbitrer entre deux libelles."""
    return f'content:{view_id}:presentation:{groupe}'
# Vues du portail utilisateur + vue "aide" pour pages d'aide globales
VALID_VIEWS = {
    'applications', 'connexions-distantes', 'mes-identifiants',
    'mes-fichiers', 'profil-keycloak', 'bastion-ephemere', 'aide',
    # Journal des modifications à l'attention des correspondants : des pages
    # d'aide comme les autres, dans leur propre vue (écrites par un admin, lues
    # par les correspondants). Pas de mécanisme de contenu distinct.
    'changelog',
}
# Bornes de validation (écritures admin, mais on cadre quand même).
_KEY_RE = re.compile(r'^[a-z0-9][a-z0-9._-]{0,80}$')   # clé de texte : home.title, tooltip.ttl…
_SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,60}$')     # slug de page d'aide
_MAX_TEXTS = 1000
_MAX_TEXT_LEN = 5000
_MAX_PAGES = 200
_MAX_MD_LEN = 100000
# Nom de groupe accepte comme audience (AD/Keycloak : lettres, chiffres, - _ . / @).
_GROUPE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/@-]{0,120}$')
# Ordre DECLARE des audiences : sert a choisir la vue par defaut de quelqu'un qui
# appartient a plusieurs groupes. Sans cette declaration on prendrait « le premier
# groupe rencontre », c'est-a-dire un choix que personne n'a fait. Vient de
# l'inventaire (PORTAL_VIEW_AUDIENCES) ; a defaut, la meme derivation que
# l'inventaire : admin, groupe de chaque role, groupes de perimetre, utilisateurs.
def _default_audiences():
    out = [PORTAL_ADMIN_GROUP]
    for r in roles.ROLES:
        out.append(r['group'])
    for r in roles.ROLES:
        out.extend(sorted(r['only_groups'] or []))
    out.append(PORTAL_USER_GROUP)
    return ','.join(dict.fromkeys(g for g in out if g))


VIEW_AUDIENCES = [g.strip() for g in os.environ.get(
    'PORTAL_VIEW_AUDIENCES', _default_audiences()).split(',') if g.strip()]
# Whitelist HTML pour le rendu Markdown des pages d'aide (contenu admin, mais on
# sanitize par principe : pas de <script>, pas d'attributs d'événement, etc.).
_ALLOWED_TAGS = [
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'br', 'hr',
    'ul', 'ol', 'li', 'strong', 'em', 'b', 'i', 'u', 'del', 'sub', 'sup',
    'a', 'code', 'pre', 'blockquote', 'span', 'div',
    'table', 'thead', 'tbody', 'tr', 'th', 'td', 'img',
]
_ALLOWED_ATTRS = {
    'a': ['href', 'title', 'target', 'rel'],
    'img': ['src', 'alt', 'title'],
    'code': ['class'],
    'span': ['class'],
    'div': ['class'],
    'th': ['align'],
    'td': ['align'],
}
_ALLOWED_PROTOCOLS = ['http', 'https', 'mailto']
# ---------------------------------------------------------------------------
# Stockage générique (sportal_settings) — même pattern que app_links.
# ---------------------------------------------------------------------------
class ContentUnavailable(Exception):
    """Une lecture impossible ne doit jamais être traitée comme un réglage vide."""


@content_bp.app_errorhandler(ContentUnavailable)
def content_unavailable(_error):
    return jsonify({'error': 'Lecture des réglages indisponible', 'code': 'db_unavailable'}), 503


def _load(key, default):
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT value FROM sportal_settings WHERE key = %s", (key,))
        row = cur.fetchone()
        if row and row['value']:
            return json.loads(row['value'])
    except Exception:
        logger.warning("content: lecture %s impossible", key, exc_info=True)
        raise ContentUnavailable()
    finally:
        if conn:
            conn.close()
    return default
def _save(key, value, by):
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO sportal_settings (key, value, updated_by, updated_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (key) DO UPDATE
              SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by,
                  updated_at = CURRENT_TIMESTAMP
            """,
            (key, json.dumps(value, ensure_ascii=False), by),
        )
        conn.commit()
    finally:
        conn.close()
def _render_md(md_text):
    """Markdown -> HTML sanitizé (whitelist stricte). Contenu admin, mais on ne
    fait jamais confiance au HTML brut : bleach retire tout hors whitelist."""
    html = _markdown.markdown(
        md_text or '',
        extensions=['extra', 'sane_lists', 'nl2br', 'tables'],
        output_format='html',
    )
    return bleach.clean(
        html,
        tags=_ALLOWED_TAGS,
        attributes=_ALLOWED_ATTRS,
        protocols=_ALLOWED_PROTOCOLS,
        strip=True,
    )
def _is_admin():
    return bool(ADMIN_GROUPS.intersection(request.groups or []))
# ---------------------------------------------------------------------------
# Textes (overrides clé -> valeur) PAR VUE
# ---------------------------------------------------------------------------
@content_bp.route('/api/applications/portail/content/<view_id>/texts', methods=['GET'])
@verify_user_header
def get_texts(view_id):
    """Map des overrides de texte pour une vue. Le front la fusionne avec ses
    défauts codés (t('clé','défaut')). Lisible par tout utilisateur authentifié."""
    if view_id not in VALID_VIEWS:
        return jsonify({'error': f'Vue inconnue: {view_id}'}), 400
    content = _load(_content_key(view_id), {})
    texts = content.get('texts', {})
    if not isinstance(texts, dict):
        texts = {}
    return jsonify({'texts': texts})
@content_bp.route('/api/applications/portail/content/<view_id>/texts', methods=['PUT'])
@verify_user_header
def put_texts(view_id):
    """Remplace la map d'overrides pour une vue (admin). Une clé retirée = retour
    au défaut codé. Garde-fou : refuse de tout vider sans force=true."""
    if view_id not in VALID_VIEWS:
        return jsonify({'error': f'Vue inconnue: {view_id}'}), 400
    # Contenu (textes, pages d'aide) = admin. La presentation par audience, elle,
    # est ouverte au niveau 1 — mais c'est un autre endpoint.
    if not _is_admin():
        return jsonify({'error': 'Acces refuse'}), 403
    body = request.get_json(silent=True) or {}
    texts = body.get('texts')
    if not isinstance(texts, dict):
        return jsonify({'error': '"texts" (objet clé -> valeur) requis'}), 400
    clean = {}
    for k, v in texts.items():
        k = str(k).strip()
        if not _KEY_RE.match(k) or v is None:
            continue
        clean[k] = str(v)[:_MAX_TEXT_LEN]
        if len(clean) >= _MAX_TEXTS:
            break
    content = _load(_content_key(view_id), {})
    if not clean and content.get('texts') and not body.get('force'):
        logger.warning("content texts PUT REFUSÉ (vidage sans force) par %s pour %s", request.username, view_id)
        return jsonify({'error': 'Refus de vider tous les textes sans force=true',
                        'code': 'empty_overwrite_refused'}), 409
    content['texts'] = clean
    _save(_content_key(view_id), content, request.username)
    logger.info("content texts PUT par %s pour vue '%s' (%d clés)", request.username, view_id, len(clean))
    return jsonify({'texts': clean})
# ---------------------------------------------------------------------------
# Présentation — ce que la page montre, sous quel nom, dans quel ordre
# ---------------------------------------------------------------------------
# UN seul document par vue, trois propriétés. Masquer, renommer et réordonner
# sont la MÊME nature : de l'affichage. Les séparer en trois endpoints n'aurait
# fait qu'un montage de plus.
_MAX_PRESENTATION = 200
def _presentation(content):
    """Extrait les 4 propriétés d'affichage du document de vue, en tolérant
    l'absence ou un type invalide (le document est aussi écrit par d'autres
    routes : textes, pages d'aide)."""
    hidden = content.get('hidden')
    labels = content.get('labels')
    order = content.get('order')
    descriptions = content.get('descriptions')
    return {
        'hidden': hidden if isinstance(hidden, list) else [],
        'labels': labels if isinstance(labels, dict) else {},
        'order': order if isinstance(order, list) else [],
        'descriptions': descriptions if isinstance(descriptions, dict) else {},
    }
def _audience(defaut_si_absent=True):
    """Groupe dont on regarde (ou modifie) la vue.
    `?group=` explicite, sinon le PREMIER groupe de l'appelant AU SENS DE
    l'inventaire : sportal_portal_view_audiences donne l'ordre des audiences, et
    on prend celle que l'appelant porte. Ce n'est donc pas « le premier groupe
    rencontre » — l'ordre est DECLARE, pas subi.
    Retourne (groupe, None) ou (None, reponse_d_erreur)."""
    demande = (request.args.get('group') or '').strip()
    if demande:
        if not _GROUPE_RE.match(demande):
            return None, (jsonify({'error': 'Nom de groupe invalide', 'code': 'bad_request'}), 400)
        return demande, None
    if not defaut_si_absent:
        return None, (jsonify({'error': 'Parametre "group" requis', 'code': 'bad_request'}), 400)
    porte = set(getattr(request, 'groups', []) or [])
    for g in VIEW_AUDIENCES:
        if g in porte:
            return g, None
    # Aucune audience declaree ne correspond : etat explicite, pas de vue muette.
    return None, (jsonify({'error': "Aucune vue ne correspond a vos groupes",
                           'code': 'no_audience'}), 404)
@content_bp.route('/api/applications/portail/content/<view_id>/presentation', methods=['GET'])
@verify_user_header
def get_presentation(view_id):
    """Propriétés d'affichage de cette page POUR UNE AUDIENCE : ids masqués,
    libellés surchargés, ordre. Lisible par tout utilisateur authentifié — le front
    en a besoin pour rendre sa page.
    `?group=` désigne la vue regardée. Un correspondant consulte ainsi celle de ses
    agents, un admin celle des correspondants ou des utilisateurs. **Regarder une
    vue n'ouvre aucun accès** : l'autorisation reste vérifiée par le serveur, pour
    l'utilisateur réel, à chaque appel."""
    if view_id not in VALID_VIEWS:
        return jsonify({'error': f'Vue inconnue: {view_id}'}), 400
    groupe, err = _audience()
    if err:
        return err
    # Perimetre (lecture par ?group=) : l'un de ses groupes, ou un groupe visible
    # de l'un de ses roles. Admin : tout groupe.
    if groupe not in (request.groups or []) and not roles.group_visible(groupe):
        return roles.out_of_scope()
    presentation = _presentation(_load(_presentation_key(view_id, groupe), {}))
    presentation['group'] = groupe
    # Indication pour le formulaire. Le PUT vérifie aussi l’existence dans Keycloak.
    presentation['canEdit'] = roles.has_capability('presentation.write') and roles.group_visible(groupe)
    return jsonify(presentation)
@content_bp.route('/api/applications/portail/content/<view_id>/presentation', methods=['PUT'])
@verify_user_header
def put_presentation(view_id):
    """Enregistre les propriétés d'affichage de cette page (admin).
    Corps : `{hidden?, labels?, order?, descriptions?}` — une clé absente est laissée intacte.
    Ça ne modifie AUCUNE `Application` : le portail note ce que SA page montre,
    sous quel nom et dans quel ordre. Masquer ne ferme aucun accès — l'URL reste
    joignable et /api/catalogue continue de servir l'application à qui a les
    groupes. Pour retirer une application pour de bon, c'est l'inventaire."""
    if view_id not in VALID_VIEWS:
        return jsonify({'error': f'Vue inconnue: {view_id}'}), 400
    # Ecriture ouverte au NIVEAU 1 : l'affichage d'un groupe appartient au role
    # qui s'en occupe (capacite presentation.write). Contrairement aux
    # textes/pages d'aide, qui restent admin.
    refus = roles.require_capability('presentation.write')
    if refus:
        return refus
    groupe, err = _audience(defaut_si_absent=False)
    if err:
        return err
    body = request.get_json(silent=True) or {}
    if not any(k in body for k in ('hidden', 'labels', 'order', 'descriptions')):
        return jsonify({'error': 'au moins une des cles "hidden", "labels", "order", "descriptions" requise'}), 400
    # Perimetre (ecriture) : groupe visible de l'appelant, puis existant dans
    # Keycloak (admin compris). Rien n'est enregistre en cas de refus.
    if not roles.group_visible(groupe):
        return roles.out_of_scope()
    try:
        if not roles.group_exists(groupe):
            return roles.target_not_found()
    except roles.KeycloakUnavailable:
        return roles.kc_unavailable()
    content = _load(_presentation_key(view_id, groupe), {})
    avant = _presentation(content)
    if 'hidden' in body:
        if not isinstance(body['hidden'], list):
            return jsonify({'error': '"hidden" doit etre une liste d\'ids'}), 400
        content['hidden'] = sorted({str(i).strip()[:64] for i in body['hidden']
                                    if str(i).strip()})[:_MAX_PRESENTATION]
    if 'labels' in body:
        if not isinstance(body['labels'], dict):
            return jsonify({'error': '"labels" doit etre un objet id -> libelle'}), 400
        # Un libelle vide = retour au nom de l'inventaire (on ne stocke pas le vide).
        content['labels'] = {str(k).strip()[:64]: str(v).strip()[:120]
                             for k, v in list(body['labels'].items())[:_MAX_PRESENTATION]
                             if str(k).strip() and str(v).strip()}
    if 'descriptions' in body:
        if not isinstance(body['descriptions'], dict):
            return jsonify({'error': '"descriptions" doit etre un objet id -> description'}), 400
        # Meme logique que labels : une description vide revient a celle de
        # l'inventaire (on ne stocke pas le vide).
        content['descriptions'] = {str(k).strip()[:64]: str(v).strip()[:200]
                                   for k, v in list(body['descriptions'].items())[:_MAX_PRESENTATION]
                                   if str(k).strip() and str(v).strip()}
    if 'order' in body:
        if not isinstance(body['order'], list):
            return jsonify({'error': '"order" doit etre une liste d\'ids'}), 400
        vus, ordre = set(), []
        for i in body['order']:
            i = str(i).strip()[:64]
            if i and i not in vus:
                vus.add(i)
                ordre.append(i)
        content['order'] = ordre[:_MAX_PRESENTATION]
    try:
        _save(_presentation_key(view_id, groupe), content, request.username)
    except Exception:
        # Base du portail injoignable : on le DIT. Repondre 200 laisserait croire
        # que le reglage est enregistre alors qu'il est perdu.
        logger.exception("presentation : ecriture impossible (vue '%s', groupe '%s')", view_id, groupe)
        return jsonify({'error': "Reglage non enregistre : base du portail injoignable",
                        'code': 'store_unavailable'}), 502
    presentation = _presentation(content)
    presentation['group'] = groupe
    # Trace de l'action interface : qui a change l'affichage de quelle vue, pour
    # quel groupe, et le DELTA lisible. Alimente le journal des actions.
    _av, _ap = set(avant['hidden']), set(presentation['hidden'])
    session_trace.record('modif_affichage', username=request.username, client='portail',
                         detail={'vue': view_id, 'groupe': groupe,
                                 'masques': sorted(_ap - _av),
                                 'demasques': sorted(_av - _ap),
                                 'renommes': sorted(presentation['labels'].keys()),
                                 'descriptions_modifiees': sorted(presentation['descriptions'].keys()),
                                 'reordonne': avant['order'] != presentation['order']},
                         app_name=TRACE_APP)
    logger.info("presentation PUT par %s : vue '%s' groupe '%s' (%d masques, %d libelles, %d ordonnes)",
                request.username, view_id, groupe, len(presentation['hidden']),
                len(presentation['labels']), len(presentation['order']))
    return jsonify(presentation)
# ---------------------------------------------------------------------------
# Pages d'aide
# ---------------------------------------------------------------------------
def _normalize_page(p):
    """Valide/normalise une page avant stockage (renvoie None si invalide)."""
    if not isinstance(p, dict):
        return None
    slug = str(p.get('slug') or '').strip().lower()
    title = str(p.get('title') or '').strip()
    if not _SLUG_RE.match(slug) or not title:
        return None
    return {
        'slug': slug,
        'title': title[:160],
        'body_md': str(p.get('body_md') or '')[:_MAX_MD_LEN],
        'groups': [str(g).strip() for g in (p.get('groups') or []) if str(g).strip()][:32],
        'order': int(p.get('order') or 0),
        'enabled': bool(p.get('enabled', True)),
    }
def _page_visible(p, admin, groups):
    if admin:
        return True
    if not p.get('enabled', True):
        return False
    pg = p.get('groups') or []
    return not pg or bool(groups & set(pg))
@content_bp.route('/api/applications/portail/content/<view_id>/help-pages', methods=['GET'])
@verify_user_header
def list_pages(view_id):
    """Liste des pages d'aide pour une vue. Non-admin : uniquement les pages
    actives dont il voit le groupe (ou sans groupe). Admin : toutes."""
    if view_id not in VALID_VIEWS:
        return jsonify({'error': f'Vue inconnue: {view_id}'}), 400
    admin = _is_admin()
    groups = set(request.groups or [])
    content = _load(_content_key(view_id), {})
    out = []
    for p in content.get('helpPages', []):
        if not isinstance(p, dict) or not _page_visible(p, admin, groups):
            continue
        out.append({'slug': p.get('slug'), 'title': p.get('title'),
                    'order': p.get('order', 0), 'enabled': p.get('enabled', True),
                    'groups': p.get('groups') or []})
    out.sort(key=lambda x: (x.get('order') or 0, (x.get('title') or '').lower()))
    return jsonify({'pages': out})
@content_bp.route('/api/applications/portail/content/<view_id>/help-pages/<slug>', methods=['GET'])
@verify_user_header
def get_page(view_id, slug):
    """Une page d'aide pour une vue. body_html = Markdown rendu + sanitizé.
    body_md pour admins (édition). 404 si absente ou non visible."""
    if view_id not in VALID_VIEWS:
        return jsonify({'error': f'Vue inconnue: {view_id}'}), 400
    admin = _is_admin()
    groups = set(request.groups or [])
    content = _load(_content_key(view_id), {})
    for p in content.get('helpPages', []):
        if isinstance(p, dict) and p.get('slug') == slug:
            if not _page_visible(p, admin, groups):
                return jsonify({'error': 'introuvable'}), 404
            resp = {'slug': p['slug'], 'title': p.get('title'),
                    'groups': p.get('groups') or [], 'order': p.get('order', 0),
                    'enabled': p.get('enabled', True),
                    'body_html': _render_md(p.get('body_md') or '')}
            if admin:
                resp['body_md'] = p.get('body_md') or ''
            return jsonify(resp)
    return jsonify({'error': 'introuvable'}), 404
@content_bp.route('/api/applications/portail/content/<view_id>/help-pages', methods=['POST'])
@verify_user_header
def create_page(view_id):
    if view_id not in VALID_VIEWS:
        return jsonify({'error': f'Vue inconnue: {view_id}'}), 400
    if not _is_admin():
        return jsonify({'error': 'Acces refuse'}), 403
    p = _normalize_page(request.get_json(silent=True) or {})
    if not p:
        return jsonify({'error': 'slug ([a-z0-9-]) et title requis'}), 400
    content = _load(_content_key(view_id), {})
    pages = content.get('helpPages', [])
    if not isinstance(pages, list):
        pages = []
    if any(isinstance(x, dict) and x.get('slug') == p['slug'] for x in pages):
        return jsonify({'error': 'slug déjà utilisé'}), 409
    if len(pages) >= _MAX_PAGES:
        return jsonify({'error': 'trop de pages'}), 409
    pages.append(p)
    content['helpPages'] = pages
    _save(_content_key(view_id), content, request.username)
    logger.info("help-page CREATE '%s' par %s pour vue '%s'", p['slug'], request.username, view_id)
    return jsonify({'page': p}), 201
@content_bp.route('/api/applications/portail/content/<view_id>/help-pages/<slug>', methods=['PUT'])
@verify_user_header
def update_page(view_id, slug):
    if view_id not in VALID_VIEWS:
        return jsonify({'error': f'Vue inconnue: {view_id}'}), 400
    # Contenu (textes, pages d'aide) = admin. La presentation par audience, elle,
    # est ouverte au niveau 1 — mais c'est un autre endpoint.
    if not _is_admin():
        return jsonify({'error': 'Acces refuse'}), 403
    body = request.get_json(silent=True) or {}
    body['slug'] = slug
    p = _normalize_page(body)
    if not p:
        return jsonify({'error': 'title requis'}), 400
    content = _load(_content_key(view_id), {})
    pages = content.get('helpPages', [])
    found = False
    for i, x in enumerate(pages):
        if isinstance(x, dict) and x.get('slug') == slug:
            pages[i] = p
            found = True
            break
    if not found:
        return jsonify({'error': 'introuvable'}), 404
    content['helpPages'] = pages
    _save(_content_key(view_id), content, request.username)
    logger.info("help-page UPDATE '%s' par %s pour vue '%s'", slug, request.username, view_id)
    return jsonify({'page': p})
@content_bp.route('/api/applications/portail/content/<view_id>/help-pages/<slug>', methods=['DELETE'])
@verify_user_header
def delete_page(view_id, slug):
    if view_id not in VALID_VIEWS:
        return jsonify({'error': f'Vue inconnue: {view_id}'}), 400
    if not _is_admin():
        return jsonify({'error': 'Acces refuse'}), 403
    content = _load(_content_key(view_id), {})
    pages = content.get('helpPages', [])
    kept = [x for x in pages if not (isinstance(x, dict) and x.get('slug') == slug)]
    if len(kept) == len(pages):
        return jsonify({'error': 'introuvable'}), 404
    content['helpPages'] = kept
    _save(_content_key(view_id), content, request.username)
    logger.info("help-page DELETE '%s' par %s pour vue '%s'", slug, request.username, view_id)
    return jsonify({'deleted': slug})


# ---------------------------------------------------------------------------
# Annonces — une par ROLE EMETTEUR, visible de la seule population de ce role
# ---------------------------------------------------------------------------
_MAX_ANNOUNCEMENT_LEN = 500


def _announcement_key(role_id):
    from db import ANNOUNCEMENT_KEY_PREFIX
    return ANNOUNCEMENT_KEY_PREFIX + role_id


def _announcement_item(role_id, a):
    return {'role': role_id, 'active': bool(a.get('active') and a.get('message')),
            'message': a.get('message') or '', 'updated_at': a.get('updated_at')}


@content_bp.route('/api/announcement', methods=['GET'])
@verify_user_header
def get_announcement():
    """Annonces applicables, lues par toute session authentifiee (sondage du front).

    Sans parametre : liste des annonces ACTIVES des roles dont la population
    contient l'appelant, dans l'ordre de l'inventaire (admin : toutes). `?role=` :
    l'annonce de ce role, meme retiree (ecran de redaction) ; admin : tout role,
    autre appelant : un role qu'il tient."""
    demande = (request.args.get('role') or '').strip()
    if demande:
        role = roles.role_by_id(demande)
        if role is None:
            return jsonify({'error': 'Rôle inconnu', 'code': 'unknown_role'}), 404
        if not roles.is_admin() and role not in roles.caller_roles():
            return jsonify({'error': 'Rôle non détenu', 'code': 'role_not_held'}), 403
        a = _load(_announcement_key(role['id']), None)
        return jsonify({'announcements': [_announcement_item(role['id'], a)] if a else []})
    out = []
    for role in roles.ROLES:
        if not roles.in_population(role):
            continue
        a = _load(_announcement_key(role['id']), {})
        item = _announcement_item(role['id'], a)
        if item['active']:
            out.append(item)
    return jsonify({'announcements': out})


@content_bp.route('/api/announcement', methods=['PUT'])
@verify_user_header
def put_announcement():
    """Publie (active=true) ou retire (active=false) l'annonce d'un role emetteur
    (capacite announce.publish). `role` obligatoire pour un admin ou un appelant a
    plusieurs roles emetteurs."""
    refus = roles.require_capability('announce.publish')
    if refus:
        return refus
    body = request.get_json(silent=True) or {}
    message = str(body.get('message') or '').strip()
    active = bool(body.get('active'))
    if len(message) > _MAX_ANNOUNCEMENT_LEN:
        return jsonify({'error': 'message trop long (%d caractères au plus)' % _MAX_ANNOUNCEMENT_LEN}), 400
    if active and not message:
        return jsonify({'error': 'message requis pour publier'}), 400
    role, err = roles.issuing_role('announce.publish', body.get('role'))
    if err:
        return err
    a = {'role': role['id'], 'message': message, 'active': active,
         'updated_at': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}
    _save(_announcement_key(role['id']), a, request.username)
    logger.info("annonce %s (role %s) par %s", 'PUBLIEE' if active else 'RETIREE',
                role['id'], request.username)
    return jsonify(a)
