#!/usr/bin/env python3
"""cert_export — conversions de format pour les certificats PKI interne et
Let's Encrypt (page admin Certificats). Toujours à partir du PEM déjà détenu
(OpenBao ou lego) : jamais un nouvel appel réseau, jamais une nouvelle clé.

Formats couverts : FORMATS ci-dessous, catalogue unique (id, extension, type
MIME, usage, présence de la clé) servi tel quel par GET /api/certs/formats et
consommé par `render`. PEM, chaîne, DER et PKCS#7 (.p7b) sont des conteneurs de
CERTIFICAT uniquement, par construction du format. Portent la clé : `key`,
`haproxy`, PKCS#12 (`pfx`/`p12`, le format Windows/Java qui « intègre la clé »).

`pem_cert` peut déjà être un BUNDLE (lego regroupe leaf+intermédiaire dans le
même .crt par défaut, cf `lego run --no-bundle`) : toutes les fonctions
éclatent le PEM en blocs et traitent le premier comme le leaf, les suivants
comme chaîne — qu'ils viennent de `pem_cert` ou d'un `pem_chain` séparé
(PKI interne, où OpenBao renvoie certificate et ca_chain distinctement).
"""

import datetime
import hashlib
import struct
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs7, pkcs12


def _load_all_certs(pem):
    """Éclate un PEM (un seul certificat ou un bundle) en liste d'objets
    Certificate, dans l'ordre d'apparition."""
    if not pem:
        return []
    certs, buf = [], []
    for line in pem.splitlines():
        buf.append(line)
        if line.strip() == '-----END CERTIFICATE-----':
            certs.append(x509.load_pem_x509_certificate('\n'.join(buf).encode()))
            buf = []
    return certs


def _leaf_and_chain(pem_cert, pem_chain=None):
    certs = _load_all_certs(pem_cert) + _load_all_certs(pem_chain)
    if not certs:
        raise ValueError('aucun certificat PEM valide')
    return certs[0], certs[1:]


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM)


def _load_key(pem_key, password=None):
    """Clé privée PEM. `password` : mot de passe d'une clé chiffrée (ignoré si la
    clé ne l'est pas)."""
    data = (pem_key or '').encode()
    try:
        return serialization.load_pem_private_key(data, password=password.encode() if password else None)
    except TypeError:
        if password:  # mot de passe fourni pour une clé en clair
            return serialization.load_pem_private_key(data, password=None)
        raise ValueError('clé privée chiffrée : renseigner son mot de passe')
    except ValueError:
        if password and b'ENCRYPTED' in data:
            raise ValueError('mot de passe de la clé privée incorrect')
        raise ValueError('clé privée PEM invalide')


def to_pem(pem_cert):
    """Certificat seul (leaf), PEM."""
    leaf, _ = _leaf_and_chain(pem_cert)
    return _pem(leaf)


def to_chain(pem_cert, pem_chain=None):
    """Intermédiaires seuls, PEM."""
    _, chain = _leaf_and_chain(pem_cert, pem_chain)
    if not chain:
        raise ValueError('aucun certificat intermédiaire pour ce certificat')
    return b''.join(_pem(c) for c in chain)


def to_fullchain(pem_cert, pem_chain=None):
    """Certificat + intermédiaires, PEM concaténé (leaf en premier)."""
    leaf, chain = _leaf_and_chain(pem_cert, pem_chain)
    return b''.join(_pem(c) for c in [leaf] + chain)


def to_key(pem_key):
    """Clé privée normalisée en PKCS#8 PEM, non chiffrée."""
    return _load_key(pem_key).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def to_haproxy(pem_cert, pem_key, pem_chain=None):
    """Certificat + intermédiaires + clé dans un seul PEM (directive HAProxy `crt`)."""
    return to_fullchain(pem_cert, pem_chain) + to_key(pem_key)


def to_der(pem_cert):
    """Certificat seul (leaf), DER (binaire)."""
    leaf, _ = _leaf_and_chain(pem_cert)
    return leaf.public_bytes(serialization.Encoding.DER)


def to_p7b(pem_cert, pem_chain=None):
    """Certificat + chaîne, PKCS#7 (.p7b) — pas de clé, jamais (format sans
    emplacement pour une clé privée)."""
    leaf, chain = _leaf_and_chain(pem_cert, pem_chain)
    return pkcs7.serialize_certificates([leaf] + chain, serialization.Encoding.DER)


