#!/usr/bin/env python3
"""
setup-portal-apps.py — Expose TOUTES les applications du portail via Keycloak.

Le portail liste ses applications depuis les CLIENTS Keycloak portant l'attribut
`portal.visible=true` (lu par credentials-api `GET /api/keycloak/clients`,
cf. routes/keycloak.py). Source unique : Keycloak (plus de fichier applications.json).

CONVENTION d'attributs client (`portal.*`) :
  portal.visible = "true"          -> apparaît dans la grille
  portal.auth    = oidc | oauth2-proxy | external | none
       oidc          : VRAI client OIDC fonctionnel (flows + secret réels).
       oauth2-proxy  : simple lien, gated par oauth2-proxy (auth au proxy).
       external      : OIDC sur un autre realm/IdP (ex. grafana realm 'oidc').
       none          : simple lien, aucune auth.
  portal.icon / portal.order / portal.groups (CSV)

Une app qui N'EST PAS un vrai client OIDC = "TUILE" : client rendu INERTE pour
qu'on voie dans Keycloak que ce n'est pas un vrai client — public, Standard flow
OFF, 0 redirect URI, pas de secret, Description "TUILE PORTAIL — ...".

`keycloak.py` lit `portal.auth` -> `oidc.enabled = (portal.auth == 'oidc')`.

Idempotent. Auth par variables d'environnement (aucun secret en dur) :
  export KC_URL=https://kc.example.com KC_REALM=portal
  export KC_ADMIN_USER=... KC_ADMIN_PASS=...            # password grant via admin-cli
  # ou : export KC_ADMIN_CLIENT_ID=... KC_ADMIN_CLIENT_SECRET=...   # client_credentials
  python3 setup-portal-apps.py

Groupes = SOURCE DE VÉRITÉ sportal_access_matrix (main.yml). À garder synchro.
NB: créer/configurer des clients exige manage-clients ; assigner view-clients au
service account portal-api exige realm-admin (sinon le faire en UI).
"""
import os
import sys
import requests

KC = os.environ.get("KC_URL", "https://kc.example.com").rstrip("/")
REALM = os.environ.get("KC_REALM", "portal")
T = 15

# Vrais clients OIDC (apps du realm portal). auth=oidc implicite.
OIDC_APPS = {
    "guacamole":     {"icon": "🖥️", "order": "10", "groups": "example-user-guacamole,example-admin-guacamole,example-admin-portail", "baseUrl": "https://guacamole.example.com/guacamole/"},
    "linshare":      {"icon": "📁", "order": "20", "groups": "example-user-linshare,example-admin-linshare,example-admin-portail", "baseUrl": "https://linshare.example.com/"},
    "vaultwarden":   {"icon": "🔐", "order": "30", "groups": "example-user-vaultwarden,example-admin-vaultwarden,example-admin-portail", "baseUrl": "https://vault.example.com/"},
    "headscale":     {"icon": "🌐", "order": "40", "groups": "example-admin-vpn,example-admin-portail", "baseUrl": "https://tailnet.example.com/admin"},
    "sync-in":       {"icon": "🔄", "order": "50", "groups": "example-user-syncin,example-admin-syncin,example-admin-portail", "baseUrl": "https://sync.example.com/"},
    "pingvin-share": {"icon": "🐧", "order": "60", "groups": "example-user-portail,example-admin-portail", "baseUrl": "https://pingvin.example.com/"},
}

