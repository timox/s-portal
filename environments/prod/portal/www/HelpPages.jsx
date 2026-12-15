/* Aide — pages statiques du portail (objet Page). Lecture seule pour l'utilisateur :
 * liste (GET /api/content/help-pages) + contenu HTML rendu+sanitizé côté serveur
 * (GET /api/content/help-pages/<slug>.body_html). Édition = onglet Configuration
 * > Contenus (admin). */
function HelpPages(props) {
  // Réutilisée pour l'aide (défaut) ET le journal des modifications des
  // correspondants : même écran, autre vue de pages d'aide.
  const view = (props && props.view) || 'aide';
  const titre = (props && props.title) || (window.t ? window.t('help.title', 'Aide') : 'Aide');
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const [pages, setPages] = React.useState(null);
  const [sel, setSel] = React.useState(null);      // slug sélectionné
  const [page, setPage] = React.useState(null);    // contenu chargé
  const [err, setErr] = React.useState(false);
  // Admin : calculé par l'écran principal depuis la config (inventaire).
  const isAdmin = !!(props && props.data && props.data.isAdmin);

  React.useEffect(() => {
    window.PortalAPI.apiJson('/api/applications/portail/content/' + view + '/help-pages')
      .then(r => { const ps = (r && r.pages) || []; setPages(ps); if (ps.length) setSel(ps[0].slug); })
      .catch(() => setPages([]));
  }, []);
  React.useEffect(() => {
    if (!sel) { setPage(null); return; }
    setErr(false);
    window.PortalAPI.apiJson('/api/applications/portail/content/' + view + '/help-pages/' + encodeURIComponent(sel))
      .then(p => setPage(p))
      .catch(() => { setPage(null); setErr(true); });
  }, [sel]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [pages, page, sel]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: titre })}
      <div style={{ flex: 1, overflow: 'auto', padding: '20px 24px' }}>
        {pages === null && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement…</div>}
        {pages !== null && pages.length === 0 && (
          <div style={hp.empty}>
            <I n="book-open" style={{ width: 40, height: 40, color: 'var(--text-faint)' }} />
            <div style={{ color: 'var(--text-muted)', fontWeight: 600 }}>Aucune page d’aide</div>
            <div style={{ color: 'var(--text-faint)', fontSize: 13 }}>Les administrateurs peuvent en créer dans Configuration → Contenus.</div>
          </div>
        )}
        {pages !== null && pages.length > 0 && (
          <div style={{ display: 'flex', gap: 24, alignItems: 'flex-start' }}>
            <nav style={hp.nav}>
              {pages.map(p => (
                <button key={p.slug} onClick={() => setSel(p.slug)} style={{ ...hp.navItem, ...(sel === p.slug ? hp.navItemOn : {}) }}>
                  <I n="file-text" style={{ width: 15, height: 15 }} />{p.title}
                </button>
              ))}
            </nav>
            <article style={hp.article}>
              {err && <div style={{ color: 'var(--danger,#e5484d)', fontSize: 14 }}>Page introuvable ou non accessible.</div>}
              {page && (
                <React.Fragment>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 16 }}>
                    <h1 style={{ fontSize: 22, fontWeight: 700, color: 'var(--text-strong)', margin: 0 }}>{page.title}</h1>
                    {isAdmin && (
                      <button
                        title="Modifier"
                        onClick={() => window.__openConfigView && window.__openConfigView(view)}
                        style={{
                          border: 0,
                          background: 'transparent',
                          color: 'var(--text-muted)',
                          cursor: 'pointer',
                          display: 'inline-flex',
                          padding: 4,
                          alignItems: 'center',
                          gap: 6,
                          fontSize: 13,
                          fontWeight: 500
                        }}
                      >
                        <I n="pencil" style={{ width: 16, height: 16 }} />Modifier
                      </button>
                    )}
                  </div>
                  <div className="help-body" style={{ fontSize: 14, lineHeight: 1.65, color: 'var(--text-body)' }}
                    dangerouslySetInnerHTML={{ __html: page.body_html || '' }} />
                </React.Fragment>
              )}
            </article>
          </div>
        )}
      </div>
    </div>
  );
}

const hp = {
  nav: { flex: '0 0 220px', display: 'flex', flexDirection: 'column', gap: 2, position: 'sticky', top: 0 },
  navItem: { display: 'inline-flex', alignItems: 'center', gap: 9, padding: '9px 12px', border: 0, background: 'transparent', color: 'var(--text-muted)', fontSize: 13.5, fontWeight: 500, borderRadius: 'var(--radius-md)', cursor: 'pointer', textAlign: 'left', width: '100%' },
  navItemOn: { background: 'var(--surface-card)', color: 'var(--text-strong)', fontWeight: 600, boxShadow: 'var(--shadow-sm)' },
  article: { flex: 1, maxWidth: 760, background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '28px 32px', boxShadow: 'var(--shadow-sm)' },
  empty: { display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8, padding: '64px 0', textAlign: 'center' },
};

window.HelpPages = HelpPages;