def _p12_encryption(password):
    """Chiffrement PKCS#12 « legacy » (3DES + SHA1), équivalent de
    `openssl pkcs12 -legacy` : lisible par les consommateurs anciens
    (Windows, Kemp, Java) que le défaut AES de cryptography exclurait."""
    if not password:
        return serialization.NoEncryption()
    return (serialization.PrivateFormat.PKCS12.encryption_builder()
            .kdf_rounds(50000)
            .key_cert_algorithm(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC)
            .hmac_hash(hashes.SHA1())
            .build(password.encode()))


def to_pfx(pem_cert, pem_key, pem_chain=None, password=None, name=None):
    """Certificat + clé privée + chaîne, PKCS#12 (.pfx/.p12). Mot de passe
    optionnel (import Windows accepte un .pfx non protégé, avec avertissement)."""
    leaf, chain = _leaf_and_chain(pem_cert, pem_chain)
    key = _load_key(pem_key)
    return pkcs12.serialize_key_and_certificates(
        name=(name or 'certificate').encode(), key=key, cert=leaf, cas=chain or None,
        encryption_algorithm=_p12_encryption(password))


def to_key_encrypted(pem_key, password):
    """Clé privée PKCS#8 PEM chiffrée par mot de passe."""
    if not password:
        raise ValueError('mot de passe requis pour chiffrer la clé')
    return _load_key(pem_key).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password.encode()))


def to_key_der(pem_key):
    """Clé privée PKCS#8, DER binaire, non chiffrée."""
    return _load_key(pem_key).private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


_JKS_KEY_OID = bytes.fromhex('2b060104012a02110101')  # 1.3.6.1.4.1.42.2.17.1.1 (Sun JKS key protector)


def _der(tag, body):
    n = len(body)
    ln = bytes([n]) if n < 128 else (b'\x81' + bytes([n]) if n < 256 else b'\x82' + n.to_bytes(2, 'big'))
    return bytes([tag]) + ln + body


def _jks_utf(text):
    raw = text.encode('utf-8')
    return struct.pack('>H', len(raw)) + raw


def to_jks(pem_cert, pem_key, pem_chain=None, password=None, alias=None):
    """Keystore Java JKS : une entrée clé privée + chaîne, mot de passe commun
    au keystore et à la clé (comme `keytool -importkeystore`). Écrit à la main
    (le format est figé et documenté) : aucune bibliothèque Python ne l'écrit
    sans dépendance native. La protection de clé JKS est le chiffrement
    historique de Sun (flux SHA-1), pas un chiffrement moderne ; préférer le
    .p12 partout où Java 9+ est disponible."""
    if not password or len(password) < 6:
        raise ValueError('JKS : mot de passe de 6 caractères minimum')
    leaf, chain = _leaf_and_chain(pem_cert, pem_chain)
    pwd = password.encode('utf-16-be')
    pkcs8 = to_key_der(pem_key)
    salt = hashlib.sha1(pkcs8 + struct.pack('>d', time.time())).digest()  # 20 octets, unique par fichier
    stream, digest = b'', salt
    while len(stream) < len(pkcs8):
        digest = hashlib.sha1(pwd + digest).digest()
        stream += digest
    enc = bytes(a ^ b for a, b in zip(pkcs8, stream))
    blob = salt + enc + hashlib.sha1(pwd + pkcs8).digest()
    protected = _der(0x30, _der(0x30, _der(0x06, _JKS_KEY_OID) + _der(0x05, b'')) + _der(0x04, blob))
    out = struct.pack('>III', 0xFEEDFEED, 2, 1)
    out += struct.pack('>I', 1) + _jks_utf((alias or 'certificate').lower())
    out += struct.pack('>Q', int(time.time() * 1000)) + struct.pack('>I', len(protected)) + protected
    out += struct.pack('>I', 1 + len(chain))
    for c in [leaf] + chain:
        der = c.public_bytes(serialization.Encoding.DER)
        out += _jks_utf('X.509') + struct.pack('>I', len(der)) + der
    return out + hashlib.sha1(pwd + b'Mighty Aphrodite' + out).digest()


def to_certkey(pem_cert, pem_key):
    """Certificat + clé dans un seul PEM, sans chaîne."""
    return to_pem(pem_cert) + to_key(pem_key)


