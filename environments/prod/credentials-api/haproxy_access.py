#!/usr/bin/env python3
"""Accès réel d'une URL selon le haproxy.cfg RENDU.

Le portail ne redit pas les règles d'accès : il lit la configuration que HAProxy
applique (montée en lecture seule, HAPROXY_CFG_PATH) et en évalue les conditions
pour une URL et un ensemble de groupes. Ce que la vue « Vision réelle » affiche
est donc ce que fait le proxy, pas ce que l'inventaire en dit.

Périmètre de l'évaluation, frontend `ft_https` seul :
  - `http-request lua.auth-request ... if <cond>` : l'authentification du portail
    est-elle faite pour cette URL ? Sinon l'application décide (OIDC natif).
  - les refus 403 : `http-request deny` (sans statut ou `deny_status 403`) et
    `http-request return status 403`, évalués dans l'ordre.

Logique à trois valeurs : True, False, None (non évaluable). Un critère que ce
module ne sait pas lire rend None, et la règle en cause est remontée telle
quelle : on ne devine jamais une décision d'accès.

Hypothèse assumée, celle d'une tuile ouverte par un GET simple : une variable
`txn.*` autre que `auth_response_successful` n'est pas posée (sémantique HAProxy
d'une variable absente : faux). `auth_response_successful` vaut « authentification
faite », l'utilisateur évalué étant authentifié.
"""
import re
from urllib.parse import urlsplit

_GROUPS_FETCH = 'var(req.auth_response_header.x_auth_request_groups)'
_AUTH_FETCH = 'var(txn.auth_response_successful)'
# Motif rendu par la macro exact_group_acls de haproxy.cfg.j2.
_EXACT_GROUP_RE = re.compile(
    r'^\(\^\|,\)\[\[:space:\]\]\*(?P<g>.+?)\[\[:space:\]\]\*\(,\|\$\)$')


def _section(cfg, name):
    m = re.search(r'^frontend\s+%s\b(.*?)(?=^(?:frontend|backend|listen|defaults|global)\s|\Z)'
                  % re.escape(name), cfg, re.M | re.S)
    return m.group(1) if m else ''


def _tokens(cond):
    """Découpe une condition en termes, `{ ... }` compris comme un seul terme."""
    out, i = [], 0
    cond = cond.strip()
    while i < len(cond):
        if cond[i].isspace():
            i += 1
            continue
        neg = False
        if cond[i] == '!':
            neg = True
            i += 1
            while i < len(cond) and cond[i].isspace():
                i += 1
        if i < len(cond) and cond[i] == '{':
            j = cond.find('}', i)
            if j < 0:
                return None
            out.append((neg, 'inline', cond[i + 1:j].strip()))
            i = j + 1
        else:
            j = i
            while j < len(cond) and not cond[j].isspace():
                j += 1
            word = cond[i:j]
            if word in ('||', 'or', 'OR'):
                return None  # OU entre termes : non évalué ici
            out.append((neg, 'acl', word))
            i = j
    return out


def _posix(regex):
    return regex.replace('[[:space:]]', r'\s')


def group_of_pattern(pattern):
    """Nom de groupe d'un motif exact_group_acls, sinon None."""
    m = _EXACT_GROUP_RE.match(pattern)
    return m.group('g').replace('\\', '') if m else None


