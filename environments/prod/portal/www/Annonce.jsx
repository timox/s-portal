/* Annonces — une par RÔLE ÉMETTEUR, visible de la seule population de ce rôle.
 * Bandeau : sondage de GET /api/announcement toutes les 60 s (AnnonceBanner, monté dans
 * le shell) ; la réponse est une LISTE, le bandeau affiche chaque annonce active.
 * Rédaction : GET /api/announcement?role=<id> puis PUT /api/announcement
 * {message, active, role} (AnnonceAdmin, admin ou capacité announce.publish). */
function AnnonceBanner() {
  const [list, setList] = React.useState([]);
  const [closed, setClosed] = React.useState({});   // role -> updated_at masqué par l'utilisateur
  React.useEffect(() => {
    const poll = () => window.PortalAPI.apiJson('/api/announcement')
      .then(r => setList(Array.isArray(r && r.announcements) ? r.announcements : []))
      .catch(() => {});
    poll();
    const t = setInterval(poll, 60000);
    return () => clearInterval(t);
  }, []);
  const visibles = list.filter(a => a.active && a.message && closed[a.role] !== a.updated_at);
  if (!visibles.length) return null;
  return (
    <React.Fragment>
      {visibles.map(a => (
        <div key={a.role} role="status" style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '10px 24px', background: 'var(--warning-bg,#fff4d6)', color: 'var(--warning-fg,#6b4b00)', borderBottom: '1px solid var(--border-subtle)', fontSize: 14, fontWeight: 500 }}>
          <span style={{ flex: 1, whiteSpace: 'pre-wrap' }}>{a.message}</span>
          <button onClick={() => setClosed(c => ({ ...c, [a.role]: a.updated_at }))} title="Masquer" style={{ border: 0, background: 'transparent', cursor: 'pointer', color: 'inherit', fontSize: 18, lineHeight: 1 }}>×</button>
        </div>
      ))}
    </React.Fragment>
  );
}

function AnnonceAdmin(props) {
  const R = window.PortalRoles;
  const data = (props && props.data) || {};
  const [role, setRole] = React.useState('');
  const [msg, setMsg] = React.useState('');
  const [active, setActive] = React.useState(false);
  const [info, setInfo] = React.useState(null);
  const [busy, setBusy] = React.useState(false);
  const MAX = 500;
  const [loadedRole, setLoadedRole] = React.useState(null);
  const [initial, setInitial] = React.useState('');
  const leave = window.useDraftGuard(props.leaveGuard, !!role && loadedRole === role && initial !== msg, busy);

  // Annonce du rôle choisi (même retirée) : point de départ de la rédaction.
  React.useEffect(() => {
    let current = true;
    setLoadedRole(null); setInfo(null); setActive(false); setMsg('');
    if (!role) return;
    window.PortalAPI.api('/api/announcement?role=' + encodeURIComponent(role))
      .then(R.read)
      .then(({ ok, status, body }) => {
        if (!current) return;
        if (!ok) { setInfo({ ok: false, t: R.errorText(body, status, 'Lecture impossible.') }); return; }
        const a = ((body && body.announcements) || [])[0] || {};
        setLoadedRole(role); setInitial(a.message || '');
        setActive(!!a.active); setMsg(a.message || '');
      })
      .catch(() => current && setInfo({ ok: false, t: 'Lecture impossible.' }));
  return () => { current = false; };
  }, [role]);

  const send = (publier) => {
    if (busy || loadedRole !== role) return;
    const action = publier ? 'Diffuser le message' : 'Retirer le message';
    if (!window.confirm(action + ' pour « ' + R.roleLabel(data, role) + ' » ?')) return;
    setBusy(true); setInfo(null);
    window.PortalAPI.api('/api/announcement', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: msg, active: publier, role: role }) })
      .then(R.read)
      .then(({ ok, status, body }) => ok
        ? (setInitial(msg), setActive(publier), setInfo({ ok: true, t: publier ? 'Annonce publiée : la population du rôle la verra sous une minute.' : 'Annonce retirée.' }))
        : setInfo({ ok: false, t: R.errorText(body, status, 'Refusé.') }))
      .catch(() => setInfo({ ok: false, t: 'Enregistrement impossible.' }))
      .finally(() => setBusy(false));
  };
  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Annonce générale' })}
      <div style={{ flex: 1, overflow: 'auto', padding: '20px 24px' }}>
        <div style={{ maxWidth: 760, background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '24px 28px', boxShadow: 'var(--shadow-sm)' }}>
          <p style={{ margin: '0 0 12px', fontSize: 13.5, color: 'var(--text-muted)' }}>
            Une annonce par rôle, visible par sa population et les super-administrateurs. Le bandeau est actualisé chaque minute.
          </p>
          <window.RolePicker data={data} cap="announce.publish" value={role} onChange={value => { if (leave()) setRole(value); }} />
          {role && loadedRole !== role && !info && <p role="status">Chargement de l’annonce…</p>}
          {role && loadedRole === role && (
            <React.Fragment>
              <p style={{ margin: '0 0 12px', fontSize: 13.5, color: 'var(--text-muted)' }}>
                <strong>{R.roleLabel(data, role)}</strong> · <strong>{active ? 'publiée' : 'aucune annonce'}</strong>.
              </p>
              <textarea disabled={busy} value={msg} maxLength={MAX} rows={4} onChange={e => setMsg(e.target.value)}
                placeholder="Ex. : Mise à jour du portail à 12 h 30, reconnexion nécessaire."
                style={{ width: '100%', boxSizing: 'border-box', padding: 10, fontSize: 14, fontFamily: 'inherit', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)' }} />
              <div style={{ fontSize: 12, color: 'var(--text-faint)', margin: '4px 0 14px' }}>{msg.length}/{MAX}</div>
              <button disabled={busy || !msg.trim()} onClick={() => send(true)} style={{ marginRight: 10 }}>{active ? 'Mettre à jour' : 'Publier'}</button>
              <button disabled={busy || !active} onClick={() => send(false)}>Retirer l’annonce</button>
            </React.Fragment>
          )}
          {info && <div style={{ marginTop: 12, fontSize: 13.5, color: info.ok ? 'var(--text-body)' : 'var(--danger,#e5484d)' }}>{info.t}</div>}
        </div>
      </div>
    </div>
  );
}

window.AnnonceBanner = AnnonceBanner;
window.AnnonceAdmin = AnnonceAdmin;
