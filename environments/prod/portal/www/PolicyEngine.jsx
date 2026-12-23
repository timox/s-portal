/* Moteur de politiques (vue ACL) — représentations GRAPHIQUES des flux dans
   l'architecture logique + chaîne de politiques ordonnée et éditable.
   Vision : un moteur de politiques gérable graphiquement. */

function Toggle({ on, onChange }) {
  return (
    <button onClick={() => onChange(!on)} aria-pressed={on} style={{
      width: 38, height: 22, flex: '0 0 auto', borderRadius: 999, border: 0, cursor: 'pointer',
      background: on ? 'var(--accent)' : 'var(--gray-300)', position: 'relative', transition: 'background .15s ease', padding: 0,
    }}>
      <span style={{ position: 'absolute', top: 2, left: on ? 18 : 2, width: 18, height: 18, borderRadius: 999, background: '#fff', boxShadow: 'var(--shadow-sm)', transition: 'left .15s ease' }} />
    </button>
  );
}

const ARCH_KEY = 'pa-arch-canvas-v1';
const clampN = (v, a, b) => Math.max(a, Math.min(b, v));

/* Auto-layout du graphe à partir du SEUL manifeste : on ne dépend pas de coordonnées
   x/y figées (le /api/policy réel n'en fournit pas). Les colonnes sont
   dérivées du champ `layer` (ordre de première apparition) ; les nœuds sont empilés
   et centrés verticalement dans leur colonne. Toute position x/y présente est ignorée
   au profit du calcul, pour garantir un rendu stable quel que soit l'ordre des données. */
const LAYER_LABEL = { 'Edge': 'Edge HAProxy', 'Auth': 'Authentification' };
function layoutArch(nodes) {
  const CANVAS_H = 600, colGap = 100, rowGap = 8, marginX = 24, marginY = 20;
  const dW = (n) => n.w || (n.layer === 'Backends' ? 256 : 168);
  const dH = (n) => n.h || (n.layer === 'Backends' ? 42 : 70);
  const order = [], byLayer = {};
  nodes.forEach(n => { const L = n.layer || '—'; if (!byLayer[L]) { byLayer[L] = []; order.push(L); } byLayer[L].push(n); });
  const pos = {}, dims = {}, columns = [];
  let x = marginX, maxBottom = 0;
  order.forEach(L => {
    const col = byLayer[L];
    const colW = Math.max.apply(null, col.map(dW));
    const totalH = col.reduce((s, n) => s + dH(n), 0) + rowGap * (col.length - 1);
    let y = Math.max(marginY, (CANVAS_H - totalH) / 2);
    columns.push({ layer: L, x });
    col.forEach(n => {
      const w = dW(n), h = dH(n);
      dims[n.id] = { w, h };
      pos[n.id] = { x: x + (colW - w) / 2, y };
      y += h + rowGap; maxBottom = Math.max(maxBottom, y);
    });
    x += colW + colGap;
  });
  return { pos, dims, columns, CW: x - colGap + marginX, CH: Math.max(CANVAS_H, maxBottom + marginY) };
}

