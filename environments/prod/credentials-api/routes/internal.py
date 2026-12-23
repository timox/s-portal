#!/usr/bin/env python3
"""Route interne : import .rdp depuis l'intranet-proxy vers Guacamole.

L'intranet-proxy (openresty + lua) intercepte les reponses contenant un
fichier .rdp (via header_filter_by_lua / body_filter_by_lua) et relaie le
contenu vers cet endpoint pour inventaire automatique dans Guacamole.

Flux :
  intranet-proxy (Lua) -> POST /api/internal/rdp-import
      body JSON { rdp_content, source_uri, triggered_by }
      header X-Intranet-Proxy-Secret (auth partagee)
  -> parsing du RDP
  -> upsert de la connexion Guacamole dans le groupe "intranet-rdp"

Ne touche que la base Guacamole "local" (la VM core). Les bases satellites
ont leur propre proxy le cas echeant.
"""

import hmac
import logging

from flask import Blueprint, request, jsonify

from config import INTRANET_PROXY_SHARED_SECRET, INTRANET_RDP_GROUP_NAME
from db import get_guacamole_connection

logger = logging.getLogger(__name__)

internal_bp = Blueprint('internal', __name__)


_RDP_LINE_RE = __import__('re').compile(r'^([^:]+):([sib]):(.*)$')


def _parse_rdp_content(content):
    """Parse un contenu .rdp (format key:type:value, type in {s,i,b}).

    Retourne un dict {key_lower -> value_str}. Les valeurs 's' peuvent
    contenir des ':' (ex: 'tsv://MS Terminal Services Plugin.1.EXAMPLE',
    'full address:s:srv:3390'), d'ou le split strict sur les 3 premiers
    composants via regex. Lignes signature*/vides/commentaires ignorees.
    """
    params = {}
    if not content:
        return params
    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        # Bloc signature en fin de fichier (base64 pur) : on ignore
        lowered = line.lower()
        if lowered.startswith('signature') or lowered.startswith('signscope'):
            continue
        m = _RDP_LINE_RE.match(line)
        if not m:
            continue
        key = m.group(1).strip().lower()
        # m.group(2) = type (s/i/b) — non utilise ici mais valide la ligne
        value = m.group(3).strip()
        if key and value != '':
            params[key] = value
    return params


def _derive_connection_name_from_uri(source_uri, fallback_name=None):
    """Derive un nom de connexion lisible depuis le chemin URI.
    Ex: /home/partage/Service%20d%C3%A9centralis%C3%A9 -> 'Service décentralisé'

    Si l'URI ne produit rien d'exploitable, retombe sur `fallback_name`
    (typiquement `remoteapplicationname` du .rdp), puis sur 'intranet-rdp'.
    """
    from urllib.parse import unquote, urlparse

    def _clean(candidate):
        if not candidate:
            return None
        cleaned = unquote(candidate)
        if cleaned.lower().endswith('.rdp'):
            cleaned = cleaned[:-4]
        cleaned = cleaned.strip()
        return cleaned or None

    if source_uri:
        try:
            path = urlparse(source_uri).path or source_uri
        except Exception:
            path = source_uri
        segments = [s for s in path.split('/') if s]
        if segments:
            name = _clean(segments[-1])
            if name:
                return name

    fallback = _clean(fallback_name)
    if fallback:
        return fallback
    return 'intranet-rdp'