# Catalogue des formats exportables. `usage` s'affiche tel quel dans la page
# admin ; `password` : le format accepte un mot de passe de protection.
FORMATS = [
    {'id': 'pem', 'ext': 'crt', 'mime': 'application/x-pem-file', 'has_key': False, 'password': False,
     'label': 'Certificat PEM (.crt)',
     'usage': 'Certificat seul, texte. Apache, nginx, Postfix, import Linux, la plupart des équipements.'},
    {'id': 'chain', 'ext': 'chain.pem', 'mime': 'application/x-pem-file', 'has_key': False, 'password': False,
     'label': 'Chaîne CA PEM (.chain.pem)',
     'usage': 'Autorités intermédiaires seules. Apache SSLCertificateChainFile, magasins de confiance.'},
    {'id': 'fullchain', 'ext': 'fullchain.pem', 'mime': 'application/x-pem-file', 'has_key': False, 'password': False,
     'label': 'Certificat + chaîne PEM (.fullchain.pem)',
     'usage': 'Certificat puis intermédiaires, concaténés. nginx ssl_certificate, Apache SSLCertificateFile, Traefik. Clé à part.'},
    {'id': 'key', 'ext': 'key', 'mime': 'application/x-pem-file', 'has_key': True, 'password': False,
     'label': 'Clé privée PKCS#8 (.key)',
     'usage': 'Clé privée seule, non chiffrée. Associée au certificat PEM : nginx, Apache, Java, Postfix.'},
    {'id': 'key-encrypted', 'ext': 'encrypted.key', 'mime': 'application/x-pem-file', 'has_key': True, 'password': True,
     'label': 'Clé privée chiffrée (.encrypted.key)',
     'usage': 'Clé privée PKCS#8 protégée par mot de passe. Applications qui exigent une clé chiffrée, archivage.'},
    {'id': 'key-der', 'ext': 'key.der', 'mime': 'application/octet-stream', 'has_key': True, 'password': False,
     'label': 'Clé privée DER (.key.der)',
     'usage': 'Clé privée PKCS#8, binaire, non chiffrée. Java (PKCS8EncodedKeySpec), équipements embarqués.'},
    {'id': 'certkey', 'ext': 'certkey.pem', 'mime': 'application/x-pem-file', 'has_key': True, 'password': False,
     'label': 'Certificat + clé PEM (.certkey.pem)',
     'usage': 'Certificat et clé dans un fichier, sans chaîne. Services qui lisent un unique PEM.'},
    {'id': 'haproxy', 'ext': 'bundle.pem', 'mime': 'application/x-pem-file', 'has_key': True, 'password': False,
     'label': 'Bundle complet PEM (.bundle.pem)',
     'usage': 'Certificat + chaîne + clé dans un seul fichier. HAProxy (directive crt), Pound, stunnel.'},
    {'id': 'der', 'ext': 'der', 'mime': 'application/pkix-cert', 'has_key': False, 'password': False,
     'label': 'Certificat DER (.der)',
     'usage': 'Certificat seul, binaire. Java (keytool -import), équipements réseau.'},
    {'id': 'cer', 'ext': 'cer', 'mime': 'application/pkix-cert', 'has_key': False, 'password': False,
     'label': 'Certificat CER (.cer)',
     'usage': 'Certificat seul, binaire (DER), extension Windows. Double-clic et import dans le magasin Windows.'},
    {'id': 'p7b', 'ext': 'p7b', 'mime': 'application/pkcs7-mime', 'has_key': False, 'password': False,
     'label': 'Chaîne PKCS#7 (.p7b)',
     'usage': 'Certificat + intermédiaires, sans clé. Import Windows (certmgr, IIS), Tomcat.'},
    {'id': 'pfx', 'ext': 'pfx', 'mime': 'application/x-pkcs12', 'has_key': True, 'password': True,
     'label': 'Archive PKCS#12 (.pfx)',
     'usage': 'Certificat + clé + chaîne, protégée par mot de passe. IIS, Exchange, RDS, Windows, Kemp.'},
    {'id': 'jks', 'ext': 'jks', 'mime': 'application/octet-stream', 'has_key': True, 'password': True,
     'label': 'Keystore Java JKS (.jks)',
     'usage': 'Keystore Java natif : certificat + clé + chaîne, mot de passe (6 caractères min). Tomcat, JBoss, applications Java avant 9.'},
    {'id': 'p12', 'ext': 'p12', 'mime': 'application/x-pkcs12', 'has_key': True, 'password': True,
     'label': 'Archive PKCS#12 (.p12)',
     'usage': 'Même contenu que .pfx, extension Unix/Java. Keystore Java 9+ (type PKCS12), Tomcat, Keycloak, macOS.'},
]
FORMATS_BY_ID = {f['id']: f for f in FORMATS}