function ArchFlow({ arch, layout, selected, onSelect, rules, setRules }) {
  const { Button, Dialog, Field, Input, Select, Badge } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const { nodes, edges, services } = arch;
  const byId = Object.fromEntries(nodes.map(n => [n.id, n]));
  const sz = (id) => (layout.dims[id] || { w: 168, h: 70 });
  const wrapRef = React.useRef(null);
  const innerRef = React.useRef(null);
  const scaleRef = React.useRef(1);
  const [scale, setScale] = React.useState(1);
  const CW = layout.CW, CH = layout.CH;

  const basePos = () => ({ ...layout.pos });
  const saved = (() => { try { return JSON.parse(localStorage.getItem(ARCH_KEY)) || {}; } catch (e) { return {}; } })();
  const [pos, setPos] = React.useState(() => ({ ...basePos(), ...(saved.pos || {}) }));
  const [links, setLinks] = React.useState(() => saved.links || []);
  const [mode, setMode] = React.useState('explore'); // explore | edit
  const [drag, setDrag] = React.useState(null);
  const [temp, setTemp] = React.useState(null);
  const [pendingLink, setPendingLink] = React.useState(null);
  const [hoverId, setHoverId] = React.useState(null);

  React.useEffect(() => { try { localStorage.setItem(ARCH_KEY, JSON.stringify({ pos, links })); } catch (e) {} }, [pos, links]);
  React.useLayoutEffect(() => {
    const fit = () => { if (wrapRef.current) { const s = Math.min(1, wrapRef.current.clientWidth / CW); scaleRef.current = s; setScale(s); } };
    fit();
    const ro = new ResizeObserver(fit);
    if (wrapRef.current) ro.observe(wrapRef.current);
    return () => ro.disconnect();
  }, []);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const toCanvas = (cx, cy) => { const r = innerRef.current.getBoundingClientRect(); return { x: (cx - r.left) / scaleRef.current, y: (cy - r.top) / scaleRef.current }; };

  const ruleDefaults = (type, to) => {
    switch (type) {
      case 'deny': return { cond: `host_${to} !${to}_authorized`, action: 'deny 403' };
      case 'auth': return { cond: '!is_oidc_native', action: 'lua.auth-request bk_oauth2_auth /oauth2/auth' };
      case 'route': return { cond: `host_${to}`, action: `use_backend ${to}` };
      case 'redirect': return { cond: 'always', action: 'redirect scheme https code 301' };
      case 'ratelimit': return { cond: '{ sc_http_req_rate(0) gt 30 }', action: 'deny 429' };
      case 'lua': return { cond: '', action: 'lua.custom-check' };
      default: return { cond: 'always', action: '' };
    }
  };
  const openLinkModal = (from, to) => {
    const svcT = services.find(s => s.backend === to);
    const type = svcT ? 'deny' : (to === 'oauth2' || to === 'keycloak' ? 'auth' : 'route');
    const title = type === 'deny' && svcT ? `Autorisation groupe — ${svcT.name}` : `${byId[from].label} → ${byId[to].label}`;
    setPendingLink({ from, to, type, title, ...ruleDefaults(type, to) });
  };
  const changeType = (type) => setPendingLink(pl => ({ ...pl, type, ...ruleDefaults(type, pl.to) }));
  const confirmLink = () => {
    const id = 'L' + Date.now();
    setLinks(ls => [...ls, { id, from: pendingLink.from, to: pendingLink.to, type: pendingLink.type }]);
    if (setRules) setRules(rs => [...rs, { id, type: pendingLink.type, title: pendingLink.title, cond: pendingLink.cond, action: pendingLink.action, enabled: true }]);
    setPendingLink(null);
  };
  const linkColor = (t) => ({ deny: 'var(--danger)', auth: 'var(--accent)', route: 'var(--success)', redirect: 'var(--warning)', ratelimit: 'var(--warning)', lua: 'var(--danger)', header: 'var(--accent)' }[t] || 'var(--accent)');
  const linkMarker = (t) => ({ deny: 'url(#pe-arrow-danger)', route: 'url(#pe-arrow-success)', redirect: 'url(#pe-arrow-warning)', ratelimit: 'url(#pe-arrow-warning)', lua: 'url(#pe-arrow-danger)' }[t] || 'url(#pe-arrow)');

  React.useEffect(() => {
    if (!drag) return;
    const move = (e) => {
      const c = toCanvas(e.clientX, e.clientY);
      if (drag.type === 'node') {
        const w = sz(drag.id).w, h = sz(drag.id).h;
        setPos(p => ({ ...p, [drag.id]: { x: clampN(c.x - drag.dx, 0, CW - w), y: clampN(c.y - drag.dy, 0, CH - h) } }));
      } else { setTemp(c); }
    };
    const up = (e) => {
      if (drag.type === 'link') {
        const c = toCanvas(e.clientX, e.clientY);
        const target = nodes.find(n => { const p = pos[n.id]; const d = sz(n.id); return n.id !== drag.from && c.x >= p.x && c.x <= p.x + d.w && c.y >= p.y && c.y <= p.y + d.h; });
        if (target && !links.some(l => l.from === drag.from && l.to === target.id)) openLinkModal(drag.from, target.id);
      }
      setDrag(null); setTemp(null);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    return () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); };
  }, [drag, pos]);

  const editing = mode === 'edit';
  const svc = editing ? null : services.find(s => s.id === selected);
  const pathEdges = [];
  const onPath = new Set(['client', 'haproxy']);
  if (svc) {
    if (svc.viaKemp) { pathEdges.push({ from: 'client', to: 'kemp', kind: 'flow' }); pathEdges.push({ from: 'kemp', to: 'haproxy', kind: 'flow' }); onPath.add('kemp'); }
    else pathEdges.push({ from: 'client', to: 'haproxy', kind: 'flow' });
    if (!svc.bypass) {
      pathEdges.push({ from: 'haproxy', to: 'oauth2', kind: 'auth' });
      pathEdges.push({ from: 'oauth2', to: 'keycloak', kind: 'auth' });
      onPath.add('oauth2'); onPath.add('keycloak');
    }
    pathEdges.push({ from: 'haproxy', to: svc.backend, kind: svc.bypass ? 'bypass' : 'route' });
    onPath.add(svc.backend);
  }

  // anchor/path robustes : un backend de service peut ne pas avoir de noeud dans
  // arch.nodes (ex: bk_portal_web, le default_backend) -> ne pas crasher.
  const anchor = (id, side) => { const p = pos[id]; if (!p) return null; const d = sz(id); return side === 'out' ? [p.x + d.w, p.y + d.h / 2] : [p.x, p.y + d.h / 2]; };
  const path = (f, t) => {
    const a = anchor(f, 'out'), b = anchor(t, 'in');
    if (!a || !b) return null;
    const [sx, sy] = a, [tx, ty] = b;
    const dx = Math.max(40, Math.abs(tx - sx) / 2);
    return `M ${sx} ${sy} C ${sx + dx} ${sy}, ${tx - dx} ${ty}, ${tx} ${ty}`;
  };

  const allRoute = services.map(s => ({ from: 'haproxy', to: s.backend, kind: 'route' }));
  const baseEdges = [...edges, ...allRoute];
  const edgeColor = { flow: 'var(--gray-400)', auth: 'var(--accent)', route: 'var(--accent)', bypass: 'var(--warning)' };
  const toneVar = (t) => ({ accent: 'var(--accent)', warning: 'var(--warning)', success: 'var(--success)', neutral: 'var(--text-muted)' }[t] || 'var(--text-muted)');
  const toneWash = (t) => ({ accent: 'var(--accent-wash)', warning: 'var(--warning-wash)', success: 'var(--success-wash)', neutral: 'var(--neutral-wash)' }[t] || 'var(--neutral-wash)');

  const startNodeDrag = (e, id) => { if (!editing) return; e.preventDefault(); e.stopPropagation(); const c = toCanvas(e.clientX, e.clientY); setDrag({ type: 'node', id, dx: c.x - pos[id].x, dy: c.y - pos[id].y }); };
  const startLink = (e, id) => { e.preventDefault(); e.stopPropagation(); const a = anchor(id, 'out'); setTemp({ x: a[0], y: a[1] }); setDrag({ type: 'link', from: id }); };

  return (
    <div>
      {/* Toolbar */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 14, flexWrap: 'wrap' }}>
        <div style={pe.modeSeg}>
          {[['explore', 'compass', 'Parcours'], ['edit', 'pen-tool', 'Édition']].map(([id, ic, lbl]) => (
            <button key={id} onClick={() => setMode(id)} style={{ ...pe.modeBtn, ...(mode === id ? pe.modeOn : null) }}><I n={ic} />{lbl}</button>
          ))}
        </div>
        {editing
          ? <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <span style={{ fontSize: 12.5, color: 'var(--text-muted)', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <I n="info" /> Glissez les nœuds · tirez depuis la pastille <span style={{ display: 'inline-block', width: 10, height: 10, borderRadius: 999, background: 'var(--accent)' }} /> pour créer un lien
              </span>
              <Button variant="secondary" size="sm" icon={<I n="rotate-ccw" />} onClick={() => { setPos(basePos()); setLinks([]); }}>Réinitialiser</Button>
            </div>
          : <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {services.map(s => (
                <button key={s.id} onClick={() => onSelect(s.id)} style={{ ...pe.chip, ...(s.id === selected ? pe.chipOn : null) }}>{s.name}</button>
              ))}
            </div>}
      </div>

      <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
      <div style={{ flex: 1, minWidth: 0 }}>
      <div ref={wrapRef} style={{ width: '100%', overflow: 'hidden' }}>
        <div ref={innerRef} style={{ position: 'relative', width: CW, height: CH, transform: `scale(${scale})`, transformOrigin: 'top left', marginBottom: (scale - 1) * CH, background: editing ? 'radial-gradient(var(--border-subtle) 1px, transparent 1px) 0 0 / 22px 22px' : 'transparent', borderRadius: 12, userSelect: drag ? 'none' : 'auto', cursor: drag && drag.type === 'node' ? 'grabbing' : 'default' }}>
          {layout.columns.map((c) => (
            <div key={c.layer} style={{ position: 'absolute', left: c.x, top: -2, fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.05em', color: 'var(--text-faint)' }}>{LAYER_LABEL[c.layer] || c.layer}</div>
          ))}

          <svg width={CW} height={CH} style={{ position: 'absolute', inset: 0, overflow: 'visible' }}>
            <defs>
              <marker id="pe-arrow" markerWidth="9" markerHeight="9" refX="7" refY="3" orient="auto">
                <path d="M0,0 L7,3 L0,6 Z" fill="var(--accent)" />
              </marker>
              <marker id="pe-arrow-danger" markerWidth="9" markerHeight="9" refX="7" refY="3" orient="auto">
                <path d="M0,0 L7,3 L0,6 Z" fill="var(--danger)" />
              </marker>
              <marker id="pe-arrow-success" markerWidth="9" markerHeight="9" refX="7" refY="3" orient="auto">
                <path d="M0,0 L7,3 L0,6 Z" fill="var(--success)" />
              </marker>
              <marker id="pe-arrow-warning" markerWidth="9" markerHeight="9" refX="7" refY="3" orient="auto">
                <path d="M0,0 L7,3 L0,6 Z" fill="var(--warning)" />
              </marker>
            </defs>
            {baseEdges.map((e, i) => { const d = path(e.from, e.to); return d ? (
              <path key={'b' + i} d={d} fill="none" stroke="var(--border-default)" strokeWidth="1.5" opacity={svc ? 0.35 : 0.7} />
            ) : null; })}
            {svc && pathEdges.map((e, i) => { const d = path(e.from, e.to); return d ? (
              <path key={'h' + i} d={d} fill="none" stroke={edgeColor[e.kind]} strokeWidth="2.5" strokeDasharray={e.kind === 'bypass' ? '6 5' : '5 5'} className="pe-flow" />
            ) : null; })}
            {/* custom policy links */}
            {links.map(l => (byId[l.from] && byId[l.to]) ? (
              <path key={l.id} d={path(l.from, l.to)} fill="none" stroke={linkColor(l.type)}
                strokeWidth={hoverId === l.id ? 4.5 : 2.5} opacity={hoverId && hoverId !== l.id ? 0.35 : 1}
                markerEnd={linkMarker(l.type)} style={{ cursor: 'pointer', transition: 'stroke-width .12s ease, opacity .12s ease' }}
                onMouseEnter={() => setHoverId(l.id)} onMouseLeave={() => setHoverId(null)} />
            ) : null)}
            {/* temp link while drawing */}
            {drag && drag.type === 'link' && temp && (
              <path d={`M ${anchor(drag.from, 'out')[0]} ${anchor(drag.from, 'out')[1]} L ${temp.x} ${temp.y}`} fill="none" stroke="var(--accent)" strokeWidth="2" strokeDasharray="4 4" />
            )}
          </svg>

          {/* delete buttons for custom links (edit mode) */}
          {editing && links.map(l => {
            if (!byId[l.from] || !byId[l.to]) return null;
            const [sx, sy] = anchor(l.from, 'out'); const [tx, ty] = anchor(l.to, 'in');
            const mx = (sx + tx) / 2, my = (sy + ty) / 2;
            return (
              <button key={l.id} onClick={() => { setLinks(ls => ls.filter(x => x.id !== l.id)); if (setRules) setRules(rs => rs.filter(x => x.id !== l.id)); }} title="Supprimer le lien"
                style={{ position: 'absolute', left: mx - 11, top: my - 11, width: 22, height: 22, borderRadius: 999, border: '1px solid var(--border-default)', background: 'var(--surface-card)', color: 'var(--danger)', cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', boxShadow: 'var(--shadow-sm)', padding: 0 }}>
                <I n="x" />
              </button>
            );
          })}

          {nodes.map(n => {
            const p = pos[n.id];
            const d = sz(n.id);
            const active = !svc || onPath.has(n.id);
            return (
              <div key={n.id} onPointerDown={(e) => startNodeDrag(e, n.id)} style={{
                position: 'absolute', left: p.x, top: p.y, width: d.w, height: d.h, boxSizing: 'border-box',
                display: 'flex', alignItems: 'center', gap: 10, padding: '0 14px',
                background: 'var(--surface-card)', border: `1.5px solid ${active && svc && onPath.has(n.id) ? toneVar(n.tone) : 'var(--border-subtle)'}`,
                borderRadius: 'var(--radius-md)', boxShadow: active ? (editing ? 'var(--shadow-md)' : 'var(--shadow-sm)') : 'none',
                opacity: active ? 1 : 0.4, transition: drag ? 'none' : 'opacity .15s ease, border-color .15s ease',
                cursor: editing ? (drag && drag.id === n.id ? 'grabbing' : 'grab') : 'default',
              }}>
                <span style={{ width: 30, height: 30, flex: '0 0 auto', borderRadius: 8, background: toneWash(n.tone), color: toneVar(n.tone), display: 'flex', alignItems: 'center', justifyContent: 'center' }}><I n={n.icon} /></span>
                <span style={{ minWidth: 0 }}>
                  <span style={{ display: 'block', fontWeight: 600, fontSize: 13.5, color: 'var(--text-strong)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{n.label}</span>
                  <span style={{ display: 'block', fontFamily: n.layer === 'Backends' ? 'var(--font-mono)' : 'var(--font-sans)', fontSize: 11.5, color: 'var(--text-muted)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{n.sub}</span>
                </span>
                {editing && (
                  <span onPointerDown={(e) => startLink(e, n.id)} title="Tirer un lien"
                    style={{ position: 'absolute', right: -7, top: '50%', marginTop: -7, width: 14, height: 14, borderRadius: 999, background: 'var(--accent)', border: '2px solid var(--surface-card)', cursor: 'crosshair', boxShadow: 'var(--shadow-sm)' }} />
                )}
              </div>
            );
          })}
        </div>
      </div>

      {svc && (
        <div style={pe.legend}>
          <span style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{svc.name}</span>
          <span style={pe.dot}>·</span>
          <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-muted)', fontSize: 12.5 }}>{svc.host}</span>
          <span style={pe.dot}>→</span>
          {window.PortalAdminDesignSystem_d1545d.Badge({ tone: svc.bypass ? 'warning' : 'accent', children: svc.enforce })}
          <span style={pe.dot}>→</span>
          {window.PortalAdminDesignSystem_d1545d.Badge({ tone: (svc.authzGroups || []).length ? 'neutral' : 'warning', children: svc.authz })}
          <span style={pe.dot}>→</span>
          <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--success-text)', fontSize: 12.5 }}>{(nodes.find(n => n.id === svc.backend) || {}).sub || svc.backend}</span>
        </div>
      )}
      {editing && links.length > 0 && (
        <p style={{ margin: '14px 0 0', fontSize: 13, color: 'var(--text-muted)' }}>{links.length} lien(s) de politique personnalisé(s) — ajoutés au pipeline & enregistrés localement.</p>
      )}
      </div>
      <aside style={pe.rulePanel}>
        <div style={pe.rulePanelHead}>Règles évaluées <span style={{ color: 'var(--text-faint)', fontWeight: 500 }}>({rules ? rules.length : 0})</span></div>
        <div style={{ display: 'flex', flexDirection: 'column', maxHeight: 440, overflowY: 'auto' }}>
          {(rules || []).map((r, i) => {
            const hasLink = links.some(l => l.id === r.id);
            const on = hoverId === r.id;
            return (
              <div key={r.id} onMouseEnter={() => setHoverId(r.id)} onMouseLeave={() => setHoverId(null)}
                style={{ ...pe.ruleRow, background: on ? 'var(--surface-selected)' : 'transparent', opacity: r.enabled ? 1 : 0.5 }}>
                <span style={{ ...pe.ruleDot, background: linkColor(r.type) }} />
                <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--text-faint)', width: 14, flex: '0 0 auto' }}>{i + 1}</span>
                <span style={{ flex: 1, minWidth: 0, fontSize: 12.5, color: 'var(--text-strong)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{r.title}</span>
                {hasLink && <span title="Lié à un lien du canvas" style={{ color: 'var(--accent)', display: 'inline-flex', flex: '0 0 auto' }}><I n="git-branch" /></span>}
              </div>
            );
          })}
        </div>
        <div style={pe.rulePanelFoot}>Survolez une règle pour localiser son lien sur le canvas.</div>
      </aside>
      </div>

      {pendingLink && (
        <Dialog title="Nouveau lien de politique" onClose={() => setPendingLink(null)} width={440}
          footer={<>
            <Button variant="secondary" onClick={() => setPendingLink(null)}>Annuler</Button>
            <Button variant="primary" onClick={confirmLink}>Créer la règle</Button>
          </>}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13, color: 'var(--text-muted)' }}>
              <Badge tone="neutral">{byId[pendingLink.from].label}</Badge>
              <I n="arrow-right" />
              <Badge tone="neutral">{byId[pendingLink.to].label}</Badge>
            </div>
            <Field label="Type de politique">
              <Select value={pendingLink.type} onChange={e => changeType(e.target.value)}
                options={[{ value: 'auth', label: 'Auth-request' }, { value: 'deny', label: 'Deny (autorisation groupe)' }, { value: 'lua', label: 'Script Lua' }, { value: 'route', label: 'Use_backend (routage)' }, { value: 'redirect', label: 'Redirect' }, { value: 'ratelimit', label: 'Rate-limit' }]} />
            </Field>
            <Field label="Intitulé" required>
              <Input value={pendingLink.title} onChange={e => setPendingLink({ ...pendingLink, title: e.target.value })} />
            </Field>
            <Field label="Condition (si)">
              <Input mono value={pendingLink.cond} onChange={e => setPendingLink({ ...pendingLink, cond: e.target.value })} />
            </Field>
            <Field label="Action (alors)">
              <Input mono value={pendingLink.action} onChange={e => setPendingLink({ ...pendingLink, action: e.target.value })} />
            </Field>
            <p style={{ margin: 0, fontSize: 12, color: 'var(--text-muted)' }}>La règle est ajoutée au pipeline et prise en compte par l’inspecteur de requête.</p>
          </div>
        </Dialog>
      )}
    </div>
  );
}

function PolicyChain({ rules, setRules }) {
  const { Badge, Button, IconButton, Menu, Dialog, Field, Input, Select, Checkbox } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const [editing, setEditing] = React.useState(null);
  const [dragId, setDragId] = React.useState(null);
  const [overId, setOverId] = React.useState(null);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const move = (id, dir) => setRules(rs => {
    const i = rs.findIndex(r => r.id === id); const j = i + dir;
    if (j < 0 || j >= rs.length) return rs;
    const copy = rs.slice(); const [it] = copy.splice(i, 1); copy.splice(j, 0, it); return copy;
  });
  const onDrop = (targetId) => setRules(rs => {
    if (dragId == null || dragId === targetId) return rs;
    const from = rs.findIndex(r => r.id === dragId); const to = rs.findIndex(r => r.id === targetId);
    const copy = rs.slice(); const [it] = copy.splice(from, 1); copy.splice(to, 0, it); return copy;
  });
  const openEdit = (rule) => setEditing(rule ? { ...rule } : { id: 'new-' + Date.now(), type: 'deny', title: '', cond: 'always', action: 'deny 403', enabled: true, isNew: true });
  const saveEdit = () => {
    setRules(rs => editing.isNew ? [...rs, { ...editing, isNew: undefined }] : rs.map(r => r.id === editing.id ? editing : r));
    setEditing(null);
  };

  const meta = {
    redirect: { tone: 'accent', label: 'REDIRECT', icon: 'corner-up-right' },
    ratelimit: { tone: 'warning', label: 'RATE-LIMIT', icon: 'gauge' },
    auth: { tone: 'accent', label: 'AUTH-REQUEST', icon: 'shield-check' },
    deny: { tone: 'danger', label: 'DENY', icon: 'ban' },
    header: { tone: 'accent', label: 'HEADER', icon: 'heading' },
    lua: { tone: 'danger', label: 'LUA', icon: 'file-code-2' },
    route: { tone: 'success', label: 'USE_BACKEND', icon: 'git-branch' },
  };
  const toggle = (id) => setRules(rs => rs.map(r => r.id === id ? { ...r, enabled: !r.enabled } : r));

  return (
    <div style={{ maxWidth: 860 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 14 }}>
        <p style={{ margin: 0, fontSize: 13, color: 'var(--text-muted)' }}>
          Ordre d'évaluation HAProxy — chaque requête traverse la chaîne de haut en bas. {rules.filter(r => r.enabled).length}/{rules.length} règles actives.
        </p>
        <Button variant="secondary" size="sm" icon={<I n="plus" />} onClick={() => openEdit(null)}>Ajouter une règle</Button>
      </div>

      <div>
        {rules.map((r, i) => {
          const m = meta[r.type];
          const last = i === rules.length - 1;
          return (
            <div key={r.id} style={{ display: 'flex', gap: 14 }}
              draggable
              onDragStart={() => setDragId(r.id)}
              onDragEnd={() => { setDragId(null); setOverId(null); }}
              onDragOver={(e) => { e.preventDefault(); if (overId !== r.id) setOverId(r.id); }}
              onDrop={() => { onDrop(r.id); setOverId(null); }}>
              {/* rail */}
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', flex: '0 0 auto' }}>
                <div style={{ ...pe.order, background: r.enabled ? toneVarOf(m.tone) : 'var(--gray-300)' }}>{i + 1}</div>
                {!last && <div style={{ flex: 1, width: 2, background: 'var(--border-default)', minHeight: 14 }} />}
              </div>
              {/* card */}
              <div style={{ ...pe.rule, opacity: dragId === r.id ? 0.4 : (r.enabled ? 1 : 0.55), marginBottom: last ? 0 : 12, borderColor: overId === r.id ? 'var(--accent)' : 'var(--border-subtle)', boxShadow: overId === r.id ? 'var(--shadow-md)' : 'var(--shadow-xs)' }}>
                <span style={{ color: 'var(--text-faint)', cursor: 'grab', display: 'inline-flex' }}><I n="grip-vertical" /></span>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 6 }}>
                    <Badge tone={m.tone} solid icon={<I n={m.icon} />}>{m.label}</Badge>
                    <span style={{ fontWeight: 600, color: 'var(--text-strong)', fontSize: 14 }}>{r.title}</span>
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', fontSize: 12.5 }}>
                    <span style={{ color: 'var(--text-muted)' }}>si</span>
                    <code style={pe.code}>{r.cond}</code>
                    <span style={{ color: 'var(--text-muted)' }}>→</span>
                    <code style={{ ...pe.code, color: 'var(--text-strong)' }}>{r.action}</code>
                  </div>
                </div>
                <Toggle on={r.enabled} onChange={() => toggle(r.id)} />
                <Menu align="right" trigger={<IconButton label="Actions"><I n="more-vertical" /></IconButton>}
                  items={[
                    { label: 'Modifier la règle', icon: <I n="pencil" />, onClick: () => openEdit(r) },
                    { label: 'Monter', icon: <I n="arrow-up" />, onClick: () => move(r.id, -1) },
                    { label: 'Descendre', icon: <I n="arrow-down" />, onClick: () => move(r.id, 1) },
                    { separator: true },
                    { label: 'Supprimer', icon: <I n="trash-2" />, danger: true, onClick: () => setRules(rs => rs.filter(x => x.id !== r.id)) },
                  ]} />
              </div>
            </div>
          );
        })}
      </div>

      {editing && (
        <Dialog title={editing.isNew ? 'Nouvelle règle' : 'Modifier la règle'} onClose={() => setEditing(null)}
          footer={<>
            <Button variant="secondary" onClick={() => setEditing(null)}>Annuler</Button>
            <Button variant="primary" onClick={saveEdit}>Enregistrer</Button>
          </>}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <Field label="Intitulé" required>
              <Input value={editing.title} onChange={e => setEditing({ ...editing, title: e.target.value })} placeholder="ex. Autorisation groupe — Guacamole" />
            </Field>
            <Field label="Type">
              <Select value={editing.type} onChange={e => setEditing({ ...editing, type: e.target.value })}
                options={[{ value: 'redirect', label: 'Redirect' }, { value: 'ratelimit', label: 'Rate-limit' }, { value: 'auth', label: 'Auth-request' }, { value: 'header', label: 'Set/Del-header' }, { value: 'deny', label: 'Deny (autorisation)' }, { value: 'lua', label: 'Script Lua' }, { value: 'route', label: 'Use_backend' }]} />
            </Field>
            <Field label="Condition (si)" hint="ACL HAProxy évaluée pour déclencher la règle.">
              <Input mono value={editing.cond} onChange={e => setEditing({ ...editing, cond: e.target.value })} />
            </Field>
            <Field label="Action (alors)">
              <Input mono value={editing.action} onChange={e => setEditing({ ...editing, action: e.target.value })} />
            </Field>
            <Checkbox label="Règle active" checked={editing.enabled} onChange={e => setEditing({ ...editing, enabled: e.target.checked })} />
          </div>
        </Dialog>
      )}
    </div>
  );
}

function toneVarOf(t) { return ({ accent: 'var(--accent)', warning: 'var(--warning)', success: 'var(--success)', danger: 'var(--danger)', neutral: 'var(--text-muted)' }[t] || 'var(--text-muted)'); }

function directiveFor(r) {
  const c = r.cond && r.cond !== 'always' ? ` if ${r.cond}` : '';
  if (r.type === 'route') return `    ${r.action}${c}`;
  if (r.type === 'redirect') return `    http-request ${r.action}${c}`;
  if (r.type === 'lua') return `    http-request ${r.action}${c}`;
  if (r.type === 'header') return `    http-request ${r.action}${c}`;
  if (r.type === 'deny' || r.type === 'ratelimit') {
    const m = /(\d{3})/.exec(r.action); const code = m ? m[1] : '403';
    return `    http-request deny deny_status ${code}${c}`;
  }
  return `    http-request ${r.action}${c}`;
}
function genObjectAcl(o) {
  switch (o.type) {
    case 'ip': case 'subnet': return `    acl ${o.name} src ${o.value}`;
    case 'fqdn': return `    acl ${o.name} hdr(host) -i ${o.value}`;
    case 'url': return `    acl ${o.name} path_beg ${o.value}`;
    case 'header': return `    acl ${o.name} req.hdr(${o.value}) -m found`;
    case 'alias': return `    acl ${o.name} ${o.value}`;
    case 'lua': return `    # lua-load ${o.value}  (section global)`;
    default: return `    acl ${o.name} ${o.value}`;
  }
}
function genHaproxy(rules, objects) {
  const L = [];
  L.push('# Généré par le Moteur de politiques — Portail (exemple)');
  L.push(`# ${rules.length} règle(s) · ${(objects || []).length} objet(s) · ${new Date().toISOString().slice(0, 10)}`);
  L.push('');
  L.push('frontend fe_portail');
  L.push('    bind *:443 ssl crt /etc/haproxy/certs/');
  L.push('    mode http');
  if (objects && objects.length) {
    L.push('');
    L.push('    # Objets / ACL');
    objects.forEach(o => L.push(`${genObjectAcl(o)}${o.note ? '  # ' + o.note : ''}`));
  }
  L.push('');
  L.push('    # Pipeline — ordre d’évaluation');
  rules.forEach((r, i) => {
    L.push(`    # ${i + 1}. ${r.title} [${r.type}]${r.enabled ? '' : '  (désactivée)'}`);
    const d = directiveFor(r);
    L.push(r.enabled ? d : '    # ' + d.trim());
  });
  return L.join('\n');
}
function genJSON(rules, objects) {
  let canvas = {};
  try { canvas = JSON.parse(localStorage.getItem('pa-arch-canvas-v1')) || {}; } catch (e) {}
  return JSON.stringify({
    version: 1, generatedAt: new Date().toISOString(),
    objects: (objects || []).map(o => ({ id: o.id, name: o.name, type: o.type, value: o.value, note: o.note })),
    rules: rules.map((r, i) => ({ order: i + 1, id: r.id, type: r.type, title: r.title, cond: r.cond, action: r.action, enabled: r.enabled })),
    canvas,
  }, null, 2);
}

const OBJ_META = {
  ip: { tone: 'accent', icon: 'square-dot', label: 'IP' },
  subnet: { tone: 'accent', icon: 'network', label: 'SUBNET' },
  fqdn: { tone: 'success', icon: 'globe', label: 'FQDN' },
  url: { tone: 'warning', icon: 'link-2', label: 'URL' },
  header: { tone: 'accent', icon: 'heading', label: 'HEADER' },
  alias: { tone: 'neutral', icon: 'tags', label: 'ALIAS' },
  lua: { tone: 'danger', icon: 'file-code-2', label: 'LUA' },
};

function ObjectsView({ objects, setObjects }) {
  const { Button, IconButton, Badge } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const [editing, setEditing] = React.useState(null);
  const [filter, setFilter] = React.useState('all');
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const openEdit = (o) => setEditing(o ? { ...o } : { id: 'o-' + Date.now(), type: 'fqdn', name: '', value: '', note: '', isNew: true });
  const save = () => { setObjects(os => editing.isNew ? [...os, { ...editing, isNew: undefined }] : os.map(o => o.id === editing.id ? editing : o)); setEditing(null); };
  const types = ['all', 'ip', 'subnet', 'fqdn', 'url', 'header', 'alias', 'lua'];
  const shown = filter === 'all' ? objects : objects.filter(o => o.type === filter);

  return (
    <div style={{ maxWidth: 920 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 14, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {types.map(t => (
            <button key={t} onClick={() => setFilter(t)} style={{ ...pe.chip, padding: '5px 11px', fontSize: 12.5, ...(filter === t ? pe.chipOn : null) }}>
              {t === 'all' ? 'Tous' : OBJ_META[t].label}
            </button>
          ))}
        </div>
        <Button variant="secondary" size="sm" icon={<I n="plus" />} onClick={() => openEdit(null)}>Ajouter un objet</Button>
      </div>

      <div style={pe.objCard}>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>{['Nom', 'Type', 'Valeur', 'Description', ''].map((h, i) => <th key={i} style={{ ...pe.objTh, textAlign: i === 4 ? 'right' : 'left' }}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {shown.map(o => {
              const m = OBJ_META[o.type];
              return (
                <tr key={o.id} onMouseEnter={e => e.currentTarget.style.background = 'var(--surface-hover)'} onMouseLeave={e => e.currentTarget.style.background = 'transparent'}>
                  <td style={pe.objTd}><span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--text-strong)', fontSize: 13 }}>{o.name}</span></td>
                  <td style={pe.objTd}><Badge tone={m.tone} solid icon={<I n={m.icon} />}>{m.label}</Badge></td>
                  <td style={pe.objTd}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 12.5, color: 'var(--text-body)' }}>{o.value}</span></td>
                  <td style={pe.objTd}><span style={{ fontSize: 13, color: 'var(--text-muted)' }}>{o.note}</span></td>
                  <td style={{ ...pe.objTd, textAlign: 'right' }}>
                    <span style={{ display: 'inline-flex', gap: 4 }}>
                      <IconButton label="Modifier" onClick={() => openEdit(o)}><I n="pencil" /></IconButton>
                      <IconButton label="Supprimer" variant="danger" onClick={() => setObjects(os => os.filter(x => x.id !== o.id))}><I n="trash-2" /></IconButton>
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {editing && <ObjectModal obj={editing} setObj={setEditing} onSave={save} />}
    </div>
  );
}

function ObjectModal({ obj, setObj, onSave }) {
  const { Dialog, Button, Field, Input, Select } = window.PortalAdminDesignSystem_d1545d;
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });
  const hint = { ip: '10.0.0.1', subnet: '10.0.0.0/24', fqdn: 'service.example.com', url: '/chemin/', header: 'X-Auth-Request-User', alias: 'obj_a obj_b obj_c', lua: '/etc/haproxy/script.lua' }[obj.type];
  return (
    <Dialog title={obj.isNew ? 'Nouvel objet' : 'Modifier l’objet'} onClose={() => setObj(null)}
      footer={<>
        <Button variant="secondary" onClick={() => setObj(null)}>Annuler</Button>
        <Button variant="primary" onClick={onSave}>Enregistrer</Button>
      </>}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        <Field label="Type">
          <Select value={obj.type} onChange={e => setObj({ ...obj, type: e.target.value })}
            options={[{ value: 'ip', label: 'IP' }, { value: 'subnet', label: 'Subnet (CIDR)' }, { value: 'fqdn', label: 'FQDN' }, { value: 'url', label: 'URL / chemin' }, { value: 'header', label: 'En-tête HTTP' }, { value: 'alias', label: 'Alias (groupe)' }, { value: 'lua', label: 'Script Lua' }]} />
        </Field>
        <Field label="Nom" required hint="Identifiant ACL (sans espace).">
          <Input mono value={obj.name} onChange={e => setObj({ ...obj, name: e.target.value })} placeholder="ex. fqdn_portail" />
        </Field>
        <Field label="Valeur" required hint={obj.type === 'alias' ? 'Noms d’objets séparés par un espace.' : `ex. ${hint}`}>
          <Input mono value={obj.value} onChange={e => setObj({ ...obj, value: e.target.value })} placeholder={hint} />
        </Field>
        <Field label="Description">
          <Input value={obj.note} onChange={e => setObj({ ...obj, note: e.target.value })} />
        </Field>
      </div>
    </Dialog>
  );
}

function validateHaproxy(rules, objects) {
  const errs = [];
  const names = (objects || []).map(o => o.name);
  names.filter((n, i) => n && names.indexOf(n) !== i).forEach(n => errs.push(`parsing [haproxy.cfg:acl] : duplicate acl name '${n}'`));
  (objects || []).forEach(o => { if (!o.name || /\s/.test(o.name)) errs.push(`parsing [haproxy.cfg:acl] : invalid acl name '${o.name || '(vide)'}'`); });
  (objects || []).filter(o => o.type === 'alias').forEach(o => {
    (o.value || '').split(/\s+/).filter(Boolean).forEach(m => { if (!names.includes(m) && !m.startsWith('/')) errs.push(`acl '${o.name}' : référence un ACL inconnu '${m}'`); });
  });
  (rules || []).forEach((r, i) => {
    if (!r.title) errs.push(`http-request rule ${i + 1} : description manquante`);
    if (!r.action) errs.push(`http-request rule ${i + 1} ('${r.title || '?'}') : action vide`);
  });
  if (!(rules || []).some(r => r.type === 'route' && r.enabled)) errs.push("aucune règle use_backend / default_backend active");
  const head = [
    '$ haproxy -c -f /etc/haproxy/haproxy.cfg',
    '[NOTICE]   (1) : haproxy version is 2.8.5-1',
    '[NOTICE]   (1) : path to executable is /usr/sbin/haproxy',
  ];
  if (!errs.length) return { ok: true, out: [...head, '', 'Configuration file is valid'].join('\n') };
  const body = errs.map(e => `[ALERT]    (1) : config : ${e}`);
  return { ok: false, out: [...head, '', ...body, '', '[ALERT]    (1) : Error(s) found in configuration file : /etc/haproxy/haproxy.cfg', '[ALERT]    (1) : Fatal errors found in configuration.'].join('\n') };
}

function ConfigModal({ rules, objects, onClose, onImport }) {
  const { Dialog, Button, Banner } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const [section, setSection] = React.useState('export');
  const [fmt, setFmt] = React.useState('haproxy');
  const [copied, setCopied] = React.useState(false);
  const [importText, setImportText] = React.useState('');
  const [err, setErr] = React.useState(null);
  const [check, setCheck] = React.useState(null);
  const text = fmt === 'haproxy' ? genHaproxy(rules, objects) : genJSON(rules, objects);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const runCheck = () => setCheck(validateHaproxy(rules, objects));
  const setFormat = (id) => { setFmt(id); setCheck(null); };
  const downloadBlocked = fmt === 'haproxy' && !(check && check.ok);

  const copy = () => { try { navigator.clipboard && navigator.clipboard.writeText(text); } catch (e) {} setCopied(true); setTimeout(() => setCopied(false), 1500); };
  const download = () => { const blob = new Blob([text], { type: 'text/plain' }); const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = fmt === 'haproxy' ? 'haproxy.cfg' : 'policies.json'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); };
  const onFile = (e) => { const f = e.target.files[0]; if (!f) return; const r = new FileReader(); r.onload = () => { setImportText(String(r.result)); setErr(null); }; r.readAsText(f); };
  const apply = () => {
    let cfg; try { cfg = JSON.parse(importText); } catch (e) { setErr('JSON invalide : ' + e.message); return; }
    if (!cfg || !Array.isArray(cfg.rules)) { setErr('Le fichier ne contient pas de tableau « rules ».'); return; }
    onImport(cfg);
  };

  const footer = section === 'export'
    ? <>
        <Button variant="secondary" onClick={onClose}>Fermer</Button>
        <Button variant="secondary" icon={<I n={copied ? 'check' : 'copy'} />} onClick={copy}>{copied ? 'Copié' : 'Copier'}</Button>
        <Button variant="primary" icon={<I n="download" />} onClick={download} disabled={downloadBlocked}>Télécharger</Button>
      </>
    : <>
        <Button variant="secondary" onClick={onClose}>Annuler</Button>
        <Button variant="primary" icon={<I n="upload" />} onClick={apply} disabled={!importText.trim()}>Importer dans l'éditeur</Button>
      </>;

  return (
    <Dialog title="Configuration des politiques" width={680} onClose={onClose} footer={footer}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={pe.modeSeg}>
          {[['export', 'download', 'Exporter'], ['import', 'upload', 'Importer']].map(([id, ic, lbl]) => (
            <button key={id} onClick={() => setSection(id)} style={{ ...pe.modeBtn, ...(section === id ? pe.modeOn : null) }}><I n={ic} />{lbl}</button>
          ))}
        </div>

        {section === 'export' ? (
          <React.Fragment>
            <div style={pe.modeSeg}>
              {[['haproxy', 'file-code', 'haproxy.cfg'], ['json', 'braces', 'JSON']].map(([id, ic, lbl]) => (
                <button key={id} onClick={() => setFormat(id)} style={{ ...pe.modeBtn, ...(fmt === id ? pe.modeOn : null) }}><I n={ic} />{lbl}</button>
              ))}
            </div>
            <pre style={{ background: '#0B1220', color: '#CBD5E1', fontFamily: 'var(--font-mono)', fontSize: 12, lineHeight: 1.6, padding: '14px 16px', borderRadius: 8, maxHeight: 260, overflow: 'auto', whiteSpace: 'pre', margin: 0 }}>{text}</pre>
            {fmt === 'haproxy' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <Button variant="secondary" size="sm" icon={<I n="terminal" />} onClick={runCheck}>Valider (haproxy -c -f)</Button>
                  {check && (
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5, fontWeight: 600, color: check.ok ? 'var(--success-text)' : 'var(--danger-text)' }}>
                      <I n={check.ok ? 'check-circle' : 'x-circle'} />{check.ok ? 'Configuration valide' : 'Configuration invalide'}
                    </span>
                  )}
                  {!check && <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>Validation requise avant téléchargement</span>}
                </div>
                {check && (
                  <pre style={{ background: check.ok ? 'var(--success-wash)' : 'var(--danger-wash)', color: check.ok ? 'var(--success-text)' : 'var(--danger-text)', border: `1px solid ${check.ok ? 'var(--green-100)' : 'var(--red-100)'}`, fontFamily: 'var(--font-mono)', fontSize: 11.5, lineHeight: 1.6, padding: '12px 14px', borderRadius: 8, maxHeight: 180, overflow: 'auto', whiteSpace: 'pre-wrap', margin: 0 }}>{check.out}</pre>
                )}
              </div>
            )}
          </React.Fragment>
        ) : (
          <React.Fragment>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-muted)' }}>Importez un fichier <code style={{ fontFamily: 'var(--font-mono)' }}>policies.json</code> précédemment exporté. Les règles et la disposition du canvas seront remplacées.</p>
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, alignSelf: 'flex-start', padding: '7px 12px', border: '1px solid var(--border-default)', borderRadius: 'var(--radius-md)', background: 'var(--surface-card)', cursor: 'pointer', fontSize: 13, fontWeight: 500, color: 'var(--text-body)' }}>
              <I n="file-up" /> Choisir un fichier…
              <input type="file" accept=".json,application/json" onChange={onFile} style={{ display: 'none' }} />
            </label>
            <textarea value={importText} onChange={e => { setImportText(e.target.value); setErr(null); }} placeholder="… ou collez le JSON ici" spellCheck={false}
              style={{ width: '100%', boxSizing: 'border-box', minHeight: 170, fontFamily: 'var(--font-mono)', fontSize: 12, lineHeight: 1.6, padding: '12px 14px', border: '1px solid var(--border-default)', borderRadius: 8, resize: 'vertical', color: 'var(--text-strong)' }} />
            {err && <Banner tone="error">{err}</Banner>}
          </React.Fragment>
        )}
      </div>
    </Dialog>
  );
}

