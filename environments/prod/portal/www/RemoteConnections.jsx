/* Hero 2 — Connexions bureau à distance (vue admin).
   Compte AD, groupes repliables, lignes de connexion, et une ligne dépliée
   en panneau de configuration avec zone sensible. */
function RemoteConnections(props) {
  const { Badge, StatusDot, Button, IconButton, Menu, Select, Checkbox, Banner, Input, Dialog, Field } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const admin = !!(props && props.admin);
  // Onglets de gestion (#21) : remplacent les anciens boutons (Copie en masse,
  // Dossiers utilisateurs, Synchroniser). Vues admin ≠ user. User = borné à SON
  // dossier. Onglets : connexions | copie | nettoyage | (user) synchroniser.
  const [mgmtTab, setMgmtTab] = React.useState('connexions');
  const [filter, setFilter] = React.useState('all');
  const [expanded, setExpanded] = React.useState(null);
  const [showParams, setShowParams] = React.useState(true);
  const data = props.data;
  const accounts = data.credentialAccounts || [];
  const isRdweb = (c) => /\[RDWeb\]/i.test(c.name || '');

  // Actions réelles via la convention agent (credentials-api).
  // Lancement DIRECT : l'utilisateur ne choisit RIEN — son login portail EST son
  // identité (credential par défaut). Le choix d'un login est réservé à l'ADMIN
  // (copie/config), jamais au lancement. Le serveur résout le défaut ; si le
  // credential n'a pas de mot de passe au coffre, il renvoie une erreur explicite
  // (fail-loudly), plus d'injection silencieuse de vide.
  const launch = (conn) => {
    if (!conn.id) return;
    // Onglet ouvert DANS le geste du clic (sinon popup-blocker), sans noopener
    // (noopener => window.open() renvoie toujours null => impossible de naviguer
    // l'onglet une fois l'URL connue). Meme correctif que AppsHome.jsx (1c8e45bc).
    const onglet = window.open('', '_blank');
    window.PortalAPI.api('/api/sessions', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ connection_id: conn.id }) })
      .then(r => r.json().then(d => ({ ok: r.ok, d })))
      .then(({ ok, d }) => {
        if (ok && d.url) { if (onglet) onglet.location = d.url; else window.open(d.url, '_blank'); }
        else { if (onglet) onglet.close(); alert(d.message || d.error || 'Lancement impossible'); }
      })
      .catch(() => { if (onglet) onglet.close(); alert('Lancement impossible'); });
  };
  const bindCred = (conn, accountId) => {
    if (!conn.id || !conn.source || !accountId) return;
    window.PortalAPI.api(
      '/api/users/me/credentials/bindings/' + conn.source + '/' + conn.id,
      { method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ credential_account_id: Number(accountId) }) })
      .then(r => { if (r.ok) (loadConns(), (window.__reloadPortal || function () {})());
                   else r.json().then(d => alert(d.error || 'Association impossible')).catch(() => alert('Association impossible')); })
      .catch(() => alert('Association impossible (réseau)'));
  };
  // NB: "Dupliquer" RETIRÉ — l'API n'a pas d'endpoint "dupliquer une connexion
  // perso" ; /clone instancie un TEMPLATE avec un credential (login+mdp).
  const delConn = (conn) => {
    if (!conn.id || !confirm('Supprimer la connexion « ' + conn.name + ' » ?')) return;
    window.PortalAPI.api('/api/applications/guacamole-web/connections/' + conn.id, { method: 'DELETE' })
      .then(r => { if (r.ok) (loadConns(), (window.__reloadPortal || function () {})()); else r.json().then(d => alert(d.error || 'Suppression impossible')); })
      .catch(() => alert('Suppression impossible'));
  };
  // (« Synchroniser RDWeb » retiré de cette vue : la transposition RDWeb->Guacamole
  // a sa page dédiée « Synchro RDWeb » — idée distincte du sync per-user.)
  const guacUrl = ((data.apps || []).find(a => /guacamole/i.test(a.name || '')) || {}).url;

  // ── Modale full-params (#15) : édite la CONFIG d'une connexion Guacamole.
  // Le mot de passe n'est PAS ici (il vit dans « Mes identifiants » / OpenBao) ;
  // on édite hostname, port, username stocké, RD Gateway, RemoteApp, lecteur…
  const [editConn, setEditConn] = React.useState(null);
  const [editForm, setEditForm] = React.useState({});
  const [editMeta, setEditMeta] = React.useState(null);   // {protocol, editable, editable_params}
  const [editSaving, setEditSaving] = React.useState(false);
  const [editErr, setEditErr] = React.useState(null);
  const _src = (c) => (c && c.source) ? ('?source=' + encodeURIComponent(c.source)) : '';
  // Allowlist des params ÉDITABLES par protocole (côté front) — l'endpoint
  // serveur update_connection borne DÉJÀ (secrets refusés, non-admin = owner +
  // params cosmétiques seulement). Ici on décide juste quels CHAMPS afficher.
  const EDITABLE_PARAMS = {
    rdp: ['hostname', 'port', 'domain', 'username', 'security', 'ignore-cert', 'disable-auth',
      'server-layout', 'timezone', 'console', 'resize-method', 'enable-wallpaper', 'enable-theming',
      'enable-font-smoothing', 'remote-app', 'remote-app-dir', 'remote-app-args',
      'gateway-hostname', 'gateway-port', 'gateway-domain', 'gateway-username',
      'load-balance-info', 'preconnection-id', 'preconnection-blob',
      'enable-drive', 'drive-name', 'drive-path', 'create-drive-path', 'disable-upload', 'disable-download',
      'auth-package'],
    ssh: ['hostname', 'port', 'username', 'host-key', 'server-alive-interval', 'command', 'terminal-type',
      'color-scheme', 'font-name', 'font-size', 'enable-sftp', 'sftp-root-directory'],
    vnc: ['hostname', 'port', 'color-depth', 'cursor', 'encodings', 'read-only', 'enable-audio'],
  };
  const SECRET_PARAMS = ['password', 'gateway-password'];
  const openEdit = (conn) => {
    setEditConn(conn); setEditForm({}); setEditMeta(null); setEditErr(null);
    // Endpoint EXISTANT get_connection : {name, protocol, parameters (secrets masqués ********)}.
    window.PortalAPI.apiJson('/api/applications/guacamole-web/connections/' + conn.id + _src(conn))
      .then(d => {
        if (!d || d.error) { setEditErr((d && d.error) || 'Chargement impossible'); return; }
        const proto = (d.protocol || '').toLowerCase();
        const present = Object.keys(d.parameters || {}).filter(k => SECRET_PARAMS.indexOf(k) < 0);
        const fields = [...new Set([...(EDITABLE_PARAMS[proto] || []), ...present])];
        const form = {};
        fields.forEach(k => { form[k] = (d.parameters && d.parameters[k] != null) ? d.parameters[k] : ''; });
        setEditForm(form);
        // Le serveur déclare ce que l'appelant peut modifier (edit_scope) : en
        // 'session', les autres champs sont affichés en lecture seule et jamais envoyés.
        const allowed = d.edit_scope === 'all' ? null : new Set(d.editable_params || []);
        setEditMeta({ protocol: proto, editable: true, editable_params: fields, orig: form, allowed });
      })
      .catch(() => setEditErr('Chargement impossible'));
  };
  const setEf = (k, v) => setEditForm(f => ({ ...f, [k]: v }));
  const saveEdit = () => {
    if (!editConn || !editMeta) return;
    // Params éditables non-secrets : valeurs renseignées, plus les champs VIDÉS
    // (valeur d'origine non vide -> '' = paramètre retiré côté serveur, ex. un
    // domaine hérité du modèle). Secrets refusés par update_connection.
    const orig = editMeta.orig || {};
    const payload = {};
    (editMeta.editable_params || []).forEach(k => {
      if (SECRET_PARAMS.indexOf(k) >= 0) return;
      if (editMeta.allowed && !editMeta.allowed.has(k)) return;
      const v = editForm[k];
      if (v === undefined) return;
      if (v !== '' || (orig[k] != null && orig[k] !== '')) payload[k] = v;
    });
    if (!Object.keys(payload).length) { setEditErr('Aucun paramètre à enregistrer.'); return; }
    setEditSaving(true); setEditErr(null);
    window.PortalAPI.api('/api/applications/guacamole-web/connections/' + editConn.id + _src(editConn),
      { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ parameters: payload }) })
      .then(r => r.json().then(b => ({ ok: r.ok, b })))
      .then(({ ok, b }) => {
        setEditSaving(false);
        if (ok) { setEditConn(null); (loadConns(), (window.__reloadPortal || function () {})()); }
        else setEditErr((b && b.error) || 'Enregistrement impossible');
      })
      .catch(() => { setEditSaving(false); setEditErr('Enregistrement impossible'); });
  };
  // Renommage d'une CONNEXION (libellé uniquement — jamais un dossier/groupe).
  // Admin : toute connexion. User : ses propres copies (le backend gate via is_owner).
  const doRename = (conn) => {
    const name = window.prompt('Nouveau nom de la connexion :', conn.name);
    if (name == null) return;
    const n = String(name).trim();
    if (!n || n === conn.name) return;
    window.PortalAPI.api('/api/applications/guacamole-web/connections/' + conn.id + _src(conn),
      { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: n }) })
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, b })))
      .then(({ ok, b }) => { if (!ok) { alert((b && b.error) || 'Renommage impossible.'); return; } (loadConns(), (window.__reloadPortal || function () {})()); })
      .catch(() => alert('Renommage impossible (réseau).'));
  };
  const PARAM_LABELS = {
    hostname: 'Hôte', port: 'Port', domain: 'Domaine', username: 'Identifiant (login stocké)',
    security: 'Sécurité (NLA)', 'ignore-cert': 'Ignorer le certificat', 'disable-auth': 'Désactiver l’auth',
    'server-layout': 'Disposition clavier', timezone: 'Fuseau horaire', console: 'Console admin',
    'resize-method': 'Redimensionnement', 'auth-package': 'Paquet d’auth (NLA)',
    'remote-app': 'RemoteApp — programme', 'remote-app-dir': 'RemoteApp — dossier', 'remote-app-args': 'RemoteApp — arguments',
    'gateway-hostname': 'RD Gateway — hôte', 'gateway-port': 'RD Gateway — port', 'gateway-domain': 'RD Gateway — domaine',
    'gateway-username': 'RD Gateway — login', 'load-balance-info': 'Broker — loadbalanceinfo',
    'preconnection-id': 'Preconnection ID', 'preconnection-blob': 'Preconnection blob',
    'enable-drive': 'Lecteur activé', 'drive-name': 'Lecteur — nom', 'drive-path': 'Lecteur — chemin',
    'create-drive-path': 'Créer le chemin du lecteur', 'disable-upload': 'Interdire l’upload', 'disable-download': 'Interdire le download',
    'host-key': 'Clé d’hôte', 'server-alive-interval': 'Keepalive (s)', command: 'Commande', 'terminal-type': 'Type de terminal',
    'color-scheme': 'Couleurs', 'font-name': 'Police', 'font-size': 'Taille police', 'enable-sftp': 'SFTP activé',
    'sftp-root-directory': 'SFTP — racine', 'color-depth': 'Profondeur couleur', cursor: 'Curseur local', encodings: 'Encodages',
    'read-only': 'Lecture seule', 'enable-audio': 'Audio', 'enable-wallpaper': 'Papier peint', 'enable-theming': 'Thème',
    'enable-font-smoothing': 'Lissage police',
  };
  const BOOL_PARAMS = new Set(['ignore-cert', 'disable-auth', 'console', 'enable-wallpaper', 'enable-theming',
    'enable-font-smoothing', 'enable-drive', 'create-drive-path', 'disable-upload', 'disable-download', 'enable-sftp',
    'read-only', 'enable-audio']);
  const SELECT_OPTS = { security: ['', 'any', 'nla', 'nla-ext', 'tls', 'rdp', 'vmconnect'],
    'auth-package': ['', 'ntlm', 'kerberos', 'negotiate'], 'resize-method': ['', 'display-update', 'reconnect'],
    cursor: ['', 'local', 'remote'] };
  const paramSection = (k) =>
    (k.indexOf('gateway-') === 0 || k === 'load-balance-info' || k.indexOf('preconnection-') === 0) ? 'RD Gateway / Broker'
      : k.indexOf('remote-app') === 0 ? 'RemoteApp (RAIL)'
      : (k.indexOf('drive') >= 0 || k === 'disable-upload' || k === 'disable-download') ? 'Lecteur / transfert'
      : (k.indexOf('sftp') >= 0 || k === 'command' || k === 'terminal-type' || k === 'host-key'
         || k.indexOf('color') === 0 || k.indexOf('font') === 0 || k === 'server-alive-interval') ? 'Terminal (SSH)'
      : 'Connexion / session';
  const editField = (k) => {
    const label = PARAM_LABELS[k] || k;
    const val = editForm[k] || '';
    // Champ hors du périmètre déclaré par le serveur : affiché, non modifiable.
    if (editMeta && editMeta.allowed && !editMeta.allowed.has(k)) return (
      <Field key={k} label={label} hint="Réservé aux administrateurs.">
        <Input mono value={val} disabled readOnly />
      </Field>);
    // Login session / gateway : liste déroulante des identifiants ENREGISTRÉS.
    // MÊME mécanisme pour l'admin ET l'utilisateur : chacun choisit parmi SES
    // comptes du coffre (page Identifiants). Un user avec plusieurs comptes peut
    // donc sélectionner celui à utiliser. Le serveur borne au propriétaire et à
    // ses logins enregistrés ; le mot de passe reste celui du credential lié.
    if (k === 'username' || k === 'gateway-username') {
      const logins = [...new Set((accounts || []).map(a => a.login).filter(Boolean))];
      const opts = [...new Set([val, ...logins].filter(Boolean))];
      const hint = admin
        ? 'Choisi parmi les identifiants enregistrés.'
        : (logins.length
            ? 'Un des comptes enregistrés (page Identifiants).'
            : 'Aucun compte enregistré — ajoutez-en un dans « Identifiants ».');
      return (
        <Field key={k} label={label} hint={hint}>
          <Select value={val} onChange={e => setEf(k, e.target.value)}>
            <option value="">(vide)</option>
            {opts.map(l => <option key={l} value={l}>{l}{logins.indexOf(l) < 0 ? ' (actuel)' : ''}</option>)}
          </Select>
        </Field>);
    }
    if (SELECT_OPTS[k]) return (
      <Field key={k} label={label}>
        <Select value={val} onChange={e => setEf(k, e.target.value)}>
          {SELECT_OPTS[k].map(o => <option key={o} value={o}>{o || '(défaut)'}</option>)}
        </Select>
      </Field>);
    if (BOOL_PARAMS.has(k)) return (
      <Field key={k} label={label}>
        <Select value={val} onChange={e => setEf(k, e.target.value)}>
          <option value="">(défaut)</option>
          <option value="true">Oui</option>
          <option value="false">Non</option>
        </Select>
      </Field>);
    return (
      <Field key={k} label={label}>
        <Input mono value={val} onChange={e => setEf(k, e.target.value)} />
      </Field>);
  };

  // Vue ADMIN : TOUTES les connexions (relais -> /api/admin/connections), groupées
  // par dossier réel. La vue utilisateur reste sur data.connections (les siennes).
  const [adminConns, setAdminConns] = React.useState(null);
  const [expandedDirs, setExpandedDirs] = React.useState(() => new Set()); // dossiers dépliés (Set vide = TOUT REPLIÉ par défaut)
  const toggleDir = (path) => setExpandedDirs(s => { const n = new Set(s); n.has(path) ? n.delete(path) : n.add(path); return n; });
  const [recState, setRecState] = React.useState({}); // {connId: bool} enregistrement actif
  // loadConns = rechargement de la liste des connexions (rappelable après une
  // mutation : suppression, édition, copie… -> la vue se rafraîchit sans reload
  // global). AVANT : le fetch était dans un useEffect non rappelable, donc après
  // une suppression la ligne restait tant qu'on ne rechargeait pas la page.
  const loadConns = React.useCallback(() => {
    // MÊME appel pour admin ET user : /connections s'auto-scope par rôle.
    // ADMIN : {sources:[{source,folders,connections}]}. USER : {connections[],
    // folders[]} (chaque item porte son `source`). On aplatit les deux formes en
    // listes (folders, conns) et on reconstruit le chemin identiquement (fmap/pathOf)
    // — plus de mécanisme divergent (ex-/connections/mine). L'arbo user = arbo admin.
    window.PortalAPI.apiJson('/api/applications/guacamole-web/connections')
      .then(d => {
        const folders = d.sources
          ? d.sources.reduce((a, s) => a.concat((s.folders || []).map(f => ({ ...f, source: f.source || s.source }))), [])
          : (d.folders || []);
        const conns = d.sources
          ? d.sources.reduce((a, s) => a.concat((s.connections || []).map(c => ({ ...c, source: c.source || s.source }))), [])
          : (d.connections || []);
        const fmap = {};
        folders.forEach(f => { fmap[f.source + ':' + f.connection_group_id] = { name: f.connection_group_name, parent: f.parent_id }; });
        const pathOf = (source, pid) => {
          const parts = []; let cur = pid, guard = 0;
          while (cur != null && fmap[source + ':' + cur] && guard++ < 25) {
            const node = fmap[source + ':' + cur]; parts.unshift(node.name); cur = node.parent;
          }
          return parts.length ? parts.join(' / ') : 'Racine';
        };
        setAdminConns(conns.map(co => ({
          id: co.connection_id, name: co.connection_name, proto: (co.protocol || '').toUpperCase(),
          status: co.bound_credential ? (co.bound_credential.is_valid ? 'ready' : 'expired') : 'ready',
          source: co.source,
          folder: pathOf(co.source, co.parent_id),
          cred: (co.bound_credential && co.bound_credential.label) || null,
          meta: (co.bound_credential && co.bound_credential.ad_login) || null,
          users_read: co.users_read || [], is_template: co.is_template, published: !!co.published,
          active_sessions: co.active_sessions || [], auth_mode: co.auth_mode || 'kerberos',
          params: { username: co.login_value, hostname: co.hostname, has_gateway: !!co.has_gateway },
        })));
      })
      .catch(() => setAdminConns([]));
  }, [admin]);
  React.useEffect(() => { loadConns(); }, [loadConns]);

  // Enregistrement de session (audit) par connexion — ADMIN. GET l'état à
  // l'ouverture du panneau ; POST au toggle. enabled:false supprime TOUS les
  // params d'enregistrement => les nouvelles sessions ne sont plus enregistrées.
  const recPath = (conn) => '/api/applications/guacamole-web/connections/' + conn.id + '/recording' + (conn.source ? '?source=' + conn.source : '');
  const loadRec = (conn) => {
    if (!admin || !conn.id) return;
    window.PortalAPI.apiJson(recPath(conn))
      .then(r => setRecState(s => ({ ...s, [conn.id]: !!r.enabled })))
      .catch(() => {});
  };
  const toggleRec = (conn, enabled) => {
    if (!conn.id) return;
    setRecState(s => ({ ...s, [conn.id]: enabled }));
    window.PortalAPI.api(recPath(conn),
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: enabled }) })
      .then(r => r.json())
      .then(d => { if (d && d.error) { alert(d.error); loadRec(conn); } })
      .catch(() => { alert('Action enregistrement impossible'); loadRec(conn); });
  };
  // ADMIN : bascule du mode d'auth RDP (kerberos nla+UPN | ntlm rdp+login nu).
  const [authBusy, setAuthBusy] = React.useState(null);
  const setAuthMode = (conn, mode) => {
    if (!conn.id || authBusy) return;
    setAuthBusy(conn.id);
    const q = conn.source ? ('?source=' + encodeURIComponent(conn.source)) : '';
    window.PortalAPI.api('/api/applications/guacamole-web/connections/' + conn.id + '/auth-mode' + q,
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mode: mode }) })
      .then(r => r.json().catch(() => ({})).then(d => ({ ok: r.ok, d })))
      .then(({ ok, d }) => {
        setAuthBusy(null);
        if (!ok) { alert((d && d.error) || 'Bascule impossible'); return; }
        setAdminConns(cs => (cs || []).map(x => x.id === conn.id ? { ...x, auth_mode: mode } : x));
      })
      .catch(() => { setAuthBusy(null); alert('Bascule auth impossible (réseau)'); });
  };
  const expand = (conn, isOpen) => {
    setExpanded(isOpen ? null : conn.name);
    if (!isOpen && admin) { loadRec(conn); }
  };

  // ADMIN : copier une connexion-TEMPLATE vers un utilisateur (clone -> dossier
  // de la cible, accordé + possédé par elle ; login/mdp fournis par l'admin).
  const [cloneTpl, setCloneTpl] = React.useState(null);
  const [clU, setClU] = React.useState('');
  const [clName, setClName] = React.useState('');
  const [clAuth, setClAuth] = React.useState('ntlm');       // protocole choisi, NTLM par defaut
  const [clPreview, setClPreview] = React.useState(null);    // {parameters} | {error} | null(chargement)
  const [clBusy, setClBusy] = React.useState(false);
  // USER (non-admin) : catalogue des MODELES clonables (endpoint ouvert a tout
  // user Guacamole). Un non-admin ne voit pas les templates dans son arbre (borne
  // a son dossier) -> sans ce catalogue il ne pourrait « se faire » aucune
  // connexion. L'admin, lui, copie depuis l'arbre (menu contextuel) et n'en a pas
  // besoin ici. null=non charge, []=charge vide.
  const [userTpls, setUserTpls] = React.useState(null);
  React.useEffect(() => {
    if (admin) return;                       // l'admin passe par l'arbre
    window.PortalAPI.apiJson('/api/applications/guacamole-web/connection-groups/templates')
      .then(d => setUserTpls(d.templates || []))
      .catch(() => setUserTpls([]));
  }, [admin]);
  // Ouvre le dialogue de copie depuis un MODELE du catalogue (forme list_templates
  // -> forme attendue par openClone/saveClone).
  const openCloneTpl = (t) => openClone({
    id: t.connection_id, name: t.connection_name, source: t.source,
    proto: t.protocol, is_template: true,
  });
  // Login de destination de la copie : l'admin peut viser un autre user (clU) ;
  // sinon (et toujours pour un non-admin) c'est le login courant. Le username pose
  // sur la copie EST ce login (le lancement lit params.username, injecte le mdp).
  const myLogin = (data.connUser || (data.user && data.user.name) || '').trim();
  const cloneTargetLogin = (admin && clU.trim()) ? clU.trim() : myLogin;
  // Apercu : les parametres FINAUX que la copie portera, calcules par le backend
  // (source unique), affiches AVANT validation. Depend du protocole ET du login
  // de destination (le username pose reflete le VRAI destinataire).
  const loadClonePreview = (conn, auth, targetUser) => {
    setClPreview(null);
    const body = { source: conn.source, auth_mode: auth, preview: true };
    if (targetUser) body.target_user = targetUser;
    window.PortalAPI.api('/api/applications/guacamole-web/connections/' + conn.id + '/clone',
      { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body) })
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, b })))
      .then(({ ok, b }) => setClPreview(ok ? b : { error: b.error || 'Aperçu impossible' }))
      .catch(() => setClPreview({ error: 'Portail injoignable' }));
  };
  const openClone = (conn) => {
    setCloneTpl(conn); setClU(''); setClName(''); setClAuth('ntlm');
    // target_user est RESERVE ADMIN cote backend. Non-admin : ne rien envoyer ->
    // le backend derive le login courant (= le VRAI destinataire, affiche pareil).
    loadClonePreview(conn, 'ntlm', '');
  };
  const setCloneAuth = (auth) => { setClAuth(auth); if (cloneTpl) loadClonePreview(cloneTpl, auth, admin ? clU.trim() : ''); };
  // L'admin change le destinataire -> re-apercu (le username pose suit la cible).
  const setCloneUser = (u) => { setClU(u); if (cloneTpl) loadClonePreview(cloneTpl, clAuth, u.trim()); };
  // Copie : le protocole (Kerberos/NTLM) fixe security + forme du login ; le
  // credential reste lie par l'utilisateur (mdp injecte au lancement).
  const saveClone = () => {
    const body = { source: cloneTpl.source, auth_mode: clAuth };
    if (clU) body.target_user = clU;
    if (clName) body.name = clName;
    setClBusy(true);
    window.PortalAPI.api('/api/applications/guacamole-web/connections/' + cloneTpl.id + '/clone',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(r => r.json())
      .then(d => { setClBusy(false); if (d.error) alert(d.error); else { setCloneTpl(null); alert('Connexion copiée' + (clU ? ' vers ' + clU : '') + ' (' + (clAuth === 'kerberos' ? 'Kerberos' : 'NTLM') + ').'); if (!admin) setMgmtTab('connexions'); (loadConns(), (window.__reloadPortal || function () {})()); } })
      .catch(() => { setClBusy(false); alert('Copie impossible'); });
  };

  // ADMIN — COPIE EN MASSE : matrice templates x users -> bulk-clone (idempotent).
  const [bulkOpen, setBulkOpen] = React.useState(false);
  const [bulkTpls, setBulkTpls] = React.useState({});   // {source:id -> bool}
  const [bulkUsers, setBulkUsers] = React.useState('');
  const [bulkBusy, setBulkBusy] = React.useState(false);
  const [bulkResult, setBulkResult] = React.useState(null);
  const submitBulk = () => {
    const templates = Object.keys(bulkTpls).filter(k => bulkTpls[k]).map(k => {
      const i = k.indexOf(':'); return { source: k.slice(0, i), connection_id: Number(k.slice(i + 1)) };
    });
    const users = bulkUsers.split(/[\s,;]+/).map(s => s.trim()).filter(Boolean);
    if (!templates.length || !users.length) { alert('Sélectionnez au moins un modèle et un utilisateur.'); return; }
    setBulkBusy(true); setBulkResult(null);
    window.PortalAPI.api('/api/applications/guacamole-web/connections/actions/bulk-clone',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ templates, users }) })
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        setBulkBusy(false);
        if (!ok) { setBulkResult({ error: (b && b.error) || ('HTTP ' + status) }); }
        else { setBulkResult(b); (loadConns(), (window.__reloadPortal || function () {})()); }
      })
      .catch(() => { setBulkBusy(false); setBulkResult({ error: 'Réseau indisponible' }); });
  };

  // ADMIN — DOSSIER D'UN USER : lister + supprimer en masse (purge du groupe dédié).
  const [folderOpen, setFolderOpen] = React.useState(false);
  const [folderLogin, setFolderLogin] = React.useState('');
  const [folderConns, setFolderConns] = React.useState(null);  // null=non chargé, []=chargé vide
  const [folderSel, setFolderSel] = React.useState({});        // {connId -> bool}
  const [folderBusy, setFolderBusy] = React.useState(false);
  const folderRequest = React.useRef(0);
  const [folderError, setFolderError] = React.useState(false);
  const changeFolder = login => {
    folderRequest.current++;
    setFolderLogin(login); setFolderConns(null); setFolderSel({}); setFolderError(false);
  };
  const readFolder = login => {
    if (!login) return;
    changeFolder(login);
    const request = folderRequest.current;
    window.PortalAPI.apiJson('/api/users/' + encodeURIComponent(login) + '/connections')
      .then(d => { if (request === folderRequest.current) setFolderConns(d.connections || []); })
      .catch(() => { if (request === folderRequest.current) setFolderError(true); });
  };
  const loadFolder = () => readFolder(folderLogin.trim());
  const deleteFolder = (all) => {
    const login = folderLogin.trim();
    if (!login || !folderConns?.length || folderBusy) return;
    const ids = all ? null : Object.keys(folderSel).filter(k => folderSel[k]).map(Number);
    if (!all && (!ids || !ids.length)) { alert('Sélectionnez des connexions ou choisissez « Vider le dossier ».'); return; }
    const n = all ? (folderConns || []).length : ids.length;
    if (!confirm('Supprimer ' + n + ' connexion(s) du dossier « ' + login + ' » ?')) return;
    setFolderBusy(true);
    const body = all ? { remove_group: true } : { connection_ids: ids };
    window.PortalAPI.api('/api/users/' + encodeURIComponent(login) + '/connections',
      { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, b })))
      .then(({ ok, b }) => {
        setFolderBusy(false);
        if (!ok) { alert((b && b.error) || 'Suppression impossible'); }
        else { alert((b.count || 0) + ' supprimée(s)' + (b.groupRemoved ? ' — dossier supprimé' : '') + '.'); loadFolder(); (loadConns(), (window.__reloadPortal || function () {})()); }
      })
      .catch(() => { setFolderBusy(false); alert('Suppression impossible'); });
  };

  // Onglet Nettoyage côté USER : charge automatiquement SON dossier (pas de
  // saisie de login — c'est le sien). L'admin, lui, saisit un login.
  React.useEffect(() => {
    if (mgmtTab !== 'nettoyage' || admin) return;
    const me = (data.connUser || (data.user && data.user.name) || '').trim();
    if (!me) return;
    readFolder(me);
    return () => { folderRequest.current++; };
  }, [mgmtTab]);

  // Synchro RDWeb per-user RETIREE : l'utilisateur ne synchronise plus des RemoteApp
  // (c'est ADMIN-only, via « Configuration RDP »).

  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const protoTone = { RDP: 'accent', SSH: 'success', VNC: 'neutral' };
  // Vrais paramètres de la connexion (depuis /connections/mine), plus de mock.
  const sessionParams = (conn) => {
    const p = conn.params || {};
    const rows = [['Hôte', p.hostname || '—'],
                  ['Protocole', conn.proto], ['Compte utilisé', conn.cred || p.username || '—']];
    if (p.port) rows.push(['Port', String(p.port)]);
    if (p.username) rows.push(['Login cible', p.username]);
    if (p.domain) rows.push(['Domaine', p.domain]);
    rows.push(['RD Gateway', p.has_gateway ? 'Oui' : 'Non']);
    return rows;
  };
  const statusMap = { ready: { dot: 'success', badge: 'success', label: 'Prêt' }, expired: { dot: 'danger', badge: 'danger', label: 'Expiré' } };
  // Admin ET user tirent du MÊME fetch /connections (adminConns) -> même arbo.
  // Vue USER : ne montrer QUE le sous-arbre de SON dossier (= son login portail),
  // pas les templates ni les dossiers des autres users (l'admin, lui, voit tout).
  const myFolder = String((data.connUser || (data.user && data.user.name) || '')).trim().toLowerCase();
  // Vue USER : garder les connexions sous SON dossier (= son login), quel que soit
  // le parent. Le login peut etre a la racine (ancien : ROOT/<login>) OU sous un
  // groupe parent (nouveau : ROOT/UTILISATEURS/<login> depuis GUAC_USERS_PARENT_GROUP).
  // On matche donc le login comme N'IMPORTE QUEL segment du chemin, pas seulement le
  // premier (sinon "UTILISATEURS" en tete masquait toutes les connexions).
  const baseConns = (adminConns || []).filter(c =>
    admin || String(c.folder || '').split(' / ').some(s => s.trim().toLowerCase() === myFolder));
  const filtered = baseConns.filter(c => filter === 'all' ? true : filter === 'rdweb' ? isRdweb(c) : !isRdweb(c));
  // Affichage en ARBRE RÉCURSIF des dossiers, construit depuis les chemins `folder`
  // (séparateur " / ", ex. "TEMPLATES / RDWEB / Microsoft Office"). Un nœud par
  // segment ; les connexions tombent dans le nœud feuille de leur chemin ('Racine'
  // ou vide -> nœud racine). S'applique aux DEUX modes : ADMIN (arbre Guacamole
  // complet) et user (ses connexions ; un seul niveau racine si elles n'ont pas de
  // dossier). Le filtre RDWeb/manuelles/all agit en amont via `filtered`.
  const tree = (function () {
    const root = { name: 'Racine', path: '', dirs: {}, conns: [] };
    const ensure = (folder) => {
      const segs = (folder || '').split(/\s*\/\s*/).filter(s => s && s !== 'Racine');
      let node = root, path = '';
      segs.forEach(seg => {
        path = path ? path + ' / ' + seg : seg;
        node.dirs[seg] = node.dirs[seg] || { name: seg, path, dirs: {}, conns: [] };
        node = node.dirs[seg];
      });
      return node;
    };
    filtered.forEach(co => ensure(co.folder).conns.push(co));
    return root;
  })();
  const countDeep = (node) => node.conns.length + Object.values(node.dirs).reduce((s, ch) => s + countDeep(ch), 0);
  const sortedDirs = (node) => Object.values(node.dirs).sort((a, b) => a.name.localeCompare(b.name));
  const allDirPaths = (node, acc) => { sortedDirs(node).forEach(d => { acc.push(d.path); allDirPaths(d, acc); }); return acc; };
  // Déplier les dossiers par DÉFAUT au 1er chargement : sinon les connexions (et
  // leur menu ⋮ « Supprimer »/« Éditer ») restent cachées dans des dossiers
  // repliés — on ne « voyait rien pour supprimer ». Une seule fois (ref) : après,
  // l'utilisateur garde la main sur replier/déplier.
  const _autoExpanded = React.useRef(false);
  React.useEffect(() => {
    if (!_autoExpanded.current && (adminConns || []).length) {
      setExpandedDirs(new Set(allDirPaths(tree, [])));
      _autoExpanded.current = true;
    }
  }, [adminConns]);

  const actions = <Button variant="primary" icon={<I n="external-link" />} onClick={() => guacUrl && window.open(guacUrl, '_blank', 'noopener')}>Guacamole</Button>;
  // Modèles clonables (sous l'arbre TEMPLATES, incl. TEMPLATES/RDWEB) — copie en masse.
  const templateConns = (adminConns || []).filter(c => c.is_template || /(^|[\s/])templates([\s/]|$)/i.test(c.folder || ''));

  // Rendu d'UNE ligne de connexion — logique/JSX INCHANGÉS (extrait tel quel du
  // rendu précédent : binding credential, badges, statut, launch, panneau déplié,
  // enregistrement admin, zone sensible). Le refactor ne touche QUE le groupement.
  const connRow = (conn, depth = 0) => {
    const st = statusMap[conn.status];
    const isOpen = expanded === conn.name;
    return (
                  <div key={conn.name} style={{ borderTop: '1px solid var(--border-subtle)' }}>
                    <div style={{ ...c.row, paddingLeft: 16 + depth * 20, background: isOpen ? 'var(--surface-selected)' : 'transparent' }}
                      onMouseEnter={e => { if (!isOpen) e.currentTarget.style.background = 'var(--surface-hover)'; }}
                      onMouseLeave={e => { if (!isOpen) e.currentTarget.style.background = 'transparent'; }}>
                      <StatusDot status={st.dot} />
                      <button style={c.rowName} onClick={() => expand(conn, isOpen)}>
                        {conn.name}
                      </button>
                      <Badge tone={protoTone[conn.proto]} solid mono>{conn.proto}</Badge>
                      <Badge tone={st.badge} pill>{st.label}</Badge>
                      {conn.published && <Badge tone="accent" pill>Publiée</Badge>}
                      {/* Le VRAI login de session = celui STOCKÉ sur la connexion
                          (conn.params.username), utilisé au launch — PAS le login
                          du credential lié (conn.meta), qui pouvait diverger. */}
                      {conn.params && conn.params.username && <Badge tone="neutral" mono>login : {conn.params.username}</Badge>}
                      <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 8 }}>
                        {/* Sélecteur « Compte utilisé » = ADMIN uniquement. L'utilisateur
                            ne choisit rien : son login portail EST son identité. */}
                        {admin && (
                        <div style={{ width: 210 }}>
                          <Select
                            defaultValue={String((accounts.find(a => (a.label || a.login) === (conn.cred || '').replace(' (hérité)', '')) || {}).id || '')}
                            options={accounts.length
                              ? accounts.map(a => ({ value: String(a.id), label: a.label || a.login }))
                              : [{ value: conn.cred || '', label: conn.cred || '—' }]}
                            onChange={e => bindCred(conn, e.target.value)} />
                        </div>
                        )}
                        <Button variant="primary" size="sm" icon={<I n="play" />} onClick={() => launch(conn)} disabled={admin} title={admin ? 'Lancement depuis la vue « Connexions distantes » (utilisateur)' : undefined}>Lancer</Button>
                        <Menu align="right" trigger={<IconButton label="Actions"><I n="more-vertical" /></IconButton>}
                          items={[
                            // « Configuration rapide » (panneau déplié : enregistrements,
                            // bascule auth-mode) n'a de sens que pour l'admin. Côté user
                            // le panneau est en lecture seule -> on ne garde que l'édition
                            // réelle (« Éditer les paramètres », avec le dropdown login) et
                            // « Supprimer ».
                            ...(admin ? [{ label: 'Configuration rapide', icon: <I n="settings" />, onClick: () => expand(conn, isOpen) }] : []),
                            { label: 'Renommer', icon: <I n="pencil" />, onClick: () => doRename(conn) },
                            { label: 'Éditer les paramètres', icon: <I n="sliders-horizontal" />, onClick: () => openEdit(conn) },
                            ...(conn.is_template ? [{ label: admin ? 'Copier vers un user' : 'Copier pour moi', icon: <I n="copy" />, onClick: () => openClone(conn) }] : []),
                            { separator: true },
                            { label: 'Supprimer', icon: <I n="trash-2" />, danger: true, onClick: () => delConn(conn) },
                          ]} />
                      </div>
                    </div>

                    {isOpen && (
                      <div style={c.panel}>
                        {/* Panneau dépliable : paramètres existants de la session (lecture seule, hors enregistrement) */}
                        <button style={c.paramsHead} onClick={() => setShowParams(s => !s)}>
                          <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                            <I n={showParams ? 'chevron-down' : 'chevron-right'} />
                            <span style={{ fontWeight: 600, color: 'var(--text-strong)', fontSize: 13 }}>Paramètres de la session</span>
                          </span>
                          <Badge tone="neutral">{conn.proto}</Badge>
                        </button>
                        {showParams && (
                          <div style={c.paramsGrid}>
                            {sessionParams(conn).map(([k, v], j) => (
                              <div key={k} style={{ ...c.paramRow, background: j % 2 ? 'var(--surface-card)' : 'var(--surface-sunken)' }}>
                                <span style={c.paramK}>{k}</span>
                                <span style={c.paramV}>{v}</span>
                              </div>
                            ))}
                          </div>
                        )}

                        {/* "Options de session" + "Affichage" RETIRÉS : contrôles mock
                            non câblés (presse-papiers déjà activé par défaut, résolution/
                            qualité non pilotées par l'API). À réintroduire seulement si un
                            endpoint pilote réellement ces paramètres de session. */}

                        {admin && (
                          <div style={c.adminBox}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
                              <span style={{ color: 'var(--accent)', display: 'inline-flex' }}><I n="shield" /></span>
                              <span style={{ fontWeight: 600, color: 'var(--text-strong)', fontSize: 13 }}>Administration</span>
                            </div>
                            <Checkbox label="Enregistrer la session (audit)" checked={!!recState[conn.id]} onChange={() => toggleRec(conn, !recState[conn.id])} />
                            <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 6 }}>
                              {recState[conn.id]
                                ? 'Les nouvelles sessions de cette connexion sont enregistrées.'
                                : 'Enregistrement désactivé — décocher arrête l’enregistrement des prochaines sessions.'}
                            </div>
                            {conn.proto === 'RDP' && (
                              <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border-subtle)' }}>
                                <div style={{ fontSize: 12.5, color: 'var(--text-muted)', marginBottom: 8, display: 'flex', alignItems: 'center', gap: 8 }}>
                                  Authentification RDP :
                                  <Badge tone={conn.auth_mode === 'ntlm' ? 'warning' : 'success'}>{conn.auth_mode === 'ntlm' ? 'NTLM (rdp)' : 'Kerberos (nla)'}</Badge>
                                </div>
                                <div style={{ display: 'flex', gap: 8 }}>
                                  <Button variant="secondary" size="sm" icon={<I n="key-round" />} disabled={conn.auth_mode === 'kerberos' || authBusy === conn.id} onClick={() => setAuthMode(conn, 'kerberos')}>Kerberos (UPN)</Button>
                                  <Button variant="secondary" size="sm" icon={<I n="chevrons-down" />} disabled={conn.auth_mode === 'ntlm' || authBusy === conn.id} onClick={() => setAuthMode(conn, 'ntlm')}>Rétrograder NTLM</Button>
                                </div>
                                <div style={{ fontSize: 11.5, color: 'var(--text-faint)', marginTop: 6 }}>
                                  NTLM (security=rdp + login nu) pour comptes/hôtes non-Kerberos. Kerberos (nla + UPN) = défaut.
                                  Ce ne sont que des valeurs de paramètres : aucun état « mode d’authentification » n’est stocké,
                                  l’étiquette ci-dessus est déduite de <code>security</code>.
                                </div>
                              </div>
                            )}
                          </div>
                        )}

                        {/* Bloc "Mot de passe de la connexion" RETIRÉ : contredisait le
                            modèle credential (le compte/credential est géré par le
                            sélecteur de compte + binding, pas un mdp par connexion). */}

                        <div style={c.danger}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
                            <span style={{ color: 'var(--danger)', display: 'inline-flex' }}><I n="alert-triangle" /></span>
                            <span style={{ fontWeight: 600, color: 'var(--danger-text)', fontSize: 13 }}>Zone sensible</span>
                          </div>
                          <div style={{ display: 'flex', gap: 8 }}>
                            <Button variant="danger" size="sm" icon={<I n="trash-2" />} onClick={() => delConn(conn)}>Supprimer la connexion</Button>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
    );
  };

  // Rendu récursif d'un nœud dossier : en-tête indenté (chevron + icône folder,
  // compteur profond), puis — si déplié — sous-dossiers (récursion) PUIS connexions.
  const renderDir = (node, depth) => {
    const open = expandedDirs.has(node.path);
    const dirs = sortedDirs(node);
    return (
      <div key={node.path} style={{ borderTop: depth === 0 ? undefined : '1px solid var(--border-subtle)' }}>
        <button style={{ ...c.folderHead, paddingLeft: 16 + depth * 20 }} onClick={() => toggleDir(node.path)}>
          <span style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <I n={open ? 'chevron-down' : 'chevron-right'} />
            <I n={open ? 'folder-open' : 'folder'} style={{ color: 'var(--text-muted)' }} />
            <span style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{node.name}</span>
          </span>
          <Badge tone="neutral" pill>{countDeep(node)}</Badge>
        </button>
        {open && (
          <div>
            {dirs.map(child => renderDir(child, depth + 1))}
            {node.conns.map(cc => connRow(cc, depth + 1))}
          </div>
        )}
      </div>
    );
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Connexions', actions })}
      <div style={{ flex: 1, overflowY: 'auto', padding: 32, paddingBottom: 240 }}>
        {/* Onglets de gestion (#21) — vues admin ≠ user, user borné à son dossier. */}
        <div style={{ display: 'flex', gap: 4, borderBottom: '1px solid var(--border-subtle)', marginBottom: 18 }}>
          {[['connexions', 'Connexions', 'list'], ['copie', admin ? 'Copie' : 'Copier un modèle', 'copy-plus'], ['nettoyage', 'Nettoyage', 'trash-2']].map(([id, lbl, ic]) => (
            <button key={id} onClick={() => setMgmtTab(id)} style={{ padding: '8px 14px', border: 0, borderBottom: '2px solid ' + (mgmtTab === id ? 'var(--accent)' : 'transparent'), background: 'transparent', color: mgmtTab === id ? 'var(--text-strong)' : 'var(--text-muted)', fontWeight: mgmtTab === id ? 600 : 500, cursor: 'pointer', fontFamily: 'var(--font-sans)', fontSize: 13, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <I n={ic} style={{ width: 14, height: 14 }} />{lbl}
            </button>
          ))}
        </div>

        {mgmtTab === 'connexions' && (<>
        {/* Carte "Mon compte AD" RETIRÉE : la gestion des comptes (créer/éditer/
            supprimer/renouveler) est CENTRALISÉE sur la page « Mes identifiants »
            (évite la redondance sur deux pages). Ici on ne fait que LIER un compte
            à une connexion (sélecteur de compte par ligne). */}

        {/* Toolbar */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', margin: '20px 0 12px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>{filtered.length} connexion(s)</span>
            {/* Copie/Nettoyage/Synchroniser sont désormais des ONGLETS (#21). */}
          </div>
          <div style={seg2.wrap}>
            {[['all', 'Toutes'], ['rdweb', 'RDWeb'], ['manual', 'Manuelles']].map(([id, lbl]) => (
              <button key={id} onClick={() => setFilter(id)} style={{ ...seg2.btn, ...(filter === id ? seg2.on : null) }}>{lbl}</button>
            ))}
          </div>
        </div>

        {/* ADMIN : sessions Guacamole EN COURS (qui est connecté, où) — agrégé
            depuis active_sessions par connexion. Le détail vit ici (pas dans la
            Surveillance, qui ne garde que les compteurs + les authentifiés KC). */}
        {admin && (() => {
          const sessions = baseConns.flatMap(co => (co.active_sessions || []).map(s => ({ ...s, connection: co.name, proto: co.proto })));
          return (
            <div style={{ marginBottom: 18 }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-muted)', marginBottom: 6, display: 'flex', alignItems: 'center', gap: 8 }}>
                <I n="activity" style={{ width: 15, height: 15 }} />Sessions en cours
                <Badge tone={sessions.length ? 'success' : 'neutral'} pill>{sessions.length}</Badge>
              </div>
              {sessions.length === 0 ? (
                <div style={{ color: 'var(--text-faint)', fontSize: 13 }}>Aucune session RDP/SSH ouverte.</div>
              ) : (
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                  <thead><tr>
                    {['Utilisateur', 'Connexion', 'Proto', 'Hôte distant', 'Depuis'].map(h => (
                      <th key={h} style={{ textAlign: 'left', padding: '6px 10px', color: 'var(--text-faint)', fontWeight: 600, borderBottom: '1px solid var(--border-subtle)' }}>{h}</th>
                    ))}
                  </tr></thead>
                  <tbody>
                    {sessions.map((s, i) => (
                      <tr key={i}>
                        <td style={{ padding: '6px 10px', borderBottom: '1px solid var(--border-subtle)' }}><strong>{s.username || '—'}</strong></td>
                        <td style={{ padding: '6px 10px', borderBottom: '1px solid var(--border-subtle)' }}>{s.connection}</td>
                        <td style={{ padding: '6px 10px', borderBottom: '1px solid var(--border-subtle)' }}><Badge tone="accent">{s.proto}</Badge></td>
                        <td style={{ padding: '6px 10px', borderBottom: '1px solid var(--border-subtle)', fontFamily: 'var(--font-mono)', color: 'var(--text-faint)' }}>{s.remote_host || '—'}</td>
                        <td style={{ padding: '6px 10px', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-faint)' }}>{s.since ? s.since.replace('T', ' ').slice(0, 19) : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          );
        })()}

        {/* Dossiers en ARBRE RÉCURSIF repliable (replié par défaut) : ADMIN = arbre
            Guacamole complet ; user = ses connexions (racine si sans dossier). */}
        {filtered.length === 0 && <div style={{ color: 'var(--text-faint)', fontSize: 14, padding: '8px 2px' }}>{admin ? 'Aucune connexion.' : 'Aucune connexion pour l’instant — allez dans l’onglet « Copier un modèle ».'}</div>}
        {filtered.length > 0 && (
          <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
            <Button variant="ghost" size="sm" icon={<I n="chevrons-up-down" />} onClick={() => setExpandedDirs(new Set(allDirPaths(tree, [])))}>Tout déplier</Button>
            <Button variant="ghost" size="sm" icon={<I n="chevrons-down-up" />} onClick={() => setExpandedDirs(new Set())}>Tout replier</Button>
          </div>
        )}
        {filtered.length > 0 && (
          <div style={c.folder}>
            {sortedDirs(tree).map(node => renderDir(node, 0))}
            {tree.conns.length > 0 && (
              <div style={{ borderTop: sortedDirs(tree).length ? '1px solid var(--border-subtle)' : undefined }}>
                {tree.conns.map(cc => connRow(cc, 0))}
              </div>
            )}
          </div>
        )}
        </>)}

        {mgmtTab === 'nettoyage' && (
          <div>
            <div style={{ fontSize: 13, color: 'var(--text-muted)', marginBottom: 14 }}>
              {admin ? 'Vider le dossier de connexions d\'un utilisateur (tout le sous-arbre : sous-dossiers inclus).' : 'Vider le dossier de connexions (tout le sous-arbre). Action irréversible.'}
            </div>
            {admin && (
              <div style={{ display: 'flex', gap: 8, marginBottom: 14, maxWidth: 440 }}>
                <Input mono placeholder="login (ex. jdupont)" value={folderLogin} disabled={folderBusy} onChange={e => changeFolder(e.target.value)} />
                <Button variant="secondary" disabled={folderBusy} onClick={loadFolder}>Charger</Button>
              </div>
            )}
            {folderError && <div role="alert">Lecture du dossier impossible.</div>}
            {!folderError && folderConns === null && <div style={{ color: 'var(--text-faint)', fontSize: 13 }}>{admin ? 'Saisissez un login et cliquez « Charger ».' : 'Chargement…'}</div>}
            {folderConns !== null && folderConns.length === 0 && <div style={{ color: 'var(--text-faint)', fontSize: 13 }}>Aucune connexion dans ce dossier.</div>}
            {folderConns !== null && folderConns.length > 0 && (
              <div>
                <div style={{ fontSize: 12.5, color: 'var(--text-muted)', marginBottom: 6 }}>{folderConns.length} connexion(s) dans « {folderLogin} »</div>
                <div style={{ maxHeight: 460, overflowY: 'auto', border: '1px solid var(--border-subtle)', borderRadius: 6, marginBottom: 12 }}>
                  {(() => {
                    // Grouper par dossier (relpath) pour visualiser l'arborescence.
                    const groups = {};
                    folderConns.forEach(cc => { const f = cc.folder || '(racine)'; (groups[f] = groups[f] || []).push(cc); });
                    return Object.keys(groups).sort().map(f => {
                      const allSel = groups[f].every(x => folderSel[x.connectionId]);
                      return (
                        <div key={f}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 10px', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)', fontSize: 12, fontWeight: 600, color: 'var(--text-muted)' }}>
                            <I n="folder" style={{ width: 13, height: 13 }} />{f}
                            <span style={{ color: 'var(--text-faint)', fontWeight: 400 }}>({groups[f].length})</span>
                            <button onClick={() => setFolderSel(s => { const n = { ...s }; groups[f].forEach(x => { n[x.connectionId] = !allSel; }); return n; })}
                              style={{ marginLeft: 'auto', border: 0, background: 'transparent', color: 'var(--accent)', cursor: 'pointer', fontSize: 11.5 }}>{allSel ? 'aucun' : 'tout'}</button>
                          </div>
                          {groups[f].map(cc => (
                            <label key={cc.connectionId} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '6px 10px 6px 28px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, cursor: 'pointer' }}>
                              <input type="checkbox" checked={!!folderSel[cc.connectionId]} onChange={e => setFolderSel(s => ({ ...s, [cc.connectionId]: e.target.checked }))} />
                              <span style={{ flex: 1 }}>{cc.name}</span><Badge tone="neutral" mono>{cc.protocol}</Badge>
                            </label>
                          ))}
                        </div>
                      );
                    });
                  })()}
                </div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <Button variant="secondary" onClick={() => deleteFolder(false)} disabled={folderBusy}>Supprimer la sélection</Button>
                  <Button variant="primary" onClick={() => deleteFolder(true)} disabled={folderBusy}>{folderBusy ? 'Suppression…' : (admin ? 'Vider le dossier' : 'Vider mon dossier')}</Button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* USER (non-admin) : onglet « Copier un modèle ». SEUL point d'entree cote
            user pour se faire une connexion (l'onglet Connexions ne montre que SON
            dossier, jamais les templates). */}
        {mgmtTab === 'copie' && !admin && (
          <div>
            <div style={{ fontSize: 13, color: 'var(--text-muted)', marginBottom: 14 }}>
              Choisissez un modèle : une copie est créée dans <strong>le dossier personnel</strong>, au login courant, <strong>sans mot de passe</strong> (injecté au lancement). Le choix de l'authentification (NTLM par défaut) et l'aperçu se font avant validation.
            </div>
            {userTpls === null && <div style={{ color: 'var(--text-faint)', fontSize: 13 }}>Chargement des modèles…</div>}
            {userTpls !== null && userTpls.length === 0 && <div style={{ color: 'var(--text-faint)', fontSize: 13 }}>Aucun modèle disponible.</div>}
            {userTpls !== null && userTpls.length > 0 && (
              <div style={{ border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', overflow: 'hidden' }}>
                {(() => {
                  const groups = {};
                  userTpls.forEach(t => { const f = t.folder || 'Modèles'; (groups[f] = groups[f] || []).push(t); });
                  return Object.keys(groups).sort().map(f => (
                    <div key={f}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 10px', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)', fontSize: 12, fontWeight: 600, color: 'var(--text-muted)' }}>
                        <I n="folder" style={{ width: 13, height: 13 }} />{f}
                        <span style={{ color: 'var(--text-faint)', fontWeight: 400 }}>({groups[f].length})</span>
                      </div>
                      {groups[f].map(t => (
                        <div key={t.source + ':' + t.connection_id} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 12px', borderBottom: '1px solid var(--border-subtle)' }}>
                          <span style={{ flex: 1, fontSize: 13, color: 'var(--text-strong)' }}>{t.connection_name}</span>
                          <Badge tone={protoTone[t.protocol] || 'neutral'} solid mono>{t.protocol}</Badge>
                          <Button variant="secondary" size="sm" icon={<I n="copy" />} onClick={() => openCloneTpl(t)}>Copier pour moi</Button>
                        </div>
                      ))}
                    </div>
                  ));
                })()}
              </div>
            )}
          </div>
        )}

        {mgmtTab === 'copie' && admin && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>
              Chaque modèle est copié, <strong>sans mot de passe</strong>, dans le dossier dédié de chaque utilisateur : au lancement, le credential AD par défaut de l'utilisateur est injecté. Une copie déjà présente n'est pas modifiée : pour repartir du modèle, supprimer la copie puis recopier.
            </div>
            <Field label={'Modèles (' + Object.keys(bulkTpls).filter(k => bulkTpls[k]).length + ' sélectionné(s))'} hint="Connexions sous l'arbre TEMPLATES (incl. RDWEB).">
              <div style={{ ...dlg.list, maxHeight: 360 }}>
                {templateConns.length === 0 && <div style={{ fontSize: 12.5, color: 'var(--text-faint)', padding: 8 }}>Aucun modèle trouvé.</div>}
                {templateConns.map(t => { const k = t.source + ':' + t.id; return (
                  <label key={k} style={dlg.item}>
                    <input type="checkbox" checked={!!bulkTpls[k]} onChange={e => setBulkTpls(s => ({ ...s, [k]: e.target.checked }))} />
                    <span style={{ fontWeight: 500 }}>{t.name}</span>
                    <span style={{ fontSize: 11, color: 'var(--text-faint)', marginLeft: 'auto', fontFamily: 'var(--font-mono)' }}>{t.folder}</span>
                  </label>
                ); })}
              </div>
            </Field>
            <Field label="Utilisateurs destinataires" hint="Logins séparés par espace, virgule ou retour ligne.">
              <textarea value={bulkUsers} onChange={e => setBulkUsers(e.target.value)} rows={3} placeholder={'jdupont\nmmartin'} style={dlg.ta} />
            </Field>
            <div><Button variant="primary" icon={<I n="copy-plus" />} onClick={submitBulk} disabled={bulkBusy}>{bulkBusy ? 'Copie…' : 'Copier'}</Button></div>
            {bulkResult && (
              bulkResult.error
                ? <Banner tone="danger" title="Échec">{bulkResult.error}</Banner>
                : <Banner tone={bulkResult.errors && bulkResult.errors.length ? 'warning' : 'success'} title="Résultat">
                    {bulkResult.created} créée(s), {bulkResult.skipped} déjà existante(s){bulkResult.errors && bulkResult.errors.length ? ', ' + bulkResult.errors.length + ' erreur(s) : ' + bulkResult.errors.join(' ; ') : ''}.
                  </Banner>
            )}
          </div>
        )}

      </div>


      {cloneTpl && (
        <Dialog title={'Copier le template « ' + cloneTpl.name + ' »'} onClose={() => setCloneTpl(null)}
          footer={<>
            <Button variant="secondary" onClick={() => setCloneTpl(null)}>Annuler</Button>
            <Button variant="primary" onClick={saveClone} disabled={clBusy || !clPreview || !!(clPreview && clPreview.error)}>
              {clBusy ? 'Copie…' : 'Copier'}
            </Button>
          </>}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            {admin ? (
              <Field label="Utilisateur destinataire" hint="Identifiant Guacamole du destinataire. Vide = pour le compte courant.">
                <Input mono placeholder={'ex. jdupont (vide = ' + (myLogin || 'compte courant') + ')'} value={clU} onChange={e => setCloneUser(e.target.value)} />
              </Field>
            ) : null}
            <Banner tone="info" icon={<I n="user-check" />}>
              Login de destination : <strong style={{ fontFamily: 'var(--font-mono)' }}>{cloneTargetLogin || '—'}</strong>
              {' '}— c'est ce login qui sera posé sur la connexion. Le mot de passe n'est jamais copié : il est injecté au lancement.
            </Banner>
            <Field label="Nom de la connexion" hint="Optionnel (défaut : « <user> - <template> »).">
              <Input placeholder={cloneTpl.name} value={clName} onChange={e => setClName(e.target.value)} />
            </Field>
            <Field label="Authentification" hint="NTLM par défaut (convient au parc). Kerberos pour les comptes « Protected Users » (admins de domaine).">
              <div style={{ display: 'flex', gap: 8 }}>
                <Button variant={clAuth === 'ntlm' ? 'primary' : 'secondary'} size="sm"
                        icon={<I n="user" />} onClick={() => setCloneAuth('ntlm')}>NTLM (rdp)</Button>
                <Button variant={clAuth === 'kerberos' ? 'primary' : 'secondary'} size="sm"
                        icon={<I n="key-round" />} onClick={() => setCloneAuth('kerberos')}>Kerberos (nla)</Button>
              </div>
            </Field>
            <div>
              <div style={{ fontSize: 12.5, color: 'var(--text-muted)', marginBottom: 6 }}>
                Paramètres de la connexion qui sera créée (copie fidèle du template) :
              </div>
              {clPreview === null && <div style={{ fontSize: 13, color: 'var(--text-faint)' }}>Calcul de l'aperçu…</div>}
              {clPreview && clPreview.error && (
                <Banner tone="warning" icon={<I n="alert-triangle" />}>{clPreview.error}</Banner>
              )}
              {clPreview && clPreview.parameters && (
                <div style={{ overflowX: 'auto', maxHeight: 300, overflowY: 'auto', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)' }}>
                  <table style={{ borderCollapse: 'collapse', width: '100%' }}>
                    <tbody>
                      {Object.keys(clPreview.parameters).sort().map(k => (
                        <tr key={k}>
                          <td style={{ padding: '4px 8px', borderBottom: '1px solid var(--border-subtle)', fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>{k}</td>
                          <td style={{ padding: '4px 8px', borderBottom: '1px solid var(--border-subtle)', fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--text-strong)', wordBreak: 'break-all' }}>{String(clPreview.parameters[k])}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
              Aucun mot de passe n'est demandé : la connexion est copiée sans credential et sera <strong>ajustée par l'utilisateur</strong> (qui liera son compte). Le mot de passe est injecté au lancement.
            </div>
          </div>
        </Dialog>
      )}

      {editConn && (
        <Dialog title={'Éditer « ' + editConn.name + ' »'} onClose={() => setEditConn(null)}
          footer={<>
            <Button variant="secondary" onClick={() => setEditConn(null)}>Annuler</Button>
            <Button variant="primary" onClick={saveEdit} disabled={editSaving || !!(editMeta && !editMeta.editable)}>
              {editSaving ? 'Enregistrement…' : 'Enregistrer'}
            </Button>
          </>}>
          {editErr && <div ref={el => el && el.scrollIntoView({ block: 'nearest' })} style={{ marginBottom: 10 }}><Banner tone="danger">{editErr}</Banner></div>}
          {!editMeta ? (
            <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>Chargement…</div>
          ) : (
            <div>
              {!editMeta.editable && <div style={{ marginBottom: 10 }}><Banner tone="warning">Lecture seule : cette connexion appartient à un autre utilisateur.</Banner></div>}
              {editMeta.allowed && <div style={{ marginBottom: 10 }}><Banner tone="info">Seuls l'affichage, la session et l'identifiant sont modifiables ici. L'adresse, le domaine et la sécurité de la connexion sont gérés par les administrateurs.</Banner></div>}
              <div style={{ fontSize: 12.5, color: 'var(--text-muted)', marginBottom: 12 }}>
                Protocole <strong>{editMeta.protocol}</strong>. Le mot de passe n'est pas ici — il vit dans « Mes identifiants » (coffre OpenBao). Cette modale édite la configuration de connexion (dont RD Gateway et RemoteApp).
              </div>
              {[...new Set(editMeta.editable_params.map(paramSection))].map(sec => (
                <div key={sec} style={{ marginBottom: 14 }}>
                  <div style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-faint)', margin: '4px 0 8px' }}>{sec}</div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                    {editMeta.editable_params.filter(k => paramSection(k) === sec).map(editField)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Dialog>
      )}

      {bulkOpen && (
        <Dialog title="Copier des modèles en masse" onClose={() => setBulkOpen(false)}
          footer={<>
            <Button variant="secondary" onClick={() => setBulkOpen(false)}>Fermer</Button>
            <Button variant="primary" onClick={submitBulk} disabled={bulkBusy}>{bulkBusy ? 'Copie…' : 'Copier'}</Button>
          </>}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
              Chaque modèle est copié, <strong>sans mot de passe</strong>, dans le dossier dédié de chaque utilisateur :
              au lancement, le credential AD par défaut de l'utilisateur est injecté. Une copie déjà présente n'est pas modifiée : pour repartir du modèle, supprimer la copie puis recopier.
            </div>
            <Field label={'Modèles (' + Object.keys(bulkTpls).filter(k => bulkTpls[k]).length + ' sélectionné(s))'} hint="Connexions sous l'arbre TEMPLATES (incl. RDWEB).">
              <div style={dlg.list}>
                {templateConns.length === 0 && <div style={{ fontSize: 12.5, color: 'var(--text-faint)', padding: 8 }}>Aucun modèle trouvé.</div>}
                {templateConns.map(t => { const k = t.source + ':' + t.id; return (
                  <label key={k} style={dlg.item}>
                    <input type="checkbox" checked={!!bulkTpls[k]} onChange={e => setBulkTpls(s => ({ ...s, [k]: e.target.checked }))} />
                    <span style={{ fontWeight: 500 }}>{t.name}</span>
                    <span style={{ fontSize: 11, color: 'var(--text-faint)', marginLeft: 'auto', fontFamily: 'var(--font-mono)' }}>{t.folder}</span>
                  </label>
                ); })}
              </div>
            </Field>
            <Field label="Utilisateurs destinataires" hint="Logins séparés par espace, virgule ou retour ligne.">
              <textarea value={bulkUsers} onChange={e => setBulkUsers(e.target.value)} rows={3}
                placeholder={'jdupont\nmmartin'} style={dlg.ta} />
            </Field>
            {bulkResult && (
              bulkResult.error
                ? <Banner tone="danger" title="Échec">{bulkResult.error}</Banner>
                : <Banner tone={bulkResult.errors && bulkResult.errors.length ? 'warning' : 'success'} title="Résultat">
                    {bulkResult.created} créée(s), {bulkResult.skipped} déjà existante(s){bulkResult.errors && bulkResult.errors.length ? ', ' + bulkResult.errors.length + ' erreur(s) : ' + bulkResult.errors.join(' ; ') : ''}.
                  </Banner>
            )}
          </div>
        </Dialog>
      )}

      {folderOpen && (
        <Dialog title="Dossier de connexions d'un utilisateur" onClose={() => setFolderOpen(false)}
          footer={<Button variant="secondary" onClick={() => setFolderOpen(false)}>Fermer</Button>}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end' }}>
              <div style={{ flex: 1 }}>
                <Field label="Utilisateur" hint="Login Guacamole (= nom du dossier dédié).">
                  <Input mono placeholder="ex. jdupont" value={folderLogin}
                    disabled={folderBusy} onChange={e => changeFolder(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter') loadFolder(); }} />
                </Field>
              </div>
              <Button variant="secondary" icon={<I n="search" />} disabled={folderBusy} onClick={loadFolder}>Charger</Button>
            </div>
            {folderError && <div role="alert">Lecture du dossier impossible.</div>}
            {folderConns === null ? null : folderConns.length === 0 ? (
              <div style={{ fontSize: 12.5, color: 'var(--text-faint)' }}>Aucune connexion dans ce dossier (ou dossier inexistant).</div>
            ) : (
              <React.Fragment>
                <div style={dlg.list}>
                  {folderConns.map(co => (
                    <label key={co.connectionId} style={dlg.item}>
                      <input type="checkbox" checked={!!folderSel[co.connectionId]} onChange={e => setFolderSel(s => ({ ...s, [co.connectionId]: e.target.checked }))} />
                      <span style={{ fontWeight: 500 }}>{co.name}</span>
                      <span style={{ fontSize: 11, color: 'var(--text-faint)', marginLeft: 'auto', fontFamily: 'var(--font-mono)' }}>{co.protocol}</span>
                    </label>
                  ))}
                </div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <Button variant="danger" size="sm" icon={<I n="trash-2" />} onClick={() => deleteFolder(false)} disabled={folderBusy}>Supprimer la sélection</Button>
                  <Button variant="danger" size="sm" icon={<I n="folder-x" />} onClick={() => deleteFolder(true)} disabled={folderBusy}>Vider le dossier</Button>
                </div>
              </React.Fragment>
            )}
          </div>
        </Dialog>
      )}
    </div>
  );
}

const dlg = {
  list: { maxHeight: 230, overflowY: 'auto', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', background: 'var(--surface-card)' },
  item: { display: 'flex', alignItems: 'center', gap: 10, padding: '7px 12px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, cursor: 'pointer' },
  ta: { width: '100%', fontFamily: 'var(--font-mono)', fontSize: 13, padding: '8px 10px', border: '1px solid var(--border-default)', borderRadius: 'var(--radius-md)', background: 'var(--surface-card)', color: 'var(--text-body)', resize: 'vertical' },
};

const c = {
  accountCard: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: 20, boxShadow: 'var(--shadow-sm)' },
  warnInset: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginTop: 16, padding: '10px 14px', background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)' },
  folder: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', boxShadow: 'var(--shadow-sm)' },
  folderHead: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', padding: '12px 16px', border: 0, background: 'var(--surface-sunken)', cursor: 'pointer', fontFamily: 'var(--font-sans)', fontSize: 14 },
  row: { display: 'flex', alignItems: 'center', gap: 10, padding: '10px 16px', transition: 'background .12s ease' },
  rowName: { border: 0, background: 'transparent', padding: 0, fontFamily: 'var(--font-sans)', fontSize: 14, fontWeight: 600, color: 'var(--text-strong)', cursor: 'pointer', textAlign: 'left' },
  panel: { padding: '18px 16px 18px 38px', background: 'var(--surface-sunken)', borderTop: '1px solid var(--border-subtle)' },
  panelGrid: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 32, marginBottom: 18 },
  panelLabel: { fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', marginBottom: 10 },
  paramsHead: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', padding: '8px 12px', border: '1px solid var(--border-subtle)', background: 'var(--surface-card)', borderRadius: 'var(--radius-md)', cursor: 'pointer', fontFamily: 'var(--font-sans)', marginBottom: 12 },
  paramsGrid: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6, border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', overflow: 'hidden', background: 'var(--surface-card)', marginBottom: 18 },
  paramRow: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, padding: '8px 14px' },
  paramK: { fontSize: 12.5, color: 'var(--text-muted)' },
  paramV: { fontSize: 12.5, fontWeight: 600, color: 'var(--text-strong)', fontFamily: 'var(--font-mono)', textAlign: 'right' },
  adminBox: { padding: 14, background: 'var(--accent-wash)', border: '1px solid var(--blue-100)', borderRadius: 'var(--radius-md)', marginBottom: 14 },
  credBox: { padding: 14, background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', marginBottom: 14 },
  danger: { padding: 14, background: 'var(--danger-wash)', border: '1px solid var(--red-100)', borderRadius: 'var(--radius-md)' },
};
const seg2 = {
  wrap: { display: 'inline-flex', border: '1px solid var(--border-default)', borderRadius: 'var(--radius-md)', overflow: 'hidden', background: 'var(--surface-card)' },
  btn: { padding: '0 14px', height: 30, border: 0, borderRight: '1px solid var(--border-subtle)', background: 'transparent', color: 'var(--text-muted)', cursor: 'pointer', fontFamily: 'var(--font-sans)', fontSize: 13, fontWeight: 500 },
  on: { background: 'var(--accent-wash)', color: 'var(--accent)', fontWeight: 600 },
};

window.RemoteConnections = RemoteConnections;