# Tuiles : apps qui ne sont PAS de vrais clients OIDC du realm portal -> client inerte.
TILES = {
    "grafana": {"auth": "external", "icon": "📊", "order": "70",
                "groups": "example-user-grafana,example-admin-grafana,example-admin-portail", "baseUrl": "https://grafana.example.com/",
                "desc": "TUILE PORTAIL — Grafana (OIDC realm 'oidc', distant) — PAS un client du realm portal"},
    "mss":     {"auth": "none", "icon": "🛡️", "order": "80",
                "groups": "example-user-mss,example-admin-mss,example-admin-portail", "baseUrl": "https://mss.example.com/",
                "desc": "TUILE PORTAIL — MSS/ANSSI (aucune auth) — lien simple"},
    "openbao": {"auth": "oauth2-proxy", "icon": "🔒", "order": "90",
                "groups": "example-admin-portail", "baseUrl": "https://openbao.example.com/",
                "desc": "TUILE PORTAIL — OpenBao (simple lien, gated oauth2-proxy) — PAS un client OIDC"},
}


def get_token():
    cid = os.environ.get("KC_ADMIN_CLIENT_ID")
    if cid:
        data = {"client_id": cid, "client_secret": os.environ["KC_ADMIN_CLIENT_SECRET"], "grant_type": "client_credentials"}
    else:
        data = {"client_id": "admin-cli", "username": os.environ["KC_ADMIN_USER"],
                "password": os.environ["KC_ADMIN_PASS"], "grant_type": "password"}
    r = requests.post(f"{KC}/realms/{REALM}/protocol/openid-connect/token", data=data, timeout=T)
    r.raise_for_status()
    return r.json()["access_token"]


def main():
    try:
        H = {"Authorization": f"Bearer {get_token()}", "Content-Type": "application/json"}
    except Exception as e:
        sys.exit(f"Auth Keycloak impossible : {e} (KC_ADMIN_* / KC_URL / KC_REALM)")

    def get(cid):
        r = requests.get(f"{KC}/admin/realms/{REALM}/clients", headers=H, params={"clientId": cid}, timeout=T).json()
        return r[0] if r else None

    # Vrais clients OIDC : portal.* + portal.auth=oidc (fusion non destructive)
    for cid, cfg in OIDC_APPS.items():
        c = get(cid)
        if not c:
            print(f"[!] {cid:14} ABSENT (vrai client OIDC introuvable)")
            continue
        a = c.get("attributes") or {}
        a.update({"portal.visible": "true", "portal.auth": "oidc", "portal.icon": cfg["icon"],
                  "portal.order": cfg["order"], "portal.groups": cfg["groups"]})
        c["attributes"] = a
        c["baseUrl"] = cfg["baseUrl"]
        pr = requests.put(f"{KC}/admin/realms/{REALM}/clients/{c['id']}", headers=H, json=c, timeout=T)
        print(f"[{'+' if pr.status_code < 300 else '!'}] oidc  {cid:14} -> {pr.status_code}")

    # Tuiles : créer inerte si absent, puis poser les attributs
    for cid, t in TILES.items():
        c = get(cid)
        if not c:
            rep = {"clientId": cid, "name": cid.capitalize(), "description": t["desc"], "enabled": True,
                   "publicClient": True, "standardFlowEnabled": False, "implicitFlowEnabled": False,
                   "directAccessGrantsEnabled": False, "serviceAccountsEnabled": False,
                   "redirectUris": [], "webOrigins": []}
            requests.post(f"{KC}/admin/realms/{REALM}/clients", headers=H, json=rep, timeout=T)
            c = get(cid)
        a = c.get("attributes") or {}
        a.update({"portal.visible": "true", "portal.auth": t["auth"], "portal.icon": t["icon"],
                  "portal.order": t["order"], "portal.groups": t["groups"]})
        c["attributes"] = a
        c["baseUrl"] = t["baseUrl"]
        c["description"] = t["desc"]
        c["publicClient"] = True
        c["standardFlowEnabled"] = False
        c["redirectUris"] = []
        pr = requests.put(f"{KC}/admin/realms/{REALM}/clients/{c['id']}", headers=H, json=c, timeout=T)
        print(f"[{'+' if pr.status_code < 300 else '!'}] tuile {cid:14} ({t['auth']}) -> {pr.status_code}")


if __name__ == "__main__":
    main()
