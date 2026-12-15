#!/usr/bin/env python3
"""Helpers de dossiers Guacamole pour le clonage de templates.

Sous-chemin d'un modele relatif a TEMPLATES, recreation du dossier miroir sous
le dossier de l'utilisateur, et controle qu'un modele ne porte ni identite ni
secret. C'est tout ce que le modele « template -> copie -> lancement » demande.
Le snapshot en couches, le diff, l'empreinte et la reparation ont ete retires.
"""

from guacamole import _grant_group_read_permission


#: Ce qu'un MODELE ne doit jamais porter : l'identite d'une personne et un secret.
#: Un modele decrit le chemin technique vers une cible, pas le compte de celui
#: qui ouvrira la session. Le login et le mot de passe sont poses a la COPIE
#: (choix Kerberos/NTLM) et injectes au lancement.
TEMPLATE_FORBIDDEN_PARAMS = frozenset({
    'username', 'password', 'gateway-username', 'gateway-password',
})


def validate_template_snapshot(snapshot):
    """Parametres interdits portes par un modele, tries. Liste vide = modele sain.

    Le clonage ne les propage deja pas ; on les signale pour qu'un administrateur
    nettoie un modele RDWeb qui porterait encore le compte de service."""
    params = (snapshot.get('parameters') or {})
    return sorted(name for name in params if name in TEMPLATE_FORBIDDEN_PARAMS)


def template_subpath(cur, parent_id, templates_gid):
    """Segments de dossier RELATIFS a TEMPLATES, du haut vers le bas.
    `TEMPLATES/RDWEB/Microsoft Office` -> ['RDWEB', 'Microsoft Office'].
    Liste vide si le parent est TEMPLATES lui-meme, ou si la remontee n'aboutit
    pas a TEMPLATES : on n'aplatit pas au hasard une arborescence etrangere."""
    segs = []
    gid = parent_id
    guard = 0
    while gid is not None and gid != templates_gid and guard < 32:
        cur.execute("""SELECT connection_group_name, parent_id
                       FROM guacamole_connection_group WHERE connection_group_id = %s""", (gid,))
        r = cur.fetchone()
        if not r:
            break
        segs.append(r['connection_group_name'])
        gid = r['parent_id']
        guard += 1
    if gid != templates_gid:
        return []
    segs.reverse()
    return segs


def ensure_subfolders(cur, parent_gid, segs, username):
    """Cree (ou reutilise) la chaine `segs` sous `parent_gid`, accorde la lecture
    a `username` sur chaque niveau, et retourne le gid de la feuille."""
    gid = parent_gid
    for name in segs:
        cur.execute("""SELECT connection_group_id FROM guacamole_connection_group
                       WHERE connection_group_name = %s AND parent_id = %s""", (name, gid))
        r = cur.fetchone()
        if r:
            gid = r['connection_group_id']
        else:
            cur.execute("""INSERT INTO guacamole_connection_group
                               (connection_group_name, parent_id, type)
                           VALUES (%s, %s, 'ORGANIZATIONAL') RETURNING connection_group_id""",
                        (name, gid))
            gid = cur.fetchone()['connection_group_id']
        _grant_group_read_permission(cur, username, gid)
    return gid