def _map_intranet_rdp_to_guac(rdp_params):
    """Convertit les parametres .rdp de l'intranet en parametres Guacamole.
    Pas de credentials injectes : les utilisateurs renseigneront leur mdp
    au lancement via le mecanisme standard Guacamole.

    Couvre : host/port, RD Gateway, RemoteApp (remoteapplicationmode),
    redirections (drive/printers/clipboard/audio), confort visuel
    (wallpaper/themes/animations) et niveau d'authentification (NLA).
    """
    guac = {}

    # --- Host / Port ---------------------------------------------------------
    full_addr = rdp_params.get('full address', '')
    if full_addr:
        if ':' in full_addr:
            host, _, port = full_addr.partition(':')
            guac['hostname'] = host
            if port:
                guac['port'] = port
        else:
            guac['hostname'] = full_addr
    guac.setdefault('port', rdp_params.get('server port', '3389'))

    # --- Username / domaine (optionnels, pas de mot de passe) ---------------
    if rdp_params.get('username'):
        guac['username'] = rdp_params['username']
    if rdp_params.get('domain'):
        guac['domain'] = rdp_params['domain']

    # --- RD Gateway ----------------------------------------------------------
    gw_host = rdp_params.get('gatewayhostname', '')
    gw_usage = rdp_params.get('gatewayusagemethod', '')
    # Valeurs Microsoft:
    #   0 = dont use, 1 = use, 2 = use (default), 3 = use for non-intranet,
    #   4 = use directly
    if gw_host and gw_usage in ('1', '2', '4'):
        guac['gateway-hostname'] = gw_host
        gw_user = rdp_params.get('gatewayusername', '')
        if gw_user:
            guac['gateway-username'] = gw_user
        gw_domain = rdp_params.get('gatewaydomain', '')
        if gw_domain:
            guac['gateway-domain'] = gw_domain

    # --- RemoteApp (RDS) -----------------------------------------------------
    # Le bloc remote-app n'est active QUE si remoteapplicationmode=1 et qu'un
    # programme est specifie. Guacamole attend la forme '||program' (on
    # preserve tel quel, pas de strip des pipes).
    remote_app_mode = rdp_params.get('remoteapplicationmode') == '1'
    remote_app_prog = rdp_params.get('remoteapplicationprogram', '')
    if remote_app_mode and remote_app_prog:
        guac['remote-app'] = remote_app_prog
        if rdp_params.get('remoteapplicationcmdline'):
            guac['remote-app-args'] = rdp_params['remoteapplicationcmdline']
        # Dossier de travail (optionnel)
        if rdp_params.get('remoteapplicationdir'):
            guac['remote-app-dir'] = rdp_params['remoteapplicationdir']

    # --- Broker / LB hints ---------------------------------------------------
    if rdp_params.get('loadbalanceinfo'):
        guac['load-balance-info'] = rdp_params['loadbalanceinfo']
    if rdp_params.get('workspace id'):
        # Preconnection blob : hint pour le broker RDS
        guac['preconnection-blob'] = rdp_params['workspace id']

    # --- Rendu / couleurs ----------------------------------------------------
    bpp = rdp_params.get('session bpp')
    if bpp in ('8', '16', '24', '32'):
        guac['color-depth'] = bpp

    # --- Redirections --------------------------------------------------------
    # redirectclipboard : Guacamole raisonne a l'inverse (disable-copy /
    # disable-paste). Quand le .rdp demande explicitement de desactiver
    # (= 0), on pose les deux flags. Quand il demande d'activer (= 1),
    # on les laisse a defaut (= actives, comportement standard Guacamole).
    clipboard = rdp_params.get('redirectclipboard')
    if clipboard == '0':
        guac['disable-copy'] = 'true'
        guac['disable-paste'] = 'true'

    if rdp_params.get('redirectprinters') == '1':
        guac['enable-printing'] = 'true'
    if rdp_params.get('redirectdrives') == '1':
        guac['enable-drive'] = 'true'
        guac['drive-name'] = 'Partage'
        guac['drive-path'] = '/drive/${GUAC_USERNAME}'
        guac['create-drive-path'] = 'true'

    # audiomode Microsoft : 0 = play on local, 1 = play on remote,
    # 2 = do not play. Guacamole mappe via enable-audio / audio-quality,
    # mais 'do not play' se traduit simplement par enable-audio=false.
    if rdp_params.get('audiomode') == '2':
        guac['enable-audio'] = 'false'

    # --- Confort visuel (suit les flags du .rdp) ----------------------------
    # Dans un .rdp 'disable X:i:1' signifie "oui, desactive X" donc cote
    # Guacamole on passe enable-X = false.
    if rdp_params.get('disable wallpaper') == '1':
        guac['enable-wallpaper'] = 'false'
    if rdp_params.get('disable themes') == '1':
        guac['enable-theming'] = 'false'
    if rdp_params.get('disable menu anims') == '1':
        guac['enable-menu-animations'] = 'false'
    if rdp_params.get('disable full window drag') == '1':
        guac['enable-full-window-drag'] = 'false'
    if rdp_params.get('disable cursor setting') == '1':
        guac['enable-desktop-composition'] = 'false'
    if rdp_params.get('allow font smoothing') == '1':
        guac['enable-font-smoothing'] = 'true'
    if rdp_params.get('allow desktop composition') == '1':
        guac['enable-desktop-composition'] = 'true'

    # --- Authentification (authentication level) ----------------------------
    # 0 = if server auth fails, connect; 1 = don't connect if fails;
    # 2 = no warnings, just connect. NLA est requis par defaut pour les RDS
    # Gateway modernes. On positionne 'nla' si auth niveau >= 1, sinon 'any'.
    auth_level = rdp_params.get('authentication level', '')
    if auth_level in ('1', '2'):
        guac['security'] = 'nla'
    else:
        guac.setdefault('security', 'any')

    # --- Confort standard ---------------------------------------------------
    guac.setdefault('cert-tofu', 'true')
    guac.setdefault('ignore-cert', 'true')
    guac.setdefault('server-layout', 'fr-fr-azerty')
    guac.setdefault('timezone', 'Europe/Paris')
    guac.setdefault('enable-font-smoothing', 'true')

    return guac