/* --- Proposition de modification : matrice d'accès (groupes par service) ---
   Calque exact du contrat backend POST /api/policy : on édite la matrice,
   on PRÉVISUALISE un diff + un extrait d'inventaire Ansible. Rien n'est appliqué
   (pas de reload du reverse-proxy) ; l'application se fait hors UI via l'inventaire. */
const SVC_SLUG = { portal: 'portail', guac: 'guacamole', vault: 'vaultwarden', linshare: 'linshare', pingvin: 'pingvin', tailnet: 'vpn', intranet: 'intranet', mss: 'mss' };
const svcSlug = (s) => SVC_SLUG[s.id] || s.id;
function buildAccessMatrix(services) {
  const m = {};
  services.forEach(s => { const g = s.authzGroups || []; m[svcSlug(s)] = { enforced: !s.bypass, user_groups: g.filter(x => /USER/i.test(x)), admin_groups: g.filter(x => /ADMIN/i.test(x)) }; });
  return m;
}
function cloneMatrix(m) { const o = {}; Object.keys(m).forEach(k => { o[k] = { enforced: m[k].enforced, user_groups: [...m[k].user_groups], admin_groups: [...m[k].admin_groups] }; }); return o; }
// Le diff + l'inventoryYaml sont calculés côté SERVEUR (POST /api/policy), plus de
// mime client : la proposition affichée est la réponse backend autoritative.

