/* Mon compte — Profil Keycloak. Données RÉELLES de la session via le compte de
   service Keycloak (API Admin, lecture seule) :
     GET /api/users/me  (credentials-api routes/keycloak.py)
   -> sub, email vérifié, prénom/nom, groupes réels, attributs, realm, account_url.
   L'utilisateur interrogé = identité oauth2-proxy de la session (pas d'IDOR).
   Lecture seule : on modifie le profil dans Keycloak, jamais ici. */
function UserInfo(props) {
  const { Badge, Button, Banner } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;

  const [info, setInfo] = React.useState(null);
  const [err, setErr] = React.useState(null);
  const [loading, setLoading] = React.useState(true);

  const load = React.useCallback(() => {
    setLoading(true); setErr(null);
    window.PortalAPI.api('/api/users/me')
      .then(r => r.json().then(d => ({ ok: r.ok, status: r.status, d })))
      .then(({ ok, status, d }) => {
        if (ok) setInfo(d);
        else setErr({ status, message: (d && d.error) || 'Erreur' });
        setLoading(false);
      })
      .catch(() => { setErr({ status: 0, message: 'Service injoignable' }); setLoading(false); });
  }, []);
  React.useEffect(() => { load(); }, [load]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const name = info ? (([info.first_name, info.last_name].filter(Boolean).join(' ')) || info.username || info.email || '—') : '—';
  const email = (info && info.email) || '';
  const groups = (info && info.groups) || [];
  const initial = (String(name)[0] || '?').toUpperCase();
  const kcUrl = info && info.account_url;

  // Claims/champs RÉELS renvoyés par Keycloak (rien d'inventé).
  const bool = (v) => v === true ? 'true' : (v === false ? 'false' : null);
  const fields = [];
  if (info) {
    [['sub', info.sub], ['username', info.username], ['email', info.email],
     ['email_verified', bool(info.email_verified)], ['enabled', bool(info.enabled)],
     ['realm', info.realm], ['issuer', info.issuer], ['account_url', info.account_url],
     ['created_at', info.created_at],
    ].forEach(([k, v]) => { if (v !== null && v !== undefined && v !== '') fields.push([k, v]); });
    const attrs = info.attributes || {};
    Object.keys(attrs).forEach(k => {
      const v = Array.isArray(attrs[k]) ? attrs[k].join(', ') : String(attrs[k]);
      if (v) fields.push(['attr:' + k, v]);
    });
  }

  const actions = (
    <>
      {kcUrl && <Button variant="secondary" icon={<I n="external-link" />} onClick={() => window.open(kcUrl, '_blank', 'noopener')}>Ouvrir Keycloak</Button>}
      <Button variant="secondary" icon={<I n="refresh-cw" />} onClick={load}>Rafraîchir</Button>
    </>
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Profil Keycloak', actions })}
      <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
        {loading &&<div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement du profil Keycloak…</div>}
        {err && !loading && (
          <Banner tone="danger" title="Profil Keycloak indisponible">
            {err.status === 503 ? "Le compte de service Keycloak n’est pas configuré côté serveur."
              : err.status === 502 ? "Le compte de service Keycloak n’a pas le rôle « view-users » (à accorder dans Keycloak)."
              : err.status === 404 ? "Le compte n’a pas été trouvé dans le realm Keycloak."
              : "Lecture du profil impossible (HTTP " + String(err.status) + ")."}
          </Banner>
        )}

        {info && info.found && !loading && !err && (
          <>
            {/* identity card */}
            <div style={ui.idCard}>
              <div style={ui.avatar}>{initial}</div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: 18, fontWeight: 600, color: 'var(--text-strong)' }}>{name}</div>
                <div style={{ fontFamily: 'var(--font-mono)', fontSize: 13, color: 'var(--text-muted)', marginTop: 2 }}>{email || '—'}</div>
              </div>
              <span style={{ display: 'flex', alignItems: 'center', gap: 7, color: 'var(--success-text)', fontSize: 13, fontWeight: 600 }}>
                <span style={{ width: 8, height: 8, borderRadius: 999, background: 'var(--success)' }} /> Session active
              </span>
            </div>

            {/* groups */}
            <section style={ui.section}>
              <div style={ui.h}>Groupes Keycloak</div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                {groups.length ? groups.map(g => <Badge key={g} tone="neutral" mono>{g}</Badge>) : <span style={{ color: 'var(--text-faint)' }}>aucun</span>}
              </div>
            </section>

            {/* claims réels */}
            <section style={ui.section}>
              <div style={ui.h}>Attributs du compte (Keycloak)</div>
              <div style={ui.card}>
                {fields.map(([k, v], i) => (
                  <div key={k} style={{ ...ui.row, background: i % 2 ? 'var(--surface-card)' : 'var(--surface-sunken)' }}>
                    <span style={ui.k}>{k}</span>
                    {/^https?:\/\//.test(v)
                      ? <a href={v} target="_blank" rel="noopener noreferrer" style={{ ...ui.v, color: 'var(--accent)' }}>{v}</a>
                      : <span style={ui.v}>{v}</span>}
                  </div>
                ))}
              </div>
            </section>
          </>
        )}
      </div>
    </div>
  );
}

const ui = {
  lead: { margin: '0 0 20px', fontSize: 13, color: 'var(--text-muted)' },
  idCard: { display: 'flex', alignItems: 'center', gap: 16, background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: 20, boxShadow: 'var(--shadow-sm)', marginBottom: 24 },
  avatar: { width: 52, height: 52, flex: '0 0 auto', borderRadius: 12, background: 'var(--accent)', color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 700, fontSize: 20 },
  section: { marginBottom: 24, maxWidth: 760 },
  h: { fontSize: 13, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', marginBottom: 10 },
  card: { border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', background: 'var(--surface-card)', boxShadow: 'var(--shadow-sm)' },
  row: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, padding: '10px 16px' },
  k: { fontSize: 13, fontFamily: 'var(--font-mono)', color: 'var(--text-muted)' },
  v: { fontSize: 13, fontWeight: 600, color: 'var(--text-strong)', fontFamily: 'var(--font-mono)', textAlign: 'right', wordBreak: 'break-all' },
};

window.UserInfo = UserInfo;
