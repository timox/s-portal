"""Tailscale client management functions for pomeguac agent."""

import json
import subprocess
import os


def tailscale_ok():
    """Vérifie si Tailscale est installé et tailscaled tourne."""
    try:
        result = subprocess.run(['which', 'tailscale'], capture_output=True)
        return result.returncode == 0
    except Exception:
        return False


def run_tailscale_cmd(cmd_args, timeout=10):
    """Exécute une commande tailscale. Retourne (rc, stdout, stderr)."""
    try:
        # tailscaled tourne en root, pas besoin de sudo pour les commandes tailscale
        p = subprocess.run(
            ['tailscale'] + list(cmd_args),
            capture_output=True,
            text=True,
            timeout=timeout
        )
        return p.returncode, (p.stdout or '').strip(), (p.stderr or '').strip()
    except subprocess.TimeoutExpired:
        return -1, '', 'Command timed out'
    except Exception as e:
        return -1, '', str(e)


def tailscale_status():
    """Récupère le statut Tailscale en JSON."""
    rc, out, err = run_tailscale_cmd(['status', '--json'])
    if rc != 0:
        return None, err or 'Command failed'
    try:
        return json.loads(out), None
    except json.JSONDecodeError as e:
        return None, f'JSON decode error: {e}'


def tailscale_enroll(auth_key, control_url=None, hostname=None):
    """Enroll Tailscale avec une auth key."""
    args = ['up', '--auth-key=' + auth_key]
    if control_url:
        args.append('--login-server=' + control_url)
    if hostname:
        args.append('--hostname=' + hostname)
    args.append('--accept-dns=false')

    rc, out, err = run_tailscale_cmd(args)
    if rc != 0:
        return None, err or out or 'Enrollment failed'
    return {'enrolled': True, 'output': out}, None


def tailscale_unenroll():
    """Unenroll Tailscale (supprime du VPN)."""
    rc, out, err = run_tailscale_cmd(['logout'])
    if rc != 0:
        return None, err or out or 'Logout failed'
    return {'unenrolled': True, 'output': out}, None


def tailscale_advertise_routes(routes):
    """Configure les routes à advertiser."""
    if not routes:
        routes_str = ''
    else:
        routes_str = ','.join(routes)

    args = ['up', '--advertise-routes=' + routes_str]
    rc, out, err = run_tailscale_cmd(args)
    if rc != 0:
        return None, err or out or 'Route config failed'
    return {'routes': routes, 'output': out}, None


def tailscale_exit_node(enable=False):
    """Configure ce node comme exit node."""
    arg_value = 'true' if enable else 'false'
    args = ['up', '--advertise-exit-node=' + arg_value]

    rc, out, err = run_tailscale_cmd(args)
    if rc != 0:
        return None, err or out or 'Exit node config failed'
    return {'exit_node': enable, 'output': out}, None


def tailscale_service_status():
    """Récupère l'état du service tailscaled."""
    try:
        p = subprocess.run(
            ['systemctl', 'is-active', 'tailscaled'],
            capture_output=True,
            text=True,
            timeout=5
        )
        active = p.returncode == 0
        return {'active': active, 'status': (p.stdout or '').strip()}, None
    except Exception as e:
        return None, str(e)


def tailscale_service_start():
    """Démarre le service tailscaled."""
    try:
        subprocess.run(
            ['systemctl', 'start', 'tailscaled'],
            capture_output=True,
            timeout=10,
            check=True
        )
        return {'started': True}, None
    except subprocess.CalledProcessError as e:
        return None, f'Start failed: {e}'
    except Exception as e:
        return None, str(e)


def tailscale_service_stop():
    """Arrête le service tailscaled."""
    try:
        subprocess.run(
            ['systemctl', 'stop', 'tailscaled'],
            capture_output=True,
            timeout=10,
            check=True
        )
        return {'stopped': True}, None
    except subprocess.CalledProcessError as e:
        return None, f'Stop failed: {e}'
    except Exception as e:
        return None, str(e)


def tailscale_service_restart():
    """Redémarre le service tailscaled."""
    try:
        subprocess.run(
            ['systemctl', 'restart', 'tailscaled'],
            capture_output=True,
            timeout=10,
            check=True
        )
        return {'restarted': True}, None
    except subprocess.CalledProcessError as e:
        return None, f'Restart failed: {e}'
    except Exception as e:
        return None, str(e)