class HaproxyAccess:
    """Règles d'accès lues dans un haproxy.cfg rendu."""

    def __init__(self, cfg):
        front = _section(cfg, 'ft_https')
        self.acls = {}
        self.auth_cond = None
        self.deny_rules = []
        for raw in front.splitlines():
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            m = re.match(r'^acl\s+(\S+)\s+(.+)$', line)
            if m:
                self.acls.setdefault(m.group(1), []).append(m.group(2).strip())
                continue
            m = re.match(r'^http-request\s+lua\.auth-request\s.*?\sif\s+(.+)$', line)
            if m:
                self.auth_cond = m.group(1)
                continue
            if re.match(r'^http-request\s+deny(\s|$)', line):
                st = re.search(r'\sdeny_status\s+(\d+)', line)
                if st and st.group(1) != '403':
                    continue
                if ' if ' in line:
                    self.deny_rules.append((line, line.rsplit(' if ', 1)[1]))
                continue
            if re.match(r'^http-request\s+return\s+status\s+403\s', line) and ' if ' in line:
                self.deny_rules.append((line, line.rsplit(' if ', 1)[1]))
        self.hosts = set()
        for crits in self.acls.values():
            for c in crits:
                m = re.match(r'^hdr\(host\)\s+(?:-i\s+)?(.+)$', c)
                if m:
                    self.hosts.update(h.lower() for h in m.group(1).split())

    @classmethod
    def from_file(cls, path):
        with open(path, encoding='utf-8') as f:
            return cls(f.read())

    # -- évaluation --------------------------------------------------------
    def _criterion(self, crit, ctx):
        parts = crit.split()
        if not parts:
            return None
        fetch, rest = parts[0], parts[1:]
        icase, match = False, None
        vals = []
        k = 0
        while k < len(rest):
            if rest[k] == '-i':
                icase = True
            elif rest[k] == '-m' and k + 1 < len(rest):
                match = rest[k + 1]
                k += 1
            else:
                vals = rest[k:]
                break
            k += 1
        if fetch == 'hdr(host)':
            host = ctx['host']
            return any(host == v.lower() for v in vals) if icase else host in vals
        if fetch.startswith('path'):
            kind = {'path': 'str', 'path_beg': 'beg', 'path_end': 'end',
                    'path_sub': 'sub', 'path_reg': 'reg'}.get(fetch)
            kind = match or kind
            path = ctx['path']
            if icase:
                path = path.lower()
                vals = [v.lower() for v in vals]
            if kind == 'str':
                return path in vals
            if kind == 'beg':
                return any(path.startswith(v) for v in vals)
            if kind == 'end':
                return any(path.endswith(v) for v in vals)
            if kind == 'sub':
                return any(v in path for v in vals)
            if kind == 'reg':
                return any(re.search(_posix(v), path) for v in vals)
            return None
        if fetch == _GROUPS_FETCH:
            header = ','.join(ctx['groups'])
            if match == 'reg':
                return any(re.search(_posix(v), header) for v in vals)
            if match in (None, 'str'):
                return header in vals
            return None
        if fetch == _AUTH_FETCH and match == 'bool':
            return ctx['auth']
        if fetch.startswith('var(txn.') and match == 'bool':
            return False
        return None

    def _acl(self, name, ctx, depth=0):
        crits = self.acls.get(name)
        if crits is None or depth > 5:
            return None
        res = False
        for c in crits:
            v = self._criterion(c, ctx)
            if v is True:
                return True
            if v is None:
                res = None
        return res

    def _cond(self, cond, ctx):
        toks = _tokens(cond)
        if toks is None:
            return None
        res = True
        for neg, kind, val in toks:
            v = self._criterion(val, ctx) if kind == 'inline' else self._acl(val, ctx)
            if v is not None and neg:
                v = not v
            if v is False:
                return False
            if v is None:
                res = None
        return res

    def _authorized_groups(self, cond):
        """Groupes admis par les ACL `!<x>_authorized` / `!<x>_admin` d'une règle."""
        out = []
        for neg, kind, val in (_tokens(cond) or []):
            if not neg or kind != 'acl':
                continue
            for c in self.acls.get(val, []):
                if c.startswith(_GROUPS_FETCH):
                    g = group_of_pattern(c.split()[-1])
                    out.append(g if g else c.split()[-1])
        return out

    def check(self, url, groups):
        """Décision d'accès d'une URL pour ces groupes.

        Retourne {decision, allowedGroups, grantedBy, rule}. decision :
        granted | denied | app_decides | external | unknown."""
        parts = urlsplit(url or '')
        host = (parts.hostname or '').lower()
        path = parts.path or '/'
        groups = list(groups or [])
        out = {'decision': 'unknown', 'allowedGroups': [], 'grantedBy': [], 'rule': None}
        if not host or host not in self.hosts:
            out['decision'] = 'external'
            return out
        base = {'host': host, 'path': path, 'groups': [], 'auth': True}
        auth = self._cond(self.auth_cond, base) if self.auth_cond else None
        if auth is None:
            out['rule'] = 'http-request lua.auth-request ... if %s' % self.auth_cond
            return out
        base['auth'] = auth
        ctx = dict(base, groups=groups)
        allowed, refus = [], None
        for raw, cond in self.deny_rules:
            # Barriere qui s'applique a cette URL : elle refuserait un compte sans groupe.
            gate = self._cond(cond, base)
            v = self._cond(cond, ctx)
            if gate is None or v is None:
                out['rule'] = raw
                return out
            if gate:
                allowed.extend(g for g in self._authorized_groups(cond) if g not in allowed)
            if v and refus is None:
                refus = raw
        if refus:
            out.update(decision='denied', allowedGroups=allowed, rule=refus)
            return out
        out['allowedGroups'] = allowed
        out['grantedBy'] = [g for g in groups if g in allowed]
        out['decision'] = 'granted' if auth else 'app_decides'
        return out
