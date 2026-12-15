/* Portal sidebar — dark navy identity, grouped nav, user block. */
const SBI = ({ n }) => <span style={{ display: 'inline-flex' }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;

function Sidebar({ active, onNavigate, user, nav, inert: isInert }) {
  const ref = React.useRef(null);
  // toggleAttribute (plutôt que la prop JSX `inert`) : évite toute dépendance
  // au traitement par React de cet attribut booléen non standard selon la
  // version. Rend le menu fermé (mobile) inatteignable au clavier/lecteur
  // d'écran, pas seulement masqué visuellement (transform) — cf. revue Codex.
  React.useEffect(() => { if (ref.current) ref.current.toggleAttribute('inert', !!isInert); }, [isInert]);
  return (
    <aside ref={ref} className="portal-sidebar" style={s.aside} aria-hidden={isInert ? 'true' : undefined}>
      <div style={s.brand}>
        <div style={s.brandTitle}>Portail</div>
        <div style={s.brandSub}>Interface utilisateur</div>
      </div>

      <nav style={s.nav}>
        {nav.map(group => (
          <div key={group.section} style={{ marginBottom: 18 }}>
            <div style={s.sectionLabel}>{group.section}</div>
            {group.items.map(item => {
              const on = item.id === active;
              return (
                <button
                  key={item.id}
                  onClick={() => onNavigate(item.id)}
                  style={{ ...s.item, ...(on ? s.itemActive : null) }}
                  onMouseEnter={e => { if (!on) e.currentTarget.style.background = 'var(--navy-800)'; }}
                  onMouseLeave={e => { if (!on) e.currentTarget.style.background = 'transparent'; }}
                >
                  <span style={s.itemIcon}><SBI n={item.icon} /></span>
                  <span>{item.label}</span>
                </button>
              );
            })}
          </div>
        ))}
      </nav>

      <div style={s.userBlock}>
        <div style={s.avatar}>{user.initial}</div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={s.userName}>{user.name}</div>
          <div style={s.userMail}>{user.email}</div>
        </div>
        <button style={s.logout} title="Déconnexion" aria-label="Déconnexion"
          onClick={() => { window.location.href = ((window.PortalAPI && window.PortalAPI.base) || '') + '/logout'; }}><SBI n="log-out" /></button>
      </div>
    </aside>
  );
}

const s = {
  aside: { width: 'var(--sidebar-width)', flex: '0 0 var(--sidebar-width)', height: '100%', background: 'var(--sidebar-bg)', display: 'flex', flexDirection: 'column', borderRight: '1px solid #000' },
  brand: { padding: '18px 20px 16px', borderBottom: '1px solid var(--sidebar-border)' },
  brandTitle: { color: '#fff', fontSize: 18, fontWeight: 700, letterSpacing: '-0.01em' },
  brandSub: { color: 'var(--sidebar-fg-muted)', fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', marginTop: 2 },
  nav: { flex: 1, overflowY: 'auto', padding: '16px 12px' },
  sectionLabel: { color: 'var(--sidebar-fg-muted)', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.07em', padding: '0 10px', marginBottom: 6 },
  item: { display: 'flex', alignItems: 'center', gap: 11, width: '100%', boxSizing: 'border-box', padding: '8px 10px', border: 0, background: 'transparent', color: 'var(--sidebar-fg)', fontFamily: 'var(--font-sans)', fontSize: 14, fontWeight: 500, borderRadius: 'var(--radius-md)', cursor: 'pointer', textAlign: 'left', marginBottom: 2, transition: 'background .12s ease,color .12s ease' },
  itemActive: { background: 'var(--sidebar-active-bg)', color: '#fff', fontWeight: 600, boxShadow: 'var(--shadow-sm)' },
  itemIcon: { display: 'inline-flex', width: 18, height: 18, flex: '0 0 auto' },
  userBlock: { display: 'flex', alignItems: 'center', gap: 10, padding: '12px 16px', borderTop: '1px solid var(--sidebar-border)' },
  avatar: { width: 34, height: 34, flex: '0 0 auto', borderRadius: 8, background: 'var(--accent)', color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 700, fontSize: 14 },
  userName: { color: '#fff', fontSize: 13, fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
  userMail: { color: 'var(--sidebar-fg-muted)', fontSize: 11, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
  logout: { flex: '0 0 auto', width: 30, height: 30, border: 0, background: 'transparent', color: 'var(--sidebar-fg-muted)', borderRadius: 6, cursor: 'pointer', display: 'inline-flex', alignItems: 'center', justifyContent: 'center' },
};

window.Sidebar = Sidebar;
