"""Inventaire des certificats : projection en lecture seule, rien n'est stocké.

`days_left` et `status` se calculent à la lecture depuis `not_after`, lu dans le
certificat lui-même (jamais une date saisie à l'émission). Contrat :
openapi.yaml, GET /api/certs/inventory.
"""
from datetime import datetime, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import NameOID


def status(days_left, thresholds):
    if days_left < 0:
        return 'expired'
    if days_left <= thresholds['critical_days']:
        return 'critical'
    if days_left <= thresholds['plan_days']:
        return 'plan'
    if days_left <= thresholds['info_days']:
        return 'info'
    return 'ok'


def _cn(name):
    attrs = name.get_attributes_for_oid(NameOID.COMMON_NAME)
    return attrs[0].value if attrs else name.rfc4514_string()


def item(pem, source, renewal, location, thresholds, now=None, revoked_at=None):
    """Entrée d'inventaire d'un certificat PEM. `location` : {kind, host}, le
    numéro de série lu est celui du certificat lui-même (matches=true).
    `revoked_at` (PKI interne, lu dans OpenBao) : un certificat révoqué a le statut
    `revoked`, quelle que soit son échéance."""
    cert = x509.load_pem_x509_certificate(pem if isinstance(pem, bytes) else pem.encode())
    try:
        sans = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        sans = []
    now = now or datetime.now(timezone.utc)
    days = (cert.not_valid_after_utc - now).days
    serial = format(cert.serial_number, 'x')
    return {
        'id': cert.fingerprint(hashes.SHA256()).hex(),
        'source': source,
        'subject': _cn(cert.subject),
        'sans': sans,
        'issuer': _cn(cert.issuer),
        'serial_number': serial,
        'not_after': cert.not_valid_after_utc.strftime('%Y-%m-%dT%H:%M:%SZ'),
        'days_left': days,
        'status': 'revoked' if revoked_at else status(days, thresholds),
        'revoked_at': revoked_at,
        'renewal': renewal,
        'consistent': True,
        'locations': [{**location, 'serial_number': serial, 'matches': True}],
    }
