/* VPN Headscale (Tailnet) — administration sur les donnees reelles de portal-api.
   Aucun repli sur window.PORTAL : une panne Headscale doit rester visible. */
function VpnAdmin() {
  const { Badge, Button, IconButton, StatusDot, Tabs, Menu, Banner, Dialog } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const API = window.PortalAPI;
  const BASE = '/api/applications/headscale';
  const [tab, setTab] = React.useState('nodes');
  const [nodes, setNodes] = React.useState([]);
  const [routes, setRoutes] = React.useState([]);
  const [users, setUsers] = React.useState([]);
  const [keys, setKeys] = React.useState([]);
  const [loading, setLoading] = React.useState(true);
  const [busy, setBusy] = React.useState(null);
  const [error, setError] = React.useState(null);
  const [createdKey, setCreatedKey] = React.useState(null);
  const [newUserName, setNewUserName] = React.useState('');
  const [newUserEmail, setNewUserEmail] = React.useState('');

  const errorText = (err) => typeof err === 'number' ? 'Erreur HTTP ' + err : ((err && err.message) || String(err || 'Erreur inconnue'));
  const formatDate = (value) => {
    if (!value) return 'jamais';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('fr-FR');
  };
  const nodeName = (route) => route.nodeName || '—';
  const mapKey = (key, fallbackUser) => ({
    id: key.id || key.key || (fallbackUser + ':' + (key.expiration || 'key')),
    prefix: key.key ? String(key.key).slice(0, 8) + '…' : 'masquée',
    user: (key.user && key.user.name) || key.user || fallbackUser,
    reusable: !!key.reusable,
    ephemeral: !!key.ephemeral,
    used: !!key.used,
    expires: formatDate(key.expiration),
  });

  const load = React.useCallback(() => {
    setLoading(true);
    setError(null);
    return Promise.all([
      API.apiJson(BASE + '/nodes'),
      API.apiJson(BASE + '/users'),
      API.apiJson(BASE + '/routes'),
    ]).then(([nodeData, userData, routeData]) => {
      const nextUsers = Array.isArray(userData.users) ? userData.users : [];
      setNodes(Array.isArray(nodeData.nodes) ? nodeData.nodes : []);
      setRoutes(Array.isArray(routeData.routes) ? routeData.routes : []);
      setUsers(nextUsers);
      return Promise.all(nextUsers.map(user => {
        const name = user.name || user.username;
        if (!name) return [];
        return API.apiJson(BASE + '/preauthkeys/' + encodeURIComponent(name))
          .then(result => (result.preAuthKeys || []).map(key => mapKey(key, name)));
      }));
    }).then(keyLists => setKeys(keyLists.reduce((all, list) => all.concat(list), [])))
      .catch(err => {
        setNodes([]); setRoutes([]); setUsers([]); setKeys([]);
        setError('Impossible de charger Headscale : ' + errorText(err));
      }).finally(() => setLoading(false));
  }, []);

  React.useEffect(() => { load(); }, [load]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [tab, loading, error]);

  const mutate = (key, path, options, success) => {
    setBusy(key); setError(null);
    return API.apiJson(BASE + path, options).then(() => load()).then(success)
      .catch(err => setError('Action Headscale refusée : ' + errorText(err)))
      .finally(() => setBusy(null));
  };
  const expireNode = (node) => mutate('node:' + node.id, '/nodes/' + encodeURIComponent(node.id) + '/expire', { method: 'POST' });
  const renameNode = (node) => {
    const name = window.prompt('Nouveau nom du nœud', node.name || node.hostname || '');
    if (!name || name === node.name) return;
    return mutate('node:' + node.id, '/nodes/' + encodeURIComponent(node.id) + '/rename', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: name.trim() }),
    });
  };
  const deleteNode = (node) => {
    if (!window.confirm('Supprimer définitivement le nœud « ' + node.name + ' » ?')) return;
    return mutate('node:' + node.id, '/nodes/' + encodeURIComponent(node.id), { method: 'DELETE' });
  };
  // Headscale >= 0.26 : pas d'action par route. On envoie la liste complète des
  // routes approuvées du nœud, prefixe ajouté ou retiré selon l'état courant.
  const toggleRoute = (route) => {
    const approved = routes.filter(r => r.nodeId === route.nodeId && r.enabled).map(r => r.prefix);
    const next = route.enabled ? approved.filter(p => p !== route.prefix) : approved.concat(route.prefix);
    return mutate('route:' + route.id, '/nodes/' + encodeURIComponent(route.nodeId) + '/approve-routes', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ routes: next }),
    });
  };
  const createUser = () => {
    const name = (newUserName || '').trim();
    if (!name) { setError('Nom utilisateur requis'); return; }
    setBusy('user:new'); setError(null);
    return API.apiJson(BASE + '/users', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, email: newUserEmail || undefined }),
    }).then(res => {
      setNewUserName(''); setNewUserEmail('');
      return load();
    }).catch(err => {
      const msg = errorText(err);
      if (msg.includes('409') || msg.includes('existe')) setError('Utilisateur « ' + name + ' » existe déjà');
      else setError('Création utilisateur refusée : ' + msg);
    }).finally(() => setBusy(null));
  };
  const addKey = () => {
    const names = users.map(user => user.name || user.username).filter(Boolean);
    if (!names.length) { setError('Aucun utilisateur Headscale disponible pour créer une clé.'); return; }
    const user = window.prompt('Utilisateur Headscale (' + names.join(', ') + ')', names[0]);
    if (!user) return;
    if (names.indexOf(user) === -1) { setError('Utilisateur Headscale inconnu : ' + user); return; }
    const expiration = new Date(Date.now() + 7 * 86400000).toISOString();
    // La reponse POST contient le SECRET COMPLET, affiche une seule fois : on ne
    // passe donc PAS par mutate() (qui jette la reponse). Sans ca, la liste
    // rechargee ne montre qu'un prefixe tronque -> cle inutilisable pour enroler.
    setBusy('key:new'); setError(null);
    return API.apiJson(BASE + '/preauthkeys', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user, reusable: false, ephemeral: false, expiration }),
    }).then(res => {
      const secret = (res && res.preAuthKey && res.preAuthKey.key) || (res && res.key) || null;
      setCreatedKey({ user, secret });
      return load();
    }).catch(err => setError('Création de clé refusée : ' + errorText(err)))
      .finally(() => setBusy(null));
  };

  const actions = <div style={{ display: 'flex', gap: 8 }}>
    <Button variant="secondary" icon={<I n="refresh-cw" />} onClick={load} disabled={loading || !!busy}>Actualiser</Button>
    {tab === 'keys' ? <Button variant="primary" icon={<I n="plus" />} onClick={addKey} disabled={loading || !!busy}>Clé pré-autorisée</Button> : null}
  </div>;
  const th = { textAlign: 'left', padding: '10px 14px', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)' };
  const td = { padding: '10px 14px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, verticalAlign: 'middle' };
  const card = { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', boxShadow: 'var(--shadow-sm)' };
  const Empty = ({ children }) => <div style={{ padding: 28, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>{children}</div>;

  return <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
    {window.PageHeader({ title: 'VPN — Tailnet (Headscale)', subtitle: 'Données temps réel : nœuds, routes et clés du réseau maillé', actions })}
    <div style={{ padding: '0 32px', background: 'var(--surface-card)', borderBottom: '1px solid var(--border-subtle)' }}>
      <Tabs active={tab} onChange={setTab} items={[
        { id: 'nodes', label: 'Nœuds', icon: <I n="laptop" />, count: nodes.length },
        { id: 'routes', label: 'Routes', icon: <I n="route" />, count: routes.length },
        { id: 'users', label: 'Utilisateurs', icon: <I n="users" />, count: users.length },
        { id: 'keys', label: 'Clés pré-autorisées', icon: <I n="key-round" />, count: keys.length },
      ]} />
    </div>
    <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
      {error ? <div style={{ marginBottom: 16 }}><Banner tone="danger" title="Headscale indisponible">{error}</Banner></div> : null}
      {loading ? <Empty>Chargement des données Headscale…</Empty> : null}
      {!loading && tab === 'nodes' ? <div style={card}>{nodes.length ? <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead><tr>{['Nœud', 'Utilisateur', 'IP Tailnet', 'État', 'Dernière activité', ''].map((h, i) => <th key={h} style={{ ...th, textAlign: i === 5 ? 'right' : 'left' }}>{h}</th>)}</tr></thead>
        <tbody>{nodes.map(node => <tr key={node.id}>
          <td style={td}><span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600 }}>{node.name || node.hostname}</span></td>
          <td style={td}>{node.user || '—'}</td><td style={td}><span style={{ fontFamily: 'var(--font-mono)' }}>{node.ip || node.ipv6 || '—'}</span></td>
          <td style={td}><StatusDot status={node.online ? 'success' : 'neutral'} label={node.online ? 'en ligne' : 'hors ligne'} /></td>
          <td style={td}>{formatDate(node.lastSeen)}</td><td style={{ ...td, textAlign: 'right' }}>
            <Menu align="right" trigger={<IconButton label="Actions" disabled={busy === 'node:' + node.id}><I n="more-vertical" /></IconButton>} items={[
              { label: 'Renommer', icon: <I n="pencil" />, onClick: () => renameNode(node) },
              { label: 'Expirer le nœud', icon: <I n="timer-off" />, onClick: () => expireNode(node) }, { separator: true },
              { label: 'Supprimer', icon: <I n="trash-2" />, danger: true, onClick: () => deleteNode(node) },
            ]} />
          </td></tr>)}</tbody></table> : <Empty>Aucun nœud Headscale.</Empty>}</div> : null}
      {!loading && tab === 'routes' ? <div style={card}>{routes.length ? <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead><tr>{['Préfixe', 'Nœud', 'Annoncée', 'État', ''].map((h, i) => <th key={h} style={{ ...th, textAlign: i === 4 ? 'right' : 'left' }}>{h}</th>)}</tr></thead>
        <tbody>{routes.map(route => <tr key={route.id}><td style={td}><span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600 }}>{route.prefix}</span></td>
          <td style={td}>{nodeName(route)}</td>
          <td style={td}>{route.advertised ? <Badge tone="accent">annoncée</Badge> : <Badge tone="warning">plus annoncée</Badge>}</td>
          <td style={td}><Badge tone={route.enabled ? 'success' : 'neutral'}>{route.enabled ? 'approuvée' : 'non approuvée'}</Badge></td>
          <td style={{ ...td, textAlign: 'right' }}>
            <Button variant="secondary" size="sm" disabled={busy === 'route:' + route.id} onClick={() => toggleRoute(route)}>{route.enabled ? 'Retirer' : 'Approuver'}</Button>
          </td></tr>)}</tbody></table> : <Empty>Aucune route annoncée.</Empty>}</div> : null}
      {!loading && tab === 'users' ? <div style={card}><div style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 16 }}>
        <div style={{ display: 'flex', gap: 12, alignItems: 'flex-end' }}>
          <div style={{ flex: 1 }}>
            <label style={{ display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 6, color: 'var(--text-faint)' }}>Nom d'utilisateur</label>
            <input type="text" placeholder="admin-infra" value={newUserName} onChange={(e) => setNewUserName(e.target.value)} disabled={busy === 'user:new'} style={{ width: '100%', padding: '8px 12px', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', fontSize: 13 }} />
          </div>
          <div style={{ flex: 1 }}>
            <label style={{ display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 6, color: 'var(--text-faint)' }}>Email (optionnel)</label>
            <input type="email" placeholder="utilisateur@example.com" value={newUserEmail} onChange={(e) => setNewUserEmail(e.target.value)} disabled={busy === 'user:new'} style={{ width: '100%', padding: '8px 12px', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', fontSize: 13 }} />
          </div>
          <Button variant="primary" disabled={busy === 'user:new' || !newUserName.trim()} onClick={createUser}>Créer</Button>
        </div>
        {users.length ? <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead><tr>{['Utilisateur', 'Créé à'].map(h => <th key={h} style={th}>{h}</th>)}</tr></thead>
          <tbody>{users.map(user => <tr key={user.id}><td style={td}><span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600 }}>{user.name}</span></td><td style={td}>{formatDate(user.createdAt)}</td></tr>)}</tbody>
        </table> : <Empty>Aucun utilisateur.</Empty>}
      </div></div> : null}
      {!loading && tab === 'keys' ? <div style={card}>{keys.length ? <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead><tr>{['Clé', 'Utilisateur', 'Réutilisable', 'Éphémère', 'Utilisée', 'Expiration'].map(h => <th key={h} style={th}>{h}</th>)}</tr></thead>
        <tbody>{keys.map(key => <tr key={key.id}><td style={td}><span style={{ fontFamily: 'var(--font-mono)' }}>{key.prefix}</span></td><td style={td}>{key.user}</td>
          <td style={td}>{key.reusable ? <Badge tone="accent">oui</Badge> : 'non'}</td><td style={td}>{key.ephemeral ? <Badge tone="accent">oui</Badge> : 'non'}</td>
          <td style={td}>{key.used ? <Badge tone="neutral">utilisée</Badge> : <Badge tone="success">disponible</Badge>}</td><td style={td}>{key.expires}</td></tr>)}</tbody>
      </table> : <Empty>Aucune clé pré-autorisée active.</Empty>}</div> : null}
    </div>
    {createdKey ? <Dialog title="Clé pré-autorisée créée" width={520} onClose={() => setCreatedKey(null)}>
      <div style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
        <Banner tone="warning" title="À copier maintenant">Cette clé n'est affichée qu'une seule fois — elle ne pourra plus être récupérée ensuite.</Banner>
        <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>Utilisateur : <strong>{createdKey.user}</strong></div>
        {createdKey.secret ? <div style={{ display: 'flex', gap: 8, alignItems: 'stretch' }}>
          <code style={{ flex: 1, fontFamily: 'var(--font-mono)', fontSize: 13, padding: '10px 12px', background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', wordBreak: 'break-all' }}>{createdKey.secret}</code>
          <Button variant="secondary" icon={<I n="copy" />} onClick={() => { navigator.clipboard && navigator.clipboard.writeText(createdKey.secret); }}>Copier</Button>
        </div> : <Banner tone="danger" title="Secret non renvoyé">Headscale n'a pas renvoyé la clé en clair. Vérifier les logs de portal-api.</Banner>}
      </div>
    </Dialog> : null}
  </div>;
}

window.VpnAdmin = VpnAdmin;