def render(fmt, pem_cert, pem_key=None, pem_chain=None, password=None, name=None):
    """Octets du certificat dans le format `fmt` (clé de FORMATS_BY_ID).
    KeyError : format inconnu. LookupError : clé requise mais absente.
    ValueError : matériel PEM inexploitable."""
    spec = FORMATS_BY_ID[fmt]
    if spec['has_key'] and not pem_key:
        raise LookupError('clé privée indisponible pour ce certificat')
    if fmt == 'pem':
        return to_pem(pem_cert)
    if fmt == 'chain':
        return to_chain(pem_cert, pem_chain)
    if fmt == 'fullchain':
        return to_fullchain(pem_cert, pem_chain)
    if fmt == 'key':
        return to_key(pem_key)
    if fmt == 'haproxy':
        return to_haproxy(pem_cert, pem_key, pem_chain)
    if fmt == 'key-encrypted':
        return to_key_encrypted(pem_key, password)
    if fmt == 'key-der':
        return to_key_der(pem_key)
    if fmt == 'certkey':
        return to_certkey(pem_cert, pem_key)
    if fmt in ('der', 'cer'):
        return to_der(pem_cert)
    if fmt == 'p7b':
        return to_p7b(pem_cert, pem_chain)
    if fmt == 'jks':
        return to_jks(pem_cert, pem_key, pem_chain, password, name)
    return to_pfx(pem_cert, pem_key, pem_chain, password, name)


PROTECTED = {f['id'] for f in FORMATS if f['password']}


def build_files(parsed):
    """Formats non protégés du catalogue, générés une fois à l'émission : {id: octets}.
    Les formats protégés (pfx, p12, jks, clé chiffrée) ne sont jamais stockés : ils sont
    produits au téléchargement avec le mot de passe saisi alors, depuis la clé conservée
    dans OpenBao. Un mot de passe perdu ne verrouille donc rien."""
    return {f['id']: render(f['id'], parsed['cert'], parsed['key'], parsed['chain'],
                            None, parsed['fqdn'].replace('*', 'wildcard'))
            for f in FORMATS if f['id'] not in PROTECTED}


def _iso(dt):
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')


def parse_bundle(cert_text, key_text, chain_text=None, key_password=None):
    """Valide et normalise un certificat wildcard fourni en PEM : certificat(s)
    + clé privée (+ intermédiaires, ensemble ou dans `chain_text`). Le leaf est
    celui dont la clé publique correspond à la clé privée ; la chaîne est
    réordonnée du leaf vers la racine. Tout ce qui n'appartient pas à la chaîne,
    une clé chiffrée sans son mot de passe (ou avec un mauvais), un certificat expiré ou sans SAN wildcard lève ValueError.
    Renvoie les champs à stocker : cert (leaf), chain (intermédiaires), key
    (PKCS#8) et les métadonnées lues dans le certificat — jamais celles du client."""
    unique = {}
    for c in _load_all_certs(cert_text) + _load_all_certs(chain_text):
        unique.setdefault(c.fingerprint(hashes.SHA256()), c)
    certs = list(unique.values())
    if not certs:
        raise ValueError('aucun certificat PEM valide')
    key = _load_key(key_text, key_password)
    spki = serialization.PublicFormat.SubjectPublicKeyInfo
    der = serialization.Encoding.DER
    pub = key.public_key().public_bytes(der, spki)
    leaf = next((c for c in certs if c.public_key().public_bytes(der, spki) == pub), None)
    if leaf is None:
        raise ValueError('la clé privée ne correspond à aucun des certificats fournis')

    rest = [c for c in certs if c is not leaf]
    chain, cur = [], leaf
    while cur.subject != cur.issuer:
        nxt = next((c for c in rest if c.subject == cur.issuer), None)
        if nxt is None:
            break
        rest.remove(nxt)
        chain.append(nxt)
        cur = nxt
    if rest:
        raise ValueError('certificat étranger à la chaîne : ' + ', '.join(c.subject.rfc4514_string() for c in rest))

    try:
        sans = x509.load_pem_x509_certificate(_pem(leaf)).extensions.get_extension_for_class(
            x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        sans = []
    wild = [n for n in sans if n.startswith('*.')]
    if not wild:
        raise ValueError('certificat non wildcard : aucun SAN de la forme *.domaine')
    now = datetime.datetime.now(datetime.timezone.utc)
    if leaf.not_valid_after_utc < now:
        raise ValueError('certificat expiré le ' + _iso(leaf.not_valid_after_utc))
    return {
        'cert': _pem(leaf).decode(),
        'chain': b''.join(_pem(c) for c in chain).decode(),
        'key': key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()).decode(),
        'fqdn': wild[0],
        'sans': sans,
        'subject': leaf.subject.rfc4514_string(),
        'issuer': leaf.issuer.rfc4514_string(),
        'issued_at': _iso(leaf.not_valid_before_utc),
        'expires_at': _iso(leaf.not_valid_after_utc),
        'serial_number': '%x' % leaf.serial_number,
        'sha256': leaf.fingerprint(hashes.SHA256()).hex(),
        'chain_length': len(chain),
    }
