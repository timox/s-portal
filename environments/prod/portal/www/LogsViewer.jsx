/* Visualiseur de logs : MULTI-PANE, mode PULL/TAIL (pas de SSE).
   Le CŒUR est la cible syslog des satellites (cascade rsyslog -> /data/syslog/logs/
   <hôte>/<prog>.log). Cette vue lit le store agrégé du cœur via l'objet Log :
     GET /api/logs                          -> liste des hôtes source
     GET /api/logs?host=<h>                 -> fichiers de l'hôte
     GET /api/logs?host=<h>&file=<f>&tail=N -> N dernières lignes
   Le « live » temps réel reste hors périmètre (Grafana/Loki) : ici on tail à la
   demande, avec un auto-refresh optionnel (poll) réutilisant play/pause. */
function LogsViewer(props) {
  const { Button, Select, Input, StatusDot, IconButton } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;

  const TAIL = 300;
  const POLL_MS = 5000;
  const MAX_PANES = 6;
  const api = (p) => window.PortalAPI.apiJson(p).then(r => (r && r.data) || r);
  const fileLabel = (f) => String(f).replace(/\.log$/, '');

  /* Dispositions (état purement visuel -> localStorage, comme le canvas de
     PolicyEngine ; rien à persister côté API). Deux niveaux :
       LS_LAST   la disposition courante, réappliquée au retour sur la vue
       LS_NAMED  des dispositions nommées, rappelables à la demande
     Ne sont mémorisés que les CHOIX (hôte, fichier, filtre, taille, play/pause,
     ordre, nb de colonnes) — jamais les lignes, qui sont retailées à l'ouverture. */
  const LS_LAST = 'pomeguac-logs-layout-v1';
  const LS_NAMED = 'pomeguac-logs-layouts-v1';
  const lsRead = (k, fb) => { try { const v = JSON.parse(localStorage.getItem(k)); return v == null ? fb : v; } catch (e) { return fb; } };
  const lsWrite = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} };
  const paneShape = (p) => ({ host: p.host, file: p.file, filter: p.filter || '', wide: !!p.wide, tall: !!p.tall, connected: !!p.connected });

  const [hosts, setHosts] = React.useState([]);          // [ip, ...]
  const [, setHostsErr] = React.useState(null);
  const [panes, setPanes] = React.useState([]);          // {id, host, files[], file, lines[], loading, err, connected, filter, wide, tall}
  const [cols, setCols] = React.useState(2);
  const [dragId, setDragId] = React.useState(null);
  const [overId, setOverId] = React.useState(null);

  const panesRef = React.useRef(panes);
  panesRef.current = panes;

  const update = (id, patch) => setPanes(ps => ps.map(p => p.id === id ? { ...p, ...patch } : p));
  const remove = (id) => setPanes(ps => ps.filter(p => p.id !== id));
  const reorder = (from, to) => setPanes(ps => { if (from == null || from === to) return ps; const c = ps.slice(); const i = c.findIndex(p => p.id === from), j = c.findIndex(p => p.id === to); if (i < 0 || j < 0) return ps; const [it] = c.splice(i, 1); c.splice(j, 0, it); return c; });

  // Tail d'un fichier -> maj des lignes du pane.
  const fetchLines = (id, host, file) => {
    if (!host || !file) { update(id, { lines: [], loading: false }); return; }
    update(id, { loading: true, err: null });
    api('/api/logs?host=' + encodeURIComponent(host) + '&file=' + encodeURIComponent(file) + '&tail=' + TAIL)
      .then(d => update(id, { lines: (d.lines || []).map(l => String(l).replace(/\n$/, '')), loading: false, err: null }))
      .catch(e => update(id, { loading: false, err: String(e && e.message || e) }));
  };
  // Charge les fichiers d'un hôte puis tail le premier — ou `keep` s'il existe
  // encore (restauration d'une disposition : on ne retombe pas sur files[0]).
  const loadFiles = (id, host, keep) => {
    update(id, { host, files: [], file: keep || '', lines: [], loading: true, err: null });
    api('/api/logs?host=' + encodeURIComponent(host))
      .then(d => { const files = d.files || []; const f = (keep && files.indexOf(keep) >= 0) ? keep : (files[0] || ''); update(id, { files, file: f }); fetchLines(id, host, f); })
      .catch(e => update(id, { loading: false, err: String(e && e.message || e) }));
  };
  const newPane = (host) => { const id = Math.random().toString(36).slice(2); const p = { id, host: host || '', files: [], file: '', lines: [], loading: !!host, err: null, connected: false, filter: '', wide: false, tall: false }; return p; };
  const add = () => setPanes(ps => { if (ps.length >= MAX_PANES) return ps; const h = hosts[0] || ''; const p = newPane(h); if (h) setTimeout(() => loadFiles(p.id, h), 0); return [...ps, p]; });

  // Applique une disposition. Les flux dont l'hôte a disparu du store sont
  // écartés : on n'ouvre pas un pane sur une source qui n'existe plus.
  const applyLayout = (l, hs) => {
    const known = hs || hosts;
    const wanted = ((l && l.panes) || []).filter(s => known.indexOf(s.host) >= 0).slice(0, MAX_PANES);
    if (!wanted.length) return false;
    if (l.cols) setCols(l.cols);
    const ps = wanted.map(s => ({ ...newPane(s.host), ...s, loading: true }));
    setPanes(ps);
    ps.forEach(p => loadFiles(p.id, p.host, p.file));
    return true;
  };

  const [named, setNamed] = React.useState(() => lsRead(LS_NAMED, {}));
  const [current, setCurrent] = React.useState('');
  // Tant que la restauration initiale n'a pas eu lieu, on n'écrase pas
  // LS_LAST avec l'état vide du premier rendu.
  const restored = React.useRef(false);
  const lastWritten = React.useRef('');

  // Chargement initial des hôtes source (store syslog du cœur), puis
  // restauration de la dernière disposition si elle tient encore debout.
  React.useEffect(() => {
    api('/api/logs')
      .then(d => {
        const hs = d.hosts || [];
        setHosts(hs);
        const ok = applyLayout(lsRead(LS_LAST, null), hs);
        if (!ok && hs.length) { const p = newPane(hs[0]); setPanes([p]); loadFiles(p.id, hs[0]); }
        restored.current = true;
      })
      .catch(e => { setHostsErr(String(e && e.message || e)); restored.current = true; });
  }, []);

  // Mémorisation continue de la disposition courante. Comparaison sur la forme
  // sérialisée : le tail rafraîchit `lines` toutes les 5 s, ce qui ne doit pas
  // déclencher d'écriture.
  React.useEffect(() => {
    if (!restored.current) return;
    const s = JSON.stringify({ cols, panes: panes.map(paneShape) });
    if (s === lastWritten.current) return;
    lastWritten.current = s;
    lsWrite(LS_LAST, JSON.parse(s));
  }, [panes, cols]);

  const saveLayout = () => {
    const suggestion = current || ('Disposition ' + (Object.keys(named).length + 1));
    const name = (window.prompt('Nom de la disposition :', suggestion) || '').trim();
    if (!name) return;
    const next = { ...named, [name]: { cols, panes: panesRef.current.map(paneShape) } };
    setNamed(next); lsWrite(LS_NAMED, next); setCurrent(name);
  };
  const deleteLayout = () => {
    if (!current || !named[current]) return;
    if (!window.confirm('Supprimer la disposition « ' + current + ' » ?')) return;
    const next = { ...named }; delete next[current];
    setNamed(next); lsWrite(LS_NAMED, next); setCurrent('');
  };

  // Auto-refresh : re-tail les panes « connectés » (play) toutes les POLL_MS.
  React.useEffect(() => {
    const t = setInterval(() => { panesRef.current.forEach(p => { if (p.connected && p.file) fetchLines(p.id, p.host, p.file); }); }, POLL_MS);
    return () => clearInterval(t);
  }, []);

  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const HOSTS = hosts.map(h => ({ value: h, label: h }));
  const [purging, setPurging] = React.useState(false);

  // Purge des .log orphelins (conteneurs disparus) : dry-run -> confirmation -> apply.
  const purgeOrphans = () => {
    setPurging(true);
    window.PortalAPI.apiJson('/api/logs/purge', { method: 'POST' })
      .then(r => {
        const hs = (r && r.data && r.data.hosts) || {};
        const n = Object.values(hs).reduce((s, e) => s + (e.orphans || []).length, 0);
        if (!n) { setPurging(false); window.alert('Aucun log orphelin à purger.'); return; }
        if (!window.confirm('Supprimer ' + n + ' fichier(s) de log orphelin(s) (conteneurs disparus) ?')) { setPurging(false); return; }
        return window.PortalAPI.apiJson('/api/logs/purge?apply=true', { method: 'POST' })
          .then(r2 => {
            const hs2 = (r2 && r2.data && r2.data.hosts) || {};
            const d = Object.values(hs2).reduce((s, e) => s + (e.deleted || []).length, 0);
            setPurging(false);
            window.alert(d + ' fichier(s) supprimé(s).');
            // Recharge la liste des hôtes + re-tail les panes ouverts.
            api('/api/logs').then(dd => setHosts(dd.hosts || [])).catch(() => {});
            panesRef.current.forEach(p => { if (p.host) loadFiles(p.id, p.host); });
          });
      })
      .catch(e => { setPurging(false); window.alert('Purge impossible : ' + String(e && e.message || e)); });
  };

  const NAMES = Object.keys(named).sort();

  const actions = (
    <>
      <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>{panes.length} flux</span>
      <div style={seg3.wrap}>
        {[[1, 'rectangle-horizontal', '1 colonne'], [2, 'columns-2', '2 colonnes'], [3, 'grid-3x3', '3 colonnes']].map(([n, ic, lbl]) => (
          <button key={n} onClick={() => setCols(n)} title={lbl} style={{ ...seg3.btn, ...(cols === n ? seg3.on : null) }}><I n={ic} /></button>
        ))}
      </div>
      <div style={{ width: 190, flex: '0 0 auto' }} title="Dispositions mémorisées">
        <Select
          value={current}
          onChange={e => { const n = e.target.value; setCurrent(n); if (n && named[n]) applyLayout(named[n]); }}
          options={[{ value: '', label: NAMES.length ? 'Disposition…' : 'Aucune disposition' }].concat(NAMES.map(n => ({ value: n, label: n })))}
        />
      </div>
      <Button variant="secondary" size="sm" icon={<I n="save" />} onClick={saveLayout} disabled={!panes.length}>Mémoriser</Button>
      {current && named[current] && <IconButton size="sm" label="Supprimer cette disposition" variant="danger" onClick={deleteLayout}><I n="trash" /></IconButton>}
      <Button variant="secondary" size="sm" icon={<I n="trash-2" />} onClick={purgeOrphans} disabled={purging || !hosts.length}>{purging ? 'Purge…' : 'Purger orphelins'}</Button>
      <Button variant="secondary" size="sm" icon={<I n="square" />} onClick={() => setPanes(ps => ps.map(p => ({ ...p, connected: false })))}>Tout arrêter</Button>
      <Button variant="primary" size="sm" icon={<I n="plus" />} onClick={add} disabled={!hosts.length}>Ajouter un flux</Button>
    </>
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Logs containers', actions })}
      <div style={{ flex: 1, overflowY: 'auto', padding: 24 }}>
        {panes.length === 0 ? (
          <div style={lg.empty}>
            <I n="square-terminal" />
            <div style={{ fontSize: 15, fontWeight: 600, color: 'var(--text-muted)' }}>Aucun flux ouvert</div>
            <Button variant="primary" size="sm" icon={<I n="plus" />} onClick={add}>Ajouter un flux</Button>
          </div>
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gap: 16, alignItems: 'start' }}>
            {panes.map(p => {
              const FILES = (p.files || []).map(f => ({ value: f, label: fileLabel(f) }));
              let lines = p.lines || [];
              if (p.filter) lines = lines.filter(l => l.toLowerCase().includes(p.filter.toLowerCase()));
              return (
                <div key={p.id} style={{ ...lg.pane, gridColumn: p.wide ? '1 / -1' : 'auto', opacity: dragId === p.id ? 0.4 : 1, outline: overId === p.id ? '2px solid var(--accent)' : 'none', outlineOffset: 2 }}
                  onDragOver={(e) => { e.preventDefault(); if (overId !== p.id) setOverId(p.id); }}
                  onDrop={() => { reorder(dragId, p.id); setOverId(null); }}>
                  <div style={lg.paneHead}>
                    <span draggable onDragStart={() => setDragId(p.id)} onDragEnd={() => { setDragId(null); setOverId(null); }} title="Déplacer le flux" style={{ cursor: 'grab', color: 'var(--text-faint)', display: 'inline-flex', flex: '0 0 auto' }}><I n="grip-vertical" /></span>
                    <span style={{ display: 'inline-flex', flex: '0 0 auto' }} title={p.connected ? 'Auto-refresh actif' : (p.err ? 'Erreur' : 'Statique')}><StatusDot status={p.err ? 'danger' : (p.connected ? 'success' : 'neutral')} ring /></span>
                    <div style={{ width: 140, flex: '0 0 auto' }}>
                      <Select value={p.host} onChange={e => loadFiles(p.id, e.target.value)} options={HOSTS} />
                    </div>
                    <div style={{ width: 150, flex: '0 0 auto' }}>
                      <Select value={p.file} onChange={e => { update(p.id, { file: e.target.value }); fetchLines(p.id, p.host, e.target.value); }} options={FILES} />
                    </div>
                    <div style={{ marginLeft: 'auto', display: 'flex', gap: 2, flex: '0 0 auto' }}>
                      <IconButton size="sm" label="Rafraîchir" onClick={() => fetchLines(p.id, p.host, p.file)}><I n="refresh-cw" /></IconButton>
                      <IconButton size="sm" label={p.wide ? 'Réduire la largeur' : 'Pleine largeur'} onClick={() => update(p.id, { wide: !p.wide })}><I n={p.wide ? 'minimize-2' : 'maximize-2'} /></IconButton>
                      <IconButton size="sm" label={p.tall ? 'Réduire la hauteur' : 'Agrandir la hauteur'} onClick={() => update(p.id, { tall: !p.tall })}><I n="chevrons-up-down" /></IconButton>
                      {p.connected
                        ? <IconButton size="sm" label="Stopper l'auto-refresh" onClick={() => update(p.id, { connected: false })}><I n="pause" /></IconButton>
                        : <IconButton size="sm" label="Auto-refresh (5s)" onClick={() => { update(p.id, { connected: true }); fetchLines(p.id, p.host, p.file); }}><I n="play" /></IconButton>}
                      <IconButton size="sm" label="Fermer le flux" variant="danger" onClick={() => remove(p.id)}><I n="x" /></IconButton>
                    </div>
                  </div>
                  <div style={lg.paneFilter}>
                    <Input value={p.filter} onChange={e => update(p.id, { filter: e.target.value })} placeholder="Filtrer ces lignes…" leadingIcon={<I n="filter" />} />
                  </div>
                  <div style={{ ...lg.terminal, height: p.tall ? 460 : 280 }}>
                    {p.err && <div style={{ color: 'var(--red-500, #f87171)' }}>Erreur : {p.err}</div>}
                    {!p.err && p.loading && lines.length === 0 && <div style={lg.disconnected}>Chargement…</div>}
                    {!p.err && !p.loading && !p.file && <div style={lg.disconnected}>Sélectionner un fichier de log.</div>}
                    {!p.err && lines.map((ln, i) => (
                      <div key={i} style={lg.line}><span style={lg.ln}>{String(i + 1).padStart(3, '0')}</span>{ln}</div>
                    ))}
                    {!p.err && !p.loading && p.file && lines.length === 0 && <div style={{ color: '#5b6b82' }}>{p.filter ? 'Aucune ligne ne correspond au filtre.' : 'Fichier vide.'}</div>}
                    {p.connected && lines.length > 0 && <span style={{ color: 'var(--green-600)' }}>▍</span>}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

const lg = {
  pane: { display: 'flex', flexDirection: 'column', background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', boxShadow: 'var(--shadow-sm)' },
  paneHead: { display: 'flex', alignItems: 'center', gap: 8, padding: '8px 10px', borderBottom: '1px solid var(--border-subtle)', background: 'var(--surface-sunken)' },
  paneFilter: { padding: '8px 10px', borderBottom: '1px solid var(--border-subtle)' },
  terminal: { height: 280, overflowY: 'auto', background: '#0B1220', padding: '12px 14px', fontFamily: 'var(--font-mono)', fontSize: 12, lineHeight: 1.7, color: '#CBD5E1' },
  line: { whiteSpace: 'pre-wrap', wordBreak: 'break-all' },
  ln: { color: '#5b6b82', userSelect: 'none', marginRight: 12 },
  disconnected: { color: '#7c8ba3', fontStyle: 'italic' },
  empty: { display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 12, padding: '90px 20px', color: 'var(--text-faint)' },
};
const seg3 = {
  wrap: { display: 'inline-flex', border: '1px solid var(--border-default)', borderRadius: 'var(--radius-md)', overflow: 'hidden', background: 'var(--surface-card)' },
  btn: { width: 32, height: 32, border: 0, background: 'transparent', color: 'var(--text-muted)', cursor: 'pointer', display: 'inline-flex', alignItems: 'center', justifyContent: 'center' },
  on: { background: 'var(--accent-wash)', color: 'var(--accent)' },
};

window.LogsViewer = LogsViewer;
