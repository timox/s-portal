"""GET /api/dns/check : constats DNS des noms exposés en externe.

Le DNS est en split-brain : la zone du fournisseur fait foi pour « exposé en
externe ». L'agent d'OpenBao (capability dns) rend les faits (zone, serveurs de
noms, résolveur interne, VIP Kemp) ; ici on y ajoute ce que seul le portail
sait : ce que la Policy déclare publié en externe. credentials-api n'interroge
ni le DNS ni le fournisseur directement. Contrat : openapi.yaml, tag dns.
"""

import logging

from flask import Blueprint, jsonify, request
import requests as http_requests

from config import ACME_AGENT_URL
from auth import verify_user_header, _require_admin
from routes.policy import _load_manifest

logger = logging.getLogger(__name__)

dns_check_bp = Blueprint('dns_check', __name__)


def declared_hosts(manifest):
    """Noms que la Policy déclare publiés en externe (arch.services, dns=externe)."""
    services = (manifest.get('arch') or {}).get('services') or []
    return {str(s['host']).split('/')[0].lower() for s in services
            if s.get('dns') == 'externe' and s.get('host')}


def _covered(host, exposed):
    """Un nom est exposé s'il figure dans la zone, ou si un joker de la zone le couvre."""
    return host in exposed or any(n.startswith('*.') and host.endswith(n[1:]) for n in exposed)


def merge(agent_data, declared):
    """Ajoute `declared` aux noms de l'agent et les deux constats qui viennent de
    la Policy : undeclared_exposure (exposé, inconnu du portail) et
    declared_not_exposed (déclaré externe, absent de la zone)."""
    items = []
    exposed = set()
    for it in agent_data.get('items', []):
        exposed.add(it['name'])
        known = _covered(it['name'], declared) or it['name'] in declared
        findings = list(it.get('findings', []))
        status = it.get('status', 'ok')
        if not known:
            findings.append('undeclared_exposure')
            status = 'diverge' if status == 'ok' else status
        items.append(dict(it, declared=known, findings=findings, status=status))
    for host in sorted(h for h in declared if not _covered(h, exposed)):
        items.append({'name': host, 'declared': True, 'status': 'missing', 'findings': ['declared_not_exposed']})
    return dict(agent_data, items=items)


def _agent_dns_check():
    """Appel à l'agent OpenBao (capability dns). Retourne (status, data)."""
    url = ACME_AGENT_URL.rstrip('/') + '/api/vms/self/agent/dns/check'
    r = http_requests.get(url, timeout=60)
    try:
        body = r.json()
    except ValueError:
        return r.status_code, {'raw': r.text}
    if r.ok and isinstance(body, dict) and 'data' in body:
        return r.status_code, body['data']
    return r.status_code, body


@dns_check_bp.route('/api/dns/check', methods=['GET'])
@verify_user_header
def dns_check():
    deny = _require_admin()
    if deny:
        return deny
    if not ACME_AGENT_URL:
        return jsonify({'error': "Capability dns non configurée (ACME_AGENT_URL)"}), 503
    manifest, err = _load_manifest()
    if err:
        return jsonify({'error': err[0]}), err[1]
    try:
        status, data = _agent_dns_check()
    except http_requests.RequestException as e:
        logger.error('dns check: agent injoignable: %s', e)
        return jsonify({'error': 'Agent OpenBao injoignable'}), 502
    if status != 200:
        logger.error('dns check: agent a répondu %s: %s', status, data)
        return jsonify({'error': (data.get('error') if isinstance(data, dict) else None) or 'Échec de la capability dns'}), \
            (503 if status == 503 else 502)
    return jsonify(merge(data, declared_hosts(manifest)))


@dns_check_bp.route('/api/dns/records', methods=['POST'])
@verify_user_header
def dns_record_create():
    deny = _require_admin()
    if deny:
        return deny
    if not ACME_AGENT_URL:
        return jsonify({'error': "Capability dns non configurée (ACME_AGENT_URL)"}), 503
    fqdn = str((request.get_json(silent=True) or {}).get('fqdn', '')).strip().lower()
    who = getattr(request, 'username', '?')
    try:
        r = http_requests.post(ACME_AGENT_URL.rstrip('/') + '/api/vms/self/agent/dns/records', json={'fqdn': fqdn}, timeout=60)
        body = r.json()
    except (http_requests.RequestException, ValueError) as e:
        logger.error('dns record %s par %s: agent injoignable: %s', fqdn, who, e)
        return jsonify({'error': 'Agent OpenBao injoignable'}), 502
    if r.status_code != 201:
        logger.error('dns record %s par %s refusé (HTTP %s): %s', fqdn, who, r.status_code, body)
        err = (body.get('error') if isinstance(body, dict) else None) or 'Création refusée'
        return jsonify({'error': err}), (r.status_code if r.status_code in (400, 409, 503) else 502)
    logger.info('Enregistrement DNS créé : %s par %s', fqdn, who)
    return jsonify(body.get('data', body)), 201