def _find_or_create_intranet_rdp_group(cur):
    """Trouve (ou cree) le groupe partage 'intranet-rdp' sous ROOT."""
    cur.execute("""
        SELECT connection_group_id FROM guacamole_connection_group
        WHERE connection_group_name = %s AND parent_id IS NULL
        LIMIT 1
    """, (INTRANET_RDP_GROUP_NAME,))
    row = cur.fetchone()
    if row:
        return row['connection_group_id']

    cur.execute("""
        INSERT INTO guacamole_connection_group (connection_group_name, type, parent_id)
        VALUES (%s, 'ORGANIZATIONAL', NULL)
        RETURNING connection_group_id
    """, (INTRANET_RDP_GROUP_NAME,))
    group_id = cur.fetchone()['connection_group_id']
    logger.info(f"Groupe Guacamole partage '{INTRANET_RDP_GROUP_NAME}' cree (group_id={group_id})")
    return group_id


@internal_bp.route('/api/applications/guacamole-web/connections/actions/import', methods=['POST'])
def intranet_rdp_import():
    """Endpoint interne appele par intranet-proxy (Lua) quand une reponse .rdp
    traverse le proxy. Auth via header X-Intranet-Proxy-Secret (shared secret).

    Body JSON :
        {
          "rdp_content":  <str>,       # contenu brut du .rdp
          "source_uri":   <str>,       # URI qui a produit ce .rdp
          "triggered_by": <str>        # X-Forwarded-User cote proxy (optionnel)
        }

    Effet : upsert d'une connexion Guacamole dans le groupe partage
    'intranet-rdp' (base 'local' uniquement). Le name est derive du dernier
    segment d'URI.
    """
    # Auth shared-secret
    provided = request.headers.get('X-Intranet-Proxy-Secret', '')
    if not INTRANET_PROXY_SHARED_SECRET:
        logger.error("rdp-import: INTRANET_PROXY_SHARED_SECRET non configure cote credentials-api")
        return jsonify({'error': 'Non configure'}), 503
    # Comparaison constant-time
    if not hmac.compare_digest(provided, INTRANET_PROXY_SHARED_SECRET):
        logger.warning(f"rdp-import: secret invalide depuis {request.remote_addr}")
        return jsonify({'error': 'Non autorise'}), 403

    payload = request.get_json(silent=True) or {}
    rdp_content = payload.get('rdp_content') or ''
    source_uri = payload.get('source_uri') or ''
    triggered_by = payload.get('triggered_by') or '-'

    if not rdp_content:
        return jsonify({'error': 'rdp_content manquant'}), 400

    rdp_params = _parse_rdp_content(rdp_content)
    if not rdp_params.get('full address'):
        logger.info(f"rdp-import: pas de 'full address' dans le RDP (uri={source_uri}) - skip")
        return jsonify({'action': 'skipped', 'reason': 'no_full_address'}), 200

    guac_params = _map_intranet_rdp_to_guac(rdp_params)
    # Fallback pour le nom : remoteapplicationname (RDS RemoteApp) si l'URI
    # ne produit rien d'exploitable (ex: .rdp genere dynamiquement sans nom
    # dans le chemin).
    connection_name = _derive_connection_name_from_uri(
        source_uri,
        fallback_name=rdp_params.get('remoteapplicationname'),
    )

    logger.info(
        f"rdp-import: traitement connexion '{connection_name}' "
        f"host={guac_params.get('hostname','?')} gateway={guac_params.get('gateway-hostname','-')} "
        f"triggered_by={triggered_by} source_uri={source_uri}"
    )

    conn = None
    cur = None
    try:
        # Uniquement l'instance Guacamole locale : les satellites ont leur propre
        # source. Tables guacamole_* -> connexion GUACAMOLE (jamais base portail).
        conn = get_guacamole_connection()
        cur = conn.cursor()

        group_id = _find_or_create_intranet_rdp_group(cur)

        # Deduplication sur (connection_name, parent_id)
        cur.execute("""
            SELECT connection_id FROM guacamole_connection
            WHERE connection_name = %s AND parent_id = %s
            LIMIT 1
        """, (connection_name, group_id))
        row = cur.fetchone()

        if row:
            connection_id = row['connection_id']
            # Update params existants (upsert via ON CONFLICT)
            for pname, pvalue in guac_params.items():
                cur.execute("""
                    INSERT INTO guacamole_connection_parameter
                        (connection_id, parameter_name, parameter_value)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (connection_id, parameter_name)
                    DO UPDATE SET parameter_value = EXCLUDED.parameter_value
                """, (connection_id, pname, pvalue))
            conn.commit()
            logger.info(f"rdp-import: connexion MAJ '{connection_name}' (id={connection_id}, group={group_id})")
            return jsonify({
                'action': 'updated',
                'connection_id': connection_id,
                'connection_name': connection_name,
                'group': INTRANET_RDP_GROUP_NAME,
            })

        # Creation
        cur.execute("""
            INSERT INTO guacamole_connection (connection_name, protocol, parent_id)
            VALUES (%s, 'rdp', %s)
            RETURNING connection_id
        """, (connection_name, group_id))
        connection_id = cur.fetchone()['connection_id']

        for pname, pvalue in guac_params.items():
            cur.execute("""
                INSERT INTO guacamole_connection_parameter
                    (connection_id, parameter_name, parameter_value)
                VALUES (%s, %s, %s)
            """, (connection_id, pname, pvalue))

        conn.commit()
        logger.info(f"rdp-import: connexion CREEE '{connection_name}' (id={connection_id}, group={group_id})")
        return jsonify({
            'action': 'created',
            'connection_id': connection_id,
            'connection_name': connection_name,
            'group': INTRANET_RDP_GROUP_NAME,
        })

    except Exception:
        if conn:
            conn.rollback()
        logger.exception("rdp-import: erreur lors de l'import")
        return jsonify({'error': 'Erreur interne'}), 500
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
