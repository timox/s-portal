/* Synchro RDWeb <-> Guacamole — vue ADMIN.
   Rend les FAITS renvoyés par GET /api/applications/guacamole-web/remoteapps/state :
   l'API (api-v2) calcule le statut par appli, le front NE TRANCHE PAS.
   3 états : publiées (RDWeb) / transposées (Guacamole) / différentiel (à traiter).
   4 statuts par appli : synced | drift | added | removed.
   Actions : transposer (POST), re-synchroniser drift (POST), retirer (DELETE).
   Erreurs non masquées : 502 RDWeb injoignable / 503 compte de service absent
   => bandeau d'erreur explicite, jamais un faux « OK » ni un fallback. */
function RdwebSync() {
  const { Button, Badge, Banner, Tabs } = window.PortalAdminDesignSystem_d1545d;
  const [tab, setTab] = React.useState('sync');   // 'sync' (RDWeb) | 'certs' (empreintes RDP)
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;

  const [state, setState] = React.useState(null);   // { apps, counts }
  const [loading, setLoading] = React.useState(true);
  const [err, setErr] = React.useState(null);        // { code, msg } sur échec de chargement
  const [notice, setNotice] = React.useState(null);  // { tone, msg } après action
  const [busy, setBusy] = React.useState(false);     // action en cours (désactive les boutons)
  const [filter, setFilter] = React.useState('all'); // all|added|drift|synced|removed

  // Lecture de l'état. agent() (pas agentJson) pour récupérer le corps {error}
  // sur 502/503/403 et l'afficher sans fallback.
  const load = React.useCallback(() => {
    setLoading(true); setErr(null);
    window.PortalAPI.api('/api/applications/guacamole-web/remoteapps/state')
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        if (ok) { setState(b); }
        else { setState(null); setErr({ code: status, msg: (b && b.error) || ('HTTP ' + status) }); }
        setLoading(false);
      })
      .catch(() => { setState(null); setErr({ code: 0, msg: 'Réseau indisponible.' }); setLoading(false); });
  }, []);
  React.useEffect(() => { load(); }, [load]);

  // --- Empreintes RDP (TOFU) de guacd : donnée NON PERSISTANTE (regénérée au
  // démarrage / 1er connect). Un cert RDS qui change -> empreinte périmée ->
  // mismatch -> connexion refusée. Retrait -> re-approuvée au prochain connect,
  // sans restart. Servi par l'agent de la VM guacamole (via api-v2). ---
  const GUACD_KH = '/api/vms/guacamole/agent/guacd/known-hosts';
  const [tofu, setTofu] = React.useState(null);        // [{host,port,fingerprint}] | null
  const [tofuBusy, setTofuBusy] = React.useState(null); // host en cours de retrait
  const loadTofu = React.useCallback(() => {
    window.PortalAPI.api(GUACD_KH)
      .then(r => r.json().catch(() => ({})).then(b => (r.ok ? ((b.data && b.data.entries) || []) : null)))
      .then(setTofu).catch(() => setTofu(null));
  }, []);
  React.useEffect(() => { loadTofu(); }, [loadTofu]);
  const delTofu = (host) => {
    if (!window.confirm('Retirer l\'empreinte TOFU de ' + host + ' ?\nElle sera ré-approuvée au prochain connect (accepte le nouveau cert).')) return;
    setTofuBusy(host); setNotice(null);
    window.PortalAPI.api(GUACD_KH + '/' + encodeURIComponent(host), { method: 'DELETE' })
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        setTofuBusy(null);
        if (!ok) { setNotice({ tone: 'danger', msg: (b && b.error) || ('Retrait impossible (HTTP ' + status + ').') }); return; }
        setNotice({ tone: 'success', msg: 'Empreinte de ' + host + ' retirée — ré-approuvée au prochain connect.' });
        loadTofu();
      })
      .catch(() => { setTofuBusy(null); setNotice({ tone: 'danger', msg: 'Retrait impossible (réseau).' }); });
  };

  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [state, loading, err, notice, filter, tofu, tofuBusy]);

  // Action transpose/delete sur une liste de refs OU un mode apply.
  const act = (method, payload, okMsg) => {
    setBusy(true); setNotice(null);
    window.PortalAPI.api('/api/applications/guacamole-web/remoteapps/transpose', {
      method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
    })
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        setBusy(false);
        if (!ok) { setNotice({ tone: 'danger', msg: (b && b.error) || ('Échec (HTTP ' + status + ').') }); return; }
        setNotice({ tone: 'success', msg: okMsg(b) });
        load();  // recharge l'état (le différentiel a bougé)
      })
      .catch(() => { setBusy(false); setNotice({ tone: 'danger', msg: 'Action impossible (réseau).' }); });
  };

  // Identité = {ref, folder} : une même RemoteApp peut être publiée dans deux
  // collections ; le ref seul est ambigu.
  const ident = (a) => ({ ref: a.ref, folder: a.folder });
  const transpose = (apps) => act('POST', { items: apps.map(ident) }, b => {
    const created = (b.results || []).filter(r => r.action === 'created').length;
    const updated = (b.results || []).filter(r => r.action === 'updated').length;
    const e = (b.errors || []).length;
    return created + ' créée(s), ' + updated + ' mise(s) à jour' + (e ? ', ' + e + ' erreur(s)' : '') + '.';
  });
  const applyMode = (mode, label) => act('POST', { apply: mode }, b => {
    const n = (b.results || []).length, e = (b.errors || []).length;
    return label + ' : ' + n + ' connexion(s) alignée(s)' + (e ? ', ' + e + ' erreur(s)' : '') + '.';
  });
  const remove = (apps) => act('DELETE', { items: apps.map(ident) }, b => {
    const pr = (b.prunedFolders || []).length;
    return (b.removed || []).length + ' retirée(s)' + (pr ? ', ' + pr + ' dossier(s) vidé(s) purgé(s)' : '') + '.';
  });

  const apps = (state && state.apps) || [];
  const counts = (state && state.counts) || { synced: 0, drift: 0, added: 0, removed: 0 };
  // 3 états dérivés des 4 statuts (l'API fournit les statuts ; on agrège pour l'affichage).
  const published = counts.added + counts.drift + counts.synced;          // existe côté RDWeb
  const transposed = counts.synced + counts.drift + counts.removed;       // a une connexion Guacamole
  const differential = counts.added + counts.drift + counts.removed;      // à traiter

  const STATUS = {
    synced: { tone: 'success', label: 'Synchro', icon: 'check' },
    drift: { tone: 'warning', label: 'Dérive', icon: 'git-compare' },
    added: { tone: 'accent', label: 'Nouvelle', icon: 'plus' },
    removed: { tone: 'danger', label: 'Retirée RDWeb', icon: 'minus' },
  };

  const shown = filter === 'all' ? apps : apps.filter(a => a.status === filter);
  // Groupement par dossier (sous-collections RDWeb visibles).

  // Arbre RÉCURSIF des dossiers (connection-groups) depuis les chemins 'folder'.
  // Support N niveaux ; les groupes fermés (collapsés) restent visibles.
  const [collapsed, setCollapsed] = React.useState(() => new Set());
  const toggle = (path) => setCollapsed(s => { const n = new Set(s); n.has(path) ? n.delete(path) : n.add(path); return n; });
  const targetGroups = (state && state.groups) || [];  // connection-groups cibles (vides inclus)
  const tree = React.useMemo(() => {
    const root = { name: 'Racine', path: '/', dirs: {}, apps: [] };
    const ensure = (folder) => {
      const segs = (folder || '/').split('/').filter(Boolean);
      let node = root, path = '';
      segs.forEach(seg => { path += '/' + seg; node.dirs[seg] = node.dirs[seg] || { name: seg, path, dirs: {}, apps: [], target: false }; node = node.dirs[seg]; });
      return node;
    };
    // Groupes CIBLES d'abord (arbre Guacamole complet, groupes vides inclus) —
    // seulement en filtre « Tous » pour ne pas polluer un filtre par statut.
    if (filter === 'all') targetGroups.forEach(g => { ensure(g).target = true; });
    // ...puis les apps RDWeb (source) dans leur dossier.
    shown.forEach(a => ensure(a.folder).apps.push(a));
    return root;
  }, [shown, targetGroups, filter]);
  const countDeep = (node) => node.apps.length + Object.values(node.dirs).reduce((s, c) => s + countDeep(c), 0);
  const sortedDirs = (node) => Object.values(node.dirs).sort((a, b) => a.name.localeCompare(b.name));

  const appRow = (a, i) => {
    const s = STATUS[a.status] || { tone: 'neutral', label: a.status, icon: 'dot' };
    return (
      <tr key={(a.folder || '/') + '|' + (a.ref || a.title) + i}>
        <td style={rs.td}><span style={{ fontWeight: 500 }}>{a.title || a.ref}</span></td>
        <td style={rs.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--text-faint)' }}>{a.ref}</span></td>
        <td style={rs.td}><Badge tone={s.tone}><I n={s.icon} style={{ width: 12, height: 12, marginRight: 4 }} />{s.label}</Badge></td>
        <td style={rs.td}>
          {a.status === 'added' && <Button variant="primary" size="sm" icon={<I n="download" />} onClick={() => transpose([a])} disabled={busy}>Transposer</Button>}
          {a.status === 'drift' && <span style={{ display: 'inline-flex', gap: 6 }}>
            <Button variant="secondary" size="sm" icon={<I n="refresh-cw" />} onClick={() => transpose([a])} disabled={busy}>Re-synchroniser</Button>
            <Button variant="ghost" size="sm" icon={<I n="trash-2" />} onClick={() => remove([a])} disabled={busy}>Retirer</Button>
          </span>}
          {a.status === 'synced' && <Button variant="ghost" size="sm" icon={<I n="trash-2" />} onClick={() => remove([a])} disabled={busy}>Retirer</Button>}
          {a.status === 'removed' && <Button variant="ghost" size="sm" icon={<I n="trash-2" />} onClick={() => remove([a])} disabled={busy}>Purger l'orphelin</Button>}
        </td>
      </tr>
    );
  };

  const renderNode = (node, depth) => {
    const isRoot = node.path === '/';
    const open = !collapsed.has(node.path);
    const dirs = sortedDirs(node);
    const hasKids = dirs.length > 0 || node.apps.length > 0;
    return (
      <div key={node.path} style={{ marginBottom: 8 }}>
        <div style={{ ...rs.folderHead, paddingLeft: 4 + depth * 20, cursor: hasKids ? 'pointer' : 'default' }} onClick={() => hasKids && toggle(node.path)}>
          {hasKids
            ? <I n={open ? 'chevron-down' : 'chevron-right'} style={{ width: 14, height: 14, color: 'var(--text-faint)' }} />
            : <span style={{ width: 14, display: 'inline-block' }} />}
          <I n={isRoot ? 'folder-root' : (open ? 'folder-open' : 'folder')} style={{ width: 15, height: 15, color: 'var(--text-muted)' }} />
          {node.name}
          <span style={{ color: 'var(--text-faint)', fontWeight: 400 }}>· {countDeep(node)}</span>
          {node.target && countDeep(node) === 0 && <span style={{ color: 'var(--text-faint)', fontWeight: 400, fontSize: 11, fontStyle: 'italic' }}>· groupe cible vide</span>}
        </div>
        {open && (
          <React.Fragment>
            {dirs.map(child => renderNode(child, depth + 1))}
            {node.apps.length > 0 && (
              <div style={{ ...rs.card, marginLeft: 4 + (depth + 1) * 20 }}>
                <table style={rs.table}>
                  <thead><tr>
                    <th style={rs.th}>Application</th><th style={rs.th}>RemoteApp</th>
                    <th style={{ ...rs.th, width: 130 }}>Statut</th><th style={{ ...rs.th, width: 220 }}>Action</th>
                  </tr></thead>
                  <tbody>{node.apps.map((a, i) => appRow(a, i))}</tbody>
                </table>
              </div>
            )}
          </React.Fragment>
        )}
      </div>
    );
  };

  const header = tab === 'sync' ? (
    <div style={{ display: 'inline-flex', gap: 8 }}>
      <Button variant="secondary" size="sm" icon={<I n="refresh-cw" />} onClick={load} disabled={loading || busy}>Recharger</Button>
      <Button variant="primary" size="sm" icon={<I n="download" />} onClick={() => applyMode('added', 'Nouvelles')} disabled={busy || counts.added === 0}>Transposer les nouvelles ({counts.added})</Button>
      <Button variant="secondary" size="sm" icon={<I n="git-compare" />} onClick={() => applyMode('changed', 'Dérives')} disabled={busy || counts.drift === 0}>Re-synchroniser les dérives ({counts.drift})</Button>
    </div>
  ) : (
    <Button variant="secondary" size="sm" icon={<I n="refresh-cw" />} onClick={loadTofu}>Recharger</Button>
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Configuration RDP', actions: header })}
      <div style={{ padding: '0 32px' }}>
        <Tabs active={tab} onChange={setTab} items={[
          { id: 'sync', label: 'Synchro RDWeb', icon: <I n="folder-sync" /> },
          { id: 'certs', label: 'Certificats', icon: <I n="shield-check" />, count: tofu ? tofu.length : undefined },
        ]} />
      </div>
      <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
        {notice && <div style={{ marginBottom: 16 }} onClick={() => setNotice(null)}><Banner tone={notice.tone} title={notice.tone === 'danger' ? 'Erreur' : 'OK'}>{notice.msg}</Banner></div>}

        {tab === 'sync' && (<React.Fragment>
        <div style={{ fontSize: 13, color: 'var(--text-muted)', maxWidth: 760, marginBottom: 18 }}>
          Catalogue des <strong>RemoteApp publiées</strong> sur RD Web Access (compte de service, toutes
          collections et sous-dossiers) confronté aux <strong>connexions transposées</strong> sous
          <code style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}> TEMPLATES/RDWEB</code> dans Guacamole.
          Le statut est calculé côté serveur à partir des paramètres <code style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}>.rdp</code>.
        </div>

        {err && (
          <Banner tone="danger" title={err.code === 503 ? 'Compte de service RDWeb non configuré' : err.code === 502 ? 'RD Web Access injoignable' : err.code === 403 ? 'Accès refusé' : 'Erreur'}>
            {err.msg}{err.code === 503 ? ' — renseigner pomeguac_rdweb_sa_user / pomeguac_rdweb_sa_password dans l\'inventaire.' : ''}
          </Banner>
        )}

        {loading && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement du catalogue RDWeb…</div>}

        {!loading && !err && (
          <React.Fragment>
            {/* 3 états */}
            <div style={rs.cards}>
              <div style={rs.stat}><div style={rs.statN}>{published}</div><div style={rs.statL}>Publiées (RDWeb)</div></div>
              <div style={rs.stat}><div style={rs.statN}>{transposed}</div><div style={rs.statL}>Transposées (Guacamole)</div></div>
              <div style={{ ...rs.stat, borderColor: differential ? 'var(--warning,#e6a23c)' : 'var(--border-subtle)' }}>
                <div style={rs.statN}>{differential}</div><div style={rs.statL}>Différentiel à traiter</div>
              </div>
            </div>

            {/* Filtres par statut */}
            <div style={{ display: 'flex', gap: 8, margin: '18px 0 14px', flexWrap: 'wrap', alignItems: 'center' }}>
              <FilterChip k="all" cur={filter} set={setFilter} label={'Tous (' + apps.length + ')'} />
              {['added', 'drift', 'synced', 'removed'].map(k => (
                <FilterChip key={k} k={k} cur={filter} set={setFilter} label={STATUS[k].label + ' (' + counts[k] + ')'} tone={STATUS[k].tone} />
              ))}
            </div>

            {shown.length === 0 ? (
              <div style={rs.empty}><I n="folder-check" style={{ width: 34, height: 34, color: 'var(--text-faint)' }} />
                <div style={{ color: 'var(--text-muted)', fontWeight: 600 }}>{apps.length === 0 ? 'Aucune RemoteApp publiée' : 'Rien dans ce filtre'}</div>
              </div>
            ) : (
              <div>
                {/* Arbre récursif : sous-dossiers d'abord (repliables), puis apps de la racine. */}
                <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
                  <Button variant="ghost" size="sm" icon={<I n="chevrons-down-up" />} onClick={() => setCollapsed(() => new Set())}>Tout déplier</Button>
                  <Button variant="ghost" size="sm" icon={<I n="chevrons-up-down" />} onClick={() => { const all = new Set(); const walk = n => { all.add(n.path); Object.values(n.dirs).forEach(walk); }; sortedDirs(tree).forEach(walk); setCollapsed(all); }}>Tout replier</Button>
                </div>
                {sortedDirs(tree).map(child => renderNode(child, 0))}
                {tree.apps.length > 0 && renderNode({ ...tree, dirs: {} }, 0)}
              </div>
            )}
          </React.Fragment>
        )}
        </React.Fragment>)}

        {/* Onglet Certificats — empreintes RDP (TOFU) de guacd, non persistant */}
        {tab === 'certs' && (
        <div>
          <div style={{ fontSize: 12.5, color: 'var(--text-muted)', maxWidth: 760, margin: '0 0 14px' }}>
            Certificats RDP acceptés par guacd (trust-on-first-use). <strong>Donnée non persistante</strong> (régénérée
            au démarrage / au 1<sup>er</sup> connect). Si un serveur RDS change de certificat, son empreinte devient
            périmée → la connexion est refusée. <strong>Réapprouver</strong> retire l'empreinte : le nouveau cert est
            accepté au prochain connect, sans redémarrer guacd.
          </div>
          {tofu === null ? (
            <Banner tone="warning" title="Empreintes indisponibles">L'agent de la VM guacamole n'a pas répondu (accès admin requis, ou agent injoignable).</Banner>
          ) : tofu.length === 0 ? (
            <div style={{ color: 'var(--text-faint)', fontSize: 13 }}>Aucune empreinte enregistrée.</div>
          ) : (
            <div style={rs.card}>
              <table style={rs.table}>
                <thead><tr>
                  <th style={rs.th}>Hôte RDP</th><th style={{ ...rs.th, width: 70 }}>Port</th>
                  <th style={rs.th}>Empreinte</th><th style={{ ...rs.th, width: 160 }}>Action</th>
                </tr></thead>
                <tbody>
                  {tofu.map((e, i) => (
                    <tr key={e.host + i}>
                      <td style={rs.td}><span style={{ fontWeight: 500 }}>{e.host}</span></td>
                      <td style={rs.td}><span style={{ color: 'var(--text-faint)' }}>{e.port}</span></td>
                      <td style={rs.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text-faint)', wordBreak: 'break-all' }}>{e.fingerprint}</span></td>
                      <td style={rs.td}>
                        <Button variant="ghost" size="sm" icon={<I n="rotate-ccw" />} onClick={() => delTofu(e.host)} disabled={tofuBusy === e.host}>{tofuBusy === e.host ? 'Retrait…' : 'Réapprouver'}</Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
        )}
      </div>
    </div>
  );
}

function FilterChip({ k, cur, set, label, tone }) {
  const on = cur === k;
  return (
    <button onClick={() => set(k)} style={{
      padding: '5px 12px', borderRadius: 999, fontSize: 12.5, cursor: 'pointer',
      border: '1px solid ' + (on ? 'var(--accent,#3b82f6)' : 'var(--border-default)'),
      background: on ? 'var(--accent-soft,rgba(59,130,246,0.12))' : 'var(--surface-card)',
      color: on ? 'var(--accent,#3b82f6)' : 'var(--text-muted)', fontWeight: on ? 600 : 400,
    }}>{label}</button>
  );
}

const rs = {
  cards: { display: 'grid', gridTemplateColumns: 'repeat(3, minmax(160px, 1fr))', gap: 14, maxWidth: 720 },
  stat: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '16px 18px', boxShadow: 'var(--shadow-sm)' },
  statN: { fontSize: 28, fontWeight: 700, color: 'var(--text-strong)', lineHeight: 1 },
  statL: { fontSize: 12.5, color: 'var(--text-muted)', marginTop: 6 },
  folderHead: { display: 'inline-flex', alignItems: 'center', gap: 7, fontSize: 13, fontWeight: 600, color: 'var(--text-body)', marginBottom: 8 },
  card: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', boxShadow: 'var(--shadow-sm)' },
  table: { width: '100%', borderCollapse: 'collapse' },
  th: { textAlign: 'left', padding: '9px 12px', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)' },
  td: { padding: '8px 12px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, verticalAlign: 'middle' },
  empty: { display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8, padding: '48px 0', textAlign: 'center' },
};

window.RdwebSync = RdwebSync;
