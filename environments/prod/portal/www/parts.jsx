/* Shared layout parts for the portal UI kit. */
function PageHeader({ title, subtitle, actions }) {
  return (
    <header className="portal-page-header" style={ph.head}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
        <button type="button" className="mobile-menu-btn" aria-label="Menu"
          onClick={() => window.__togglePortalSidebar && window.__togglePortalSidebar()}>
          <span style={{ display: 'inline-flex' }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="menu"></i>' }} />
        </button>
        <div style={{ minWidth: 0 }}>
          <h1 style={ph.title}>{title}</h1>
          {subtitle && <p style={ph.sub}>{subtitle}</p>}
        </div>
      </div>
      {actions && <div style={ph.actions}>{actions}</div>}
    </header>
  );
}
const ph = {
  head: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, padding: '0 32px', height: 'var(--header-height)', borderBottom: '1px solid var(--border-subtle)', background: 'var(--surface-card)', flex: '0 0 auto' },
  title: { margin: 0, fontSize: 20, fontWeight: 600, color: 'var(--text-strong)', letterSpacing: '-0.01em' },
  sub: { margin: '2px 0 0', fontSize: 13, color: 'var(--text-muted)' },
  actions: { display: 'flex', alignItems: 'center', gap: 10, flex: '0 0 auto' },
};
window.PageHeader = PageHeader;

/* Choix du RÔLE ÉMETTEUR d'une publication (annonce, document utile).
   Contrat : `role` obligatoire pour un admin (il désigne la population visée) et
   pour un appelant qui tient plusieurs rôles portant la capacité `cap` ; un
   appelant à un seul rôle émetteur n'a rien à choisir (le rôle est fixé). Les
   rôles proposés viennent de portail-ui/config : `roles` (ceux de l'appelant)
   et, pour l'admin, `roleCatalogue` (tous ceux de l'inventaire qui portent
   `cap`). Aucun nom de rôle n'est écrit ici. */
function RolePicker({ data, cap, value, onChange }) {
  const R = window.PortalRoles;
  const isAdmin = !!(data && data.isAdmin);
  const mine = R.issuingRoles(data, cap);
  const seul = !isAdmin && mine.length === 1 ? mine[0].id : null;
  React.useEffect(() => { if (seul && value !== seul) onChange(seul); }, [seul, value, onChange]);
  const lbl = { display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13, color: 'var(--text-muted)', margin: '0 0 14px' };
  const champ = { padding: 6, fontSize: 14, minWidth: 280, fontFamily: 'inherit' };
  if (seul) {
    return <div style={lbl}>Rôle émetteur<strong style={{ color: 'var(--text-strong)', fontSize: 14 }}>{R.roleLabel(data, seul)}</strong></div>;
  }
  const choix = isAdmin ? R.issuingRoles(data, cap, true) : mine;
  return (
    <label style={lbl}>{isAdmin ? 'Rôle émetteur (obligatoire)' : 'Rôle émetteur (obligatoire)'}
      <select value={value || ''} onChange={e => onChange(e.target.value)} style={champ}>
        <option value="">Choisir un rôle…</option>
        {choix.map(r => <option key={r.id} value={r.id}>{r.navSection || r.id}</option>)}
      </select>
    </label>
  );
}

window.RolePicker = RolePicker;

/* Choix de GROUPES (Keycloak) en puces, avec suggestions de l'annuaire
   (GET /api/groups/suggest, filtré côté serveur selon le périmètre de
   l'appelant). Sélection de groupes existants : rien n'est créé. Partagé par
   les liens libres et la publication d'une connexion. */
function GroupPicker({ value, onChange, emptyText, placeholder }) {
  const groups = value || [];
  const [gq, setGq] = React.useState('');
  const [sugg, setSugg] = React.useState([]);
  React.useEffect(() => {
    const q = gq.trim();
    if (q.length < 1) { setSugg([]); return; }
    let vivant = true;
    window.PortalAPI.apiJson('/api/groups/suggest?q=' + encodeURIComponent(q))
      .then(b => { if (vivant) setSugg(((b && b.groups) || []).filter(g => groups.indexOf(g) === -1).slice(0, 8)); })
      .catch(() => { if (vivant) setSugg([]); });
    return () => { vivant = false; };
  }, [gq, groups.join('\n')]);
  const ajouter = (g) => { g = (g || '').trim(); if (g && groups.indexOf(g) === -1) onChange(groups.concat(g)); setGq(''); setSugg([]); };
  const retirer = (g) => onChange(groups.filter(x => x !== g));
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });
  const st = {
    puce: { display: 'inline-flex', alignItems: 'center', gap: 4, padding: '3px 6px 3px 9px', borderRadius: 999, background: 'var(--accent-soft, rgba(120,120,120,.12))', color: 'var(--text-strong)', fontSize: 12, fontWeight: 500 },
    puceX: { border: 'none', background: 'none', cursor: 'pointer', color: 'var(--text-muted)', display: 'inline-flex', padding: 0, marginLeft: 2 },
    inp: { width: '100%', boxSizing: 'border-box', padding: '9px 11px', borderRadius: 8, border: '1px solid var(--border-default)', background: 'var(--surface-card)', color: 'var(--text-strong)', fontFamily: 'inherit', fontSize: 14 },
    dropdown: { position: 'absolute', top: '100%', left: 0, right: 0, zIndex: 10, marginTop: 4, border: '1px solid var(--border-default)', borderRadius: 8, background: 'var(--surface-card)', boxShadow: 'var(--shadow-md)', overflow: 'hidden' },
    option: { display: 'flex', alignItems: 'center', gap: 8, width: '100%', textAlign: 'left', padding: '8px 11px', border: 'none', background: 'transparent', cursor: 'pointer', color: 'var(--text-strong)', fontFamily: 'inherit', fontSize: 13 },
  };
  return (
    <React.Fragment>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, margin: '8px 0' }}>
        {groups.map(g => (
          <span key={g} style={st.puce}>{g}<button type="button" style={st.puceX} onClick={() => retirer(g)} title="Retirer"><I n="x" /></button></span>
        ))}
        {!groups.length && <span style={{ color: 'var(--text-faint)', fontSize: 13 }}>{emptyText || 'Aucun groupe.'}</span>}
      </div>
      <div style={{ position: 'relative' }}>
        <input style={st.inp} value={gq} onChange={e => setGq(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); ajouter(gq); } }}
          placeholder={placeholder || 'Ajouter un groupe (taper puis Entrée)…'} />
        {sugg.length > 0 && (
          <div style={st.dropdown}>
            {sugg.map(g => <button key={g} type="button" style={st.option} onClick={() => ajouter(g)}
              onMouseEnter={e => e.currentTarget.style.background = 'var(--surface-hover)'}
              onMouseLeave={e => e.currentTarget.style.background = 'transparent'}><I n="users" style={{ opacity: .6 }} /> {g}</button>)}
          </div>
        )}
      </div>
    </React.Fragment>
  );
}
window.GroupPicker = GroupPicker;


// Même garde pour les changements de page, d’onglet et de cible.
window.useDraftGuard = function useDraftGuard(ref, dirty, saving) {
  const leave = React.useCallback(() => !saving && (!dirty ||
    window.confirm('Quitter et abandonner les modifications en attente ?')), [dirty, saving]);
  React.useEffect(() => {
    if (ref) ref.current = leave;
    return () => { if (ref && ref.current === leave) ref.current = null; };
  }, [ref, leave]);
  return leave;
};