function MatrixCell({ m }) {
  if (!m) return <span style={{ color: 'var(--text-faint)' }}>—</span>;
  const line = (k, v) => <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--text-body)' }}>{k}: {Array.isArray(v) ? '[' + v.join(', ') + ']' : String(v)}</div>;
  return <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>{line('enforced', m.enforced)}{line('user', m.user_groups)}{line('admin', m.admin_groups)}</div>;
}

function ProposalModal({ manifest, onClose }) {
  const { Dialog, Button, Badge, Select } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const services = manifest.arch.services;
  const nameBySlug = {}; services.forEach(s => { nameBySlug[svcSlug(s)] = s.name; });
  const baseline = React.useMemo(() => buildAccessMatrix(services), [manifest]);
  const [matrix, setMatrix] = React.useState(() => cloneMatrix(baseline));
  const [phase, setPhase] = React.useState('edit');
  const [result, setResult] = React.useState(null);
  const [copied, setCopied] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [err, setErr] = React.useState(null);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const knownGroups = React.useMemo(() => {
    const set = new Set();
    services.forEach(s => (s.authzGroups || []).forEach(g => set.add(g)));
    (manifest.simUsers || []).forEach(u => (u.groups || []).forEach(g => set.add(g)));
    return [...set].sort();
  }, [manifest]);

  const setSvc = (slug, patch) => setMatrix(m => ({ ...m, [slug]: { ...m[slug], ...patch } }));
  const addGroup = (slug, kind, g) => { if (g) setSvc(slug, { [kind]: [...matrix[slug][kind], g] }); };
  const removeGroup = (slug, kind, g) => setSvc(slug, { [kind]: matrix[slug][kind].filter(x => x !== g) });
  // Proposition RÉELLE : POST /api/policy (le serveur calcule le diff vs l'état
  // courant + l'extrait d'inventaire, valide la matrice, n'applique rien).
  const preview = () => {
    setBusy(true); setErr(null);
    window.PortalAPI.api('/api/policy',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ accessMatrix: matrix }) })
      .then(r => r.json().catch(() => ({})).then(d => ({ ok: r.ok, d })))
      .then(({ ok, d }) => {
        setBusy(false);
        if (!ok) { setErr((d && d.error) || 'Proposition refusée par le serveur'); return; }
        setResult(d); setPhase('preview');
      })
      .catch(() => { setBusy(false); setErr('Serveur /api/policy indisponible'); });
  };
  const copyYaml = () => { try { navigator.clipboard && navigator.clipboard.writeText(result.inventoryYaml); } catch (e) {} setCopied(true); setTimeout(() => setCopied(false), 1500); };

  const groupChips = (slug, kind) => {
    const remaining = knownGroups.filter(g => !matrix[slug][kind].includes(g));
    return (
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
        {matrix[slug][kind].map(g => (
          <span key={g} style={pm.chip}><span style={{ fontFamily: 'var(--font-mono)' }}>{g}</span><button onClick={() => removeGroup(slug, kind, g)} style={pm.chipX} title="Retirer"><I n="x" /></button></span>
        ))}
        {remaining.length > 0 && (
          <div style={{ width: 210 }}>
            <Select value="" onChange={e => addGroup(slug, kind, e.target.value)} options={[{ value: '', label: '+ ajouter un groupe' }, ...remaining.map(g => ({ value: g, label: g }))]} />
          </div>
        )}
        {matrix[slug][kind].length === 0 && remaining.length === 0 && <span style={{ fontSize: 12, color: 'var(--text-faint)' }}>aucun</span>}
      </div>
    );
  };

  const editFooter = <React.Fragment>
    {err && <span style={{ color: 'var(--danger)', fontSize: 12.5, marginRight: 'auto' }}>{err}</span>}
    <Button variant="secondary" onClick={onClose}>Annuler</Button>
    <Button variant="primary" icon={<I n="git-compare" />} onClick={preview} disabled={busy}>{busy ? 'Calcul serveur…' : 'Prévisualiser le diff'}</Button>
  </React.Fragment>;
  const previewFooter = <React.Fragment>
    <Button variant="secondary" icon={<I n="arrow-left" />} onClick={() => setPhase('edit')}>Retour à l'édition</Button>
    <Button variant="secondary" icon={<I n={copied ? 'check' : 'copy'} />} onClick={copyYaml}>{copied ? 'Copié' : "Copier l'inventaire"}</Button>
    <Button variant="primary" onClick={onClose}>Fermer</Button>
  </React.Fragment>;

  return (
    <Dialog title="Proposer une modification — matrice d'accès" width={720} onClose={onClose} footer={phase === 'edit' ? editFooter : previewFooter}>
      {phase === 'edit' ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={pm.banner}><I n="git-pull-request-arrow" /><span>L'édition produit une <strong>proposition</strong> (POST <code style={pm.code}>/api/policy</code>) : un diff + un extrait d'inventaire à réviser. <strong>Aucune application directe</strong> au reverse-proxy.</span></div>
          {services.map(s => {
            const slug = svcSlug(s); const m = matrix[slug];
            return (
              <div key={slug} style={pm.svc}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <span style={{ fontWeight: 600, color: 'var(--text-strong)', fontSize: 14 }}>{s.name}</span>
                  <code style={pm.code}>{slug}</code>
                  <span style={{ marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 12.5, color: 'var(--text-muted)' }}>enforced <Toggle on={m.enforced} onChange={(v) => setSvc(slug, { enforced: v })} /></span>
                </div>
                <div style={{ opacity: m.enforced ? 1 : 0.45, pointerEvents: m.enforced ? 'auto' : 'none', display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10 }}>
                  <div style={pm.row}><span style={pm.kind}>user_groups</span>{groupChips(slug, 'user_groups')}</div>
                  <div style={pm.row}><span style={pm.kind}>admin_groups</span>{groupChips(slug, 'admin_groups')}</div>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={pm.banner}><I n="info" /><span><strong>Proposition — à réviser et appliquer via l'inventaire Ansible, hors UI.</strong> Réponse serveur en lecture seule, aucune application.</span></div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <Badge tone="accent" solid>proposal: true</Badge>
            <Badge tone="neutral">applied: false</Badge>
            <Badge tone={result.changeCount ? 'warning' : 'neutral'} solid>{result.changeCount} changement(s)</Badge>
          </div>
          {result.changeCount === 0 ? (
            <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>Aucune modification — la proposition serait vide.</div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {result.changes.map(c => (
                <div key={c.service} style={pm.change}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                    <Badge tone={c.type === 'changed' ? 'warning' : c.type === 'added' ? 'success' : 'danger'} solid>{c.type}</Badge>
                    <span style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{nameBySlug[c.service] || c.service}</span>
                    <code style={pm.code}>{c.service}</code>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                    <div><div style={pm.colLbl}>avant</div><MatrixCell m={c.from} /></div>
                    <div><div style={pm.colLbl}>après</div><MatrixCell m={c.to} /></div>
                  </div>
                </div>
              ))}
            </div>
          )}
          <div>
            <div style={{ ...pm.kind, width: 'auto', paddingTop: 0, marginBottom: 6 }}>inventoryYaml</div>
            <pre style={pm.yaml}>{result.inventoryYaml}</pre>
          </div>
        </div>
      )}
    </Dialog>
  );
}

// Représentation SÉQUENTIELLE (swimlanes + boucles) — plus lisible qu'un graphe pour
// un flux d'auth. Chaque étape = un aller (→) ou un retour (←) entre 2 couloirs.
// Le flux est le même quel que soit le service (seul le backend final change) ; le
// pattern dépend de enforced (gate portail) vs bypass (OIDC-natif).
function FlowSequence({ services, selected, onSelect }) {
  const { Badge } = window.PortalAdminDesignSystem_d1545d;
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });
  const svc = services.find(s => s.id === selected) || services[0] || {};
  const oidc = !!svc.bypass;
  const LANES = [
    { id: 'C', label: 'Client', sub: 'navigateur' },
    { id: 'K', label: 'Kemp', sub: 'transit / WAF' },
    { id: 'H', label: 'HAProxy', sub: 'orchestrateur' },
    { id: 'O', label: 'oauth2-proxy', sub: 'gate' },
    { id: 'R', label: 'Redis', sub: 'sessions' },
    { id: 'KC', label: 'Keycloak', sub: 'autorité' },
    { id: 'A', label: svc.name || 'Backend', sub: 'appli' },
  ];
  const idx = (id) => LANES.findIndex(l => l.id === id);
  const enforced = [
    { title: 'Boucle 1 — auth-request (pivot HAProxy), sans session', steps: [
      { from: 'C', to: 'K', kind: 'req', label: 'GET https://app' },
      { from: 'K', to: 'H', kind: 'req', label: 'forward :443' },
      { from: 'H', to: 'O', kind: 'sub', label: 'sous-requête /oauth2/auth' },
      { from: 'O', to: 'R', kind: 'req', label: 'session ?' },
      { from: 'R', to: 'O', kind: 'res', label: 'aucune' },
      { from: 'O', to: 'H', kind: 'res', label: '401' },
      { from: 'H', to: 'C', kind: 'res', label: '302 /oauth2/sign_in' },
    ] },
    { title: 'Boucle 2 — login OIDC (pivot Client : chaque 302 revient au navigateur)', steps: [
      { from: 'C', to: 'O', kind: 'req', label: 'GET /oauth2/sign_in (via Kemp)' },
      { from: 'O', to: 'C', kind: 'res', label: '302 → Keycloak' },
      { from: 'C', to: 'KC', kind: 'req', label: 'authorize + login + MFA (via Kemp)' },
      { from: 'KC', to: 'C', kind: 'res', label: '302 callback + code' },
    ] },
    { title: 'Boucle 3 — échange token (pivot oauth2-proxy, server-to-server)', steps: [
      { from: 'C', to: 'O', kind: 'req', label: 'GET /oauth2/callback?code' },
      { from: 'O', to: 'KC', kind: 'req', label: 'POST token (code)' },
      { from: 'KC', to: 'O', kind: 'res', label: 'id_token + claim groups' },
      { from: 'O', to: 'R', kind: 'req', label: 'crée la session' },
      { from: 'O', to: 'C', kind: 'res', label: 'cookie + 302 URL initiale' },
    ] },
    { title: 'Session établie — requêtes suivantes (Keycloak hors chemin)', steps: [
      { from: 'C', to: 'K', kind: 'req', label: 'GET https://app (cookie)' },
      { from: 'K', to: 'H', kind: 'req', label: 'forward :443' },
      { from: 'H', to: 'O', kind: 'sub', label: 'auth-request → 202 + groups' },
      { from: 'H', to: 'A', kind: 'req', label: 'route (X-Forwarded-Groups, ACL OK)' },
      { from: 'A', to: 'C', kind: 'res', label: '200' },
    ] },
  ];
  const oidcFlow = [
    { title: 'OIDC-natif — HAProxy bypasse le gate, l\'appli est le client OIDC', steps: [
      { from: 'C', to: 'K', kind: 'req', label: 'GET https://app' },
      { from: 'K', to: 'H', kind: 'req', label: 'forward :443' },
      { from: 'H', to: 'A', kind: 'req', label: 'bypass (is_oidc_native)' },
      { from: 'A', to: 'KC', kind: 'req', label: 'OIDC direct (login + MFA)' },
      { from: 'KC', to: 'A', kind: 'res', label: 'token + claim groups' },
      { from: 'A', to: 'C', kind: 'res', label: '200' },
    ] },
  ];
  const loops = oidc ? oidcFlow : enforced;
  const kindColor = { req: 'var(--accent)', res: 'var(--success)', sub: 'var(--warning)' };

  const Step = ({ s, n }) => {
    const a = idx(s.from), b = idx(s.to);
    const lo = Math.min(a, b), hi = Math.max(a, b), right = a < b;
    const col = kindColor[s.kind];
    return (
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', height: 34, position: 'relative', alignItems: 'center' }}>
        {LANES.map((l, i) => { const on = (i === a || i === b); return <div key={i} style={{ display: 'flex', justifyContent: 'center' }}><span style={{ width: on ? 9 : 4, height: on ? 9 : 4, borderRadius: 99, background: on ? col : 'var(--border-subtle)', boxShadow: on ? '0 0 0 3px var(--surface-card)' : 'none' }} /></div>; })}
        <div style={{ gridColumn: (lo + 1) + ' / ' + (hi + 2), gridRow: 1, display: 'flex', alignItems: 'center', pointerEvents: 'none' }}>
          <span style={{ color: col, fontSize: 12, marginRight: 2, opacity: right ? 0 : 1 }}>◀</span>
          <span style={{ flex: 1, borderTop: (s.kind === 'res' ? '2px dashed ' : '3px solid ') + col, opacity: s.kind === 'res' ? 0.8 : 0.95, borderRadius: 2 }} />
          <span style={{ color: col, fontSize: 12, marginLeft: 2, opacity: right ? 1 : 0 }}>▶</span>
          <span style={{ position: 'absolute', left: '50%', top: -10, transform: 'translateX(-50%)', whiteSpace: 'nowrap', fontSize: 11, lineHeight: '15px', fontWeight: 500, color: 'var(--text-strong)', background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', borderRadius: '999px', padding: '1px 9px', fontFamily: s.kind === 'res' ? 'var(--font-sans)' : 'var(--font-mono)' }}>{n}. {s.label}</span>
        </div>
      </div>
    );
  };

  let counter = 0;
  return (
    <div>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 14, alignItems: 'center' }}>
        <span style={{ fontSize: 12.5, color: 'var(--text-muted)', marginRight: 4 }}>Service :</span>
        {services.map(s => (
          <button key={s.id} onClick={() => onSelect(s.id)} style={{ ...pe.chip, ...(s.id === selected ? pe.chipOn : null), padding: '5px 11px', fontSize: 12.5 }}>{s.name}</button>
        ))}
        <Badge tone={oidc ? 'warning' : 'accent'} solid style={{ marginLeft: 'auto' }}>{oidc ? 'OIDC-natif (bypass)' : 'enforced (gate portail)'}</Badge>
      </div>

      <div style={fs.wrap}>
        {/* En-tête des couloirs */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', paddingBottom: 10, borderBottom: '1px solid var(--border-subtle)', marginBottom: 6 }}>
          {LANES.map(l => (
            <div key={l.id} style={{ textAlign: 'center', padding: '0 4px' }}>
              <div style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--text-strong)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{l.label}</div>
              <div style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>{l.sub}</div>
            </div>
          ))}
        </div>
        {/* Lignes de couloir (guides verticaux) */}
        <div style={{ position: 'relative' }}>
          <div style={{ position: 'absolute', inset: 0, display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', pointerEvents: 'none' }}>
            {LANES.map((l, i) => <div key={i} style={{ borderLeft: i === 0 ? 'none' : '1px solid var(--border-subtle)', margin: '0 auto', width: 1, height: '100%', opacity: 0.4 }} />)}
          </div>
          {loops.map((lp, li) => (
            <div key={li} style={{ marginBottom: 10 }}>
              <div style={fs.loopTitle}>{lp.title}</div>
              {lp.steps.map((s, si) => { counter += 1; return <Step key={si} s={s} n={counter} />; })}
            </div>
          ))}
        </div>
        <div style={fs.legend}>
          <span style={{ color: 'var(--accent)', fontWeight: 600 }}>━▶ requête</span>
          <span style={{ color: 'var(--success)', fontWeight: 600 }}>┄◀ réponse</span>
          <span style={{ color: 'var(--warning)', fontWeight: 600 }}>━ sous-requête (auth-request)</span>
          <span style={{ color: 'var(--text-faint)' }}>Kemp = transit de chaque boucle. Les 302 reviennent au Client.</span>
        </div>
      </div>
    </div>
  );
}

const fs = {
  wrap: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '16px 18px', boxShadow: 'var(--shadow-sm)' },
  loopTitle: { fontSize: 11.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.03em', color: 'var(--text-muted)', margin: '18px 0 14px', paddingLeft: 10, paddingTop: 2, paddingBottom: 2, borderLeft: '3px solid var(--border-default)' },
  legend: { display: 'flex', gap: 18, flexWrap: 'wrap', marginTop: 16, paddingTop: 12, borderTop: '1px solid var(--border-subtle)', fontSize: 12, color: 'var(--text-muted)' },
};

function PolicyEngineView(props) {
  const { Tabs, Badge, StatusDot, Button, Banner } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  // Manifeste de politique fourni par le wrapper (GET /api/policy, source Ansible).
  const manifest = props.manifest;
  const arch = manifest.arch;
  const layout = React.useMemo(() => layoutArch(arch.nodes), [arch]);
  const [tab, setTab] = React.useState('reel');
  const [selected, setSelected] = React.useState((arch.services[0] || {}).id || 'portal');
  const [rules, setRules] = React.useState(manifest.policies.map((r, i) => ({ ...r, id: i })));
  const [objects, setObjects] = React.useState(manifest.objects.map(o => ({ ...o })));
  const [exporting, setExporting] = React.useState(false);
  const [proposing, setProposing] = React.useState(false);
  const [archEpoch, setArchEpoch] = React.useState(0);
  const applyImport = (cfg) => {
    if (Array.isArray(cfg.rules)) setRules(cfg.rules.map((r, i) => ({ id: r.id != null ? r.id : i, type: r.type, title: r.title, cond: r.cond, action: r.action, enabled: r.enabled !== false })));
    if (Array.isArray(cfg.objects)) setObjects(cfg.objects.map((o, i) => ({ id: o.id != null ? o.id : 'o-' + i, name: o.name, type: o.type, value: o.value, note: o.note })));
    try { localStorage.setItem('pa-arch-canvas-v1', JSON.stringify(cfg.canvas || {})); } catch (e) {}
    setArchEpoch(e => e + 1);
    setExporting(false);
  };
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [tab]);

  const backends = arch.nodes.filter(n => n.layer === 'Backends');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Moteur de politiques', subtitle: 'Lecture de la politique consolidée (manifeste serveur)', actions: <React.Fragment><Button variant="ghost" icon={<I n="download" />} onClick={() => setExporting(true)}>Exporter / Importer</Button><Button variant="secondary" icon={<I n="git-pull-request-arrow" />} onClick={() => setProposing(true)}>Proposer une modification</Button></React.Fragment> })}
      <div style={{ padding: '0 32px', background: 'var(--surface-card)', borderBottom: '1px solid var(--border-subtle)' }}>
        <Tabs active={tab} onChange={setTab} items={[
          { id: 'reel', label: 'Vision réelle', icon: <I n="eye" /> },
          { id: 'simu', label: 'Simulation utilisateur', icon: <I n="user-search" /> },
          { id: 'flow', label: 'Architecture des flux', icon: <I n="workflow" />, },
          { id: 'graph', label: 'Graphe (brut)', icon: <I n="git-fork" /> },
          { id: 'inspect', label: 'Inspecteur de requête', icon: <I n="radar" /> },
          { id: 'policies', label: 'Pipeline des politiques', icon: <I n="list-ordered" />, count: rules.length },
          { id: 'objects', label: 'Objets', icon: <I n="shapes" />, count: objects.length },
          { id: 'backends', label: 'Backends', icon: <I n="server" />, count: backends.length },
        ]} />
      </div>
      <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
        <div style={{ marginBottom: 20 }}>
          <Banner tone="info" title="Lecture seule — manifeste de politique">
            Ces vues LISENT l'état consolidé de la politique (GET /api/policy, dérivé de la config réelle, donc toujours à jour) : graphe, chaîne de décision, objets. L'édition produit une proposition versionnée (diff à réviser via POST /api/policy) — jamais d'application directe au reverse-proxy.
          </Banner>
        </div>
        {tab === 'reel' && <window.VisionReelle manifest={manifest} />}
        {tab === 'simu' && <window.VisionUtilisateur />}
        {tab === 'flow' && <FlowSequence services={arch.services} selected={selected} onSelect={setSelected} />}
        {tab === 'graph' && <ArchFlow key={archEpoch} arch={arch} layout={layout} selected={selected} onSelect={setSelected} rules={rules} setRules={setRules} />}
        {tab === 'inspect' && <window.RequestInspector rules={rules} arch={arch} users={manifest.simUsers} />}
        {tab === 'policies' && <PolicyChain rules={rules} setRules={setRules} />}
        {tab === 'objects' && <ObjectsView objects={objects} setObjects={setObjects} />}
        {tab === 'backends' && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 14 }}>
            {backends.map(b => (
              <div key={b.id} style={pe.bk}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <span style={{ width: 32, height: 32, borderRadius: 8, background: 'var(--success-wash)', color: 'var(--success)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}><I n="box" /></span>
                  <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--text-strong)', fontSize: 13.5 }}>{b.label}</span>
                  <span style={{ marginLeft: 'auto' }}><StatusDot status="success" /></span>
                </div>
                <div style={{ marginTop: 10, display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12.5, color: 'var(--text-muted)' }}>{b.sub}</span>
                  <Badge tone="neutral">1 serveur</Badge>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
      {exporting && <ConfigModal rules={rules} objects={objects} onClose={() => setExporting(false)} onImport={applyImport} />}
      {proposing && <ProposalModal manifest={manifest} onClose={() => setProposing(false)} />}
    </div>
  );
}

const pe = {
  chip: { padding: '6px 12px', borderRadius: 999, border: '1px solid var(--border-default)', background: 'var(--surface-card)', color: 'var(--text-body)', fontSize: 13, fontWeight: 500, cursor: 'pointer', fontFamily: 'var(--font-sans)' },
  chipOn: { background: 'var(--accent)', borderColor: 'var(--accent)', color: '#fff', fontWeight: 600 },
  modeSeg: { display: 'inline-flex', border: '1px solid var(--border-default)', borderRadius: 'var(--radius-md)', overflow: 'hidden', background: 'var(--surface-card)' },
  modeBtn: { display: 'inline-flex', alignItems: 'center', gap: 7, padding: '0 14px', height: 32, border: 0, borderRight: '1px solid var(--border-subtle)', background: 'transparent', color: 'var(--text-muted)', cursor: 'pointer', fontFamily: 'var(--font-sans)', fontSize: 13, fontWeight: 500 },
  modeOn: { background: 'var(--accent-wash)', color: 'var(--accent)', fontWeight: 600 },
  rulePanel: { width: 264, flex: '0 0 264px', background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', boxShadow: 'var(--shadow-sm)', overflow: 'hidden' },
  rulePanelHead: { padding: '10px 14px', borderBottom: '1px solid var(--border-subtle)', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-faint)' },
  ruleRow: { display: 'flex', alignItems: 'center', gap: 8, padding: '8px 12px', borderBottom: '1px solid var(--gray-100)', transition: 'background .1s ease' },
  ruleDot: { width: 8, height: 8, borderRadius: 999, flex: '0 0 auto' },
  rulePanelFoot: { padding: '8px 14px', borderTop: '1px solid var(--border-subtle)', fontSize: 11, color: 'var(--text-muted)', background: 'var(--surface-sunken)' },
  objCard: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', boxShadow: 'var(--shadow-sm)' },
  objTh: { padding: '10px 14px', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)' },
  objTd: { padding: '10px 14px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, verticalAlign: 'middle' },
  legend: { display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginTop: 18, padding: '12px 16px', background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', fontSize: 13 },
  dot: { color: 'var(--text-faint)' },
  order: { width: 26, height: 26, flex: '0 0 auto', borderRadius: 999, color: '#fff', fontWeight: 700, fontSize: 13, display: 'flex', alignItems: 'center', justifyContent: 'center' },
  rule: { flex: 1, display: 'flex', alignItems: 'center', gap: 12, background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', padding: '12px 14px', boxShadow: 'var(--shadow-xs)' },
  code: { fontFamily: 'var(--font-mono)', fontSize: 12, background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', borderRadius: 4, padding: '2px 6px', color: 'var(--text-body)' },
  bk: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: 16, boxShadow: 'var(--shadow-sm)' },
};

const pm = {
  banner: { display: 'flex', gap: 10, alignItems: 'flex-start', padding: '10px 12px', background: 'var(--accent-wash)', border: '1px solid var(--blue-100)', borderRadius: 'var(--radius-md)', fontSize: 12.5, color: 'var(--text-body)', lineHeight: 1.5 },
  svc: { border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', padding: 12, background: 'var(--surface-card)' },
  row: { display: 'flex', alignItems: 'flex-start', gap: 10 },
  kind: { fontFamily: 'var(--font-mono)', fontSize: 11.5, fontWeight: 600, color: 'var(--text-faint)', width: 96, flex: '0 0 auto', paddingTop: 6 },
  chip: { display: 'inline-flex', alignItems: 'center', gap: 6, padding: '3px 4px 3px 9px', borderRadius: 999, background: 'var(--surface-sunken)', border: '1px solid var(--border-default)', fontSize: 12 },
  chipX: { border: 0, background: 'transparent', color: 'var(--text-muted)', cursor: 'pointer', display: 'inline-flex', padding: 2 },
  code: { fontFamily: 'var(--font-mono)', fontSize: 11.5, background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', borderRadius: 4, padding: '1px 5px', color: 'var(--text-muted)' },
  change: { border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', padding: 12, background: 'var(--surface-sunken)' },
  colLbl: { fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-faint)', marginBottom: 3 },
  yaml: { background: '#0B1220', color: '#CBD5E1', fontFamily: 'var(--font-mono)', fontSize: 12, lineHeight: 1.6, padding: '14px 16px', borderRadius: 8, maxHeight: 240, overflow: 'auto', whiteSpace: 'pre', margin: 0 },
};

// Wrapper : charge le manifeste RÉEL (GET /api/policy, dérivé de sportal_access_matrix
// par Ansible) puis rend la vue avec ce manifeste (états initialisés sur du réel).
// Aucun fallback muet : erreur backend -> bandeau explicite.
function PolicyEngine(props) {
  const { Banner } = window.PortalAdminDesignSystem_d1545d;
  const [manifest, setManifest] = React.useState(null);
  const [err, setErr] = React.useState(null);
  React.useEffect(() => {
    window.PortalAPI.apiJson('/api/policy')
      .then(m => { setManifest(m); setErr(null); })
      .catch(e => setErr((e && e.message) || 'indisponible'));
  }, []);

  if (err) {
    return <div style={{ padding: 32 }}>
      {window.PageHeader ? window.PageHeader({ title: 'Moteur de politiques' }) : null}
      <div style={{ padding: 32 }}><Banner tone="danger" title="Manifeste de politique indisponible">
        GET /api/policy n'a pas répondu ({String(err)}). Déploiement incomplet (manifeste non généré) ou accès refusé.
      </Banner></div>
    </div>;
  }
  if (!manifest) {
    return <div style={{ padding: 32, color: 'var(--text-muted)', fontSize: 14 }}>Chargement du manifeste de politique…</div>;
  }
  return <PolicyEngineView manifest={manifest} />;
}

window.PolicyEngine = PolicyEngine;
