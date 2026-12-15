/* Anomalies signalées — traitement admin des declarations de correspondants.
   Le correspondant declare (titre + description), le serveur capture une
   fenetre de logs (2h glissantes) sans jamais les copier en base. Ici :
   consulter, telecharger les logs regeneres a la demande, marquer resolu,
   convertir en entree de changelog (vue publique aux correspondants), ou
   detruire definitivement une declaration invalide. Aucun repli sur donnees
   locales : une panne de l'API reste visible. */
function AnomaliesAdmin() {
  const { Badge, Button, IconButton, StatusDot, Menu, Banner, Dialog, Input } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const API = window.PortalAPI;

  const [anomalies, setAnomalies] = React.useState([]);
  const [loading, setLoading] = React.useState(true);
  const [busy, setBusy] = React.useState(null);
  const [error, setError] = React.useState(null);
  const [convertCible, setConvertCible] = React.useState(null); // anomalie en cours de conversion
  const [convSlug, setConvSlug] = React.useState('');
  const [convTitle, setConvTitle] = React.useState('');
  const [convBody, setConvBody] = React.useState('');
  const [convErr, setConvErr] = React.useState(null);

  const errorText = (err) => typeof err === 'number' ? 'Erreur HTTP ' + err : ((err && err.message) || String(err || 'Erreur inconnue'));
  // api()+parse manuel (pas apiJson) : apiJson() rejette avec le seul code HTTP sur
  // un statut non-2xx, sans lire le corps — on perd le message serveur (ex. "deja
  // resolue", "slug deja utilise") que l'admin a besoin de voir.
  const appel = (path, opts) => API.api(path, opts)
    .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })));
  const formatDate = (value) => {
    if (!value) return '—';
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleString('fr-FR');
  };
  const slugify = (s) => (s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'anomalie';

  const load = React.useCallback(() => {
    setLoading(true); setError(null);
    return API.apiJson('/api/anomalies')
      .then(b => setAnomalies((b && b.anomalies) || []))
      .catch(err => { setAnomalies([]); setError('Impossible de charger les anomalies : ' + errorText(err)); })
      .finally(() => setLoading(false));
  }, []);

  React.useEffect(() => { load(); }, [load]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [anomalies, loading, error, convertCible]);

  const telechargerLogs = (a) => { window.open(API.base + '/api/anomalies/' + a.id + '/archive', '_blank'); };

  const resoudre = (a) => {
    setBusy('anomaly:' + a.id); setError(null);
    appel('/api/anomalies/' + a.id, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status: 'resolved' }),
    }).then(({ ok, status, b }) => {
      if (!ok) { setError('Résolution refusée : ' + ((b && b.error) || ('Erreur HTTP ' + status))); return; }
      return load();
    }).catch(() => setError('Service injoignable.')).finally(() => setBusy(null));
  };

  const detruire = (a) => {
    if (!window.confirm('Détruire définitivement la déclaration « ' + a.title + ' » ? Aucun changelog ne sera créé, action irréversible.')) return;
    setBusy('anomaly:' + a.id); setError(null);
    appel('/api/anomalies/' + a.id, { method: 'DELETE' }).then(({ ok, status, b }) => {
      if (!ok) { setError('Destruction refusée : ' + ((b && b.error) || ('Erreur HTTP ' + status))); return; }
      return load();
    }).catch(() => setError('Service injoignable.')).finally(() => setBusy(null));
  };

  const ouvrirConversion = (a) => {
    setConvertCible(a); setConvErr(null);
    setConvSlug(slugify(a.title));
    setConvTitle(a.title);
    setConvBody(a.description);
  };

  const convertir = () => {
    if (!convertCible) return;
    const slug = convSlug.trim(), title = convTitle.trim();
    if (!slug || !title) { setConvErr('Slug et titre requis.'); return; }
    setBusy('convert:' + convertCible.id); setConvErr(null);
    appel('/api/anomalies/' + convertCible.id + '/convert', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ slug, title, body_md: convBody }),
    }).then(({ ok, status, b }) => {
      if (!ok) { setConvErr('Conversion refusée : ' + ((b && b.error) || ('Erreur HTTP ' + status))); return; }
      setConvertCible(null);
      return load();
    })
      .catch(() => setConvErr('Service injoignable.'))
      .finally(() => setBusy(null));
  };

  const th = { textAlign: 'left', padding: '10px 14px', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)' };
  const td = { padding: '10px 14px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, verticalAlign: 'middle' };
  const card = { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', boxShadow: 'var(--shadow-sm)' };
  const Empty = ({ children }) => <div style={{ padding: 28, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}>{children}</div>;

  const actions = <Button variant="secondary" icon={<I n="refresh-cw" />} onClick={load} disabled={loading || !!busy}>Actualiser</Button>;

  return <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
    {window.PageHeader({ title: 'Anomalies signalées', subtitle: 'Déclarations des correspondants, à traiter ou convertir en changelog', actions })}
    <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
      {error ? <div style={{ marginBottom: 16 }}><Banner tone="danger" title="Anomalies indisponibles">{error}</Banner></div> : null}
      {loading ? <Empty>Chargement…</Empty> : (
        <div style={card}>
          {anomalies.length ? <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead><tr>{['Titre', 'Correspondant', 'Déclarée le', 'Statut', ''].map((h, i) => (
              <th key={h} style={{ ...th, textAlign: i === 4 ? 'right' : 'left' }}>{h}</th>))}
            </tr></thead>
            <tbody>{anomalies.map(a => (
              <tr key={a.id}>
                <td style={{ ...td, fontWeight: 600 }}>{a.title}</td>
                <td style={td}>{a.reported_by}</td>
                <td style={td}>{formatDate(a.created_at)}</td>
                <td style={td}><StatusDot status={a.status === 'resolved' ? 'success' : 'warning'}
                                          label={a.status === 'resolved' ? 'résolue' : 'ouverte'} /></td>
                <td style={{ ...td, textAlign: 'right' }}>
                  <Menu align="right" trigger={<IconButton label="Actions" disabled={busy === 'anomaly:' + a.id}><I n="more-vertical" /></IconButton>} items={[
                    { label: 'Télécharger les logs', icon: <I n="download" />, onClick: () => telechargerLogs(a) },
                    { label: 'Marquer résolu', icon: <I n="check" />, onClick: () => resoudre(a), disabled: a.status === 'resolved' },
                    { label: 'Convertir en changelog', icon: <I n="megaphone" />, onClick: () => ouvrirConversion(a) },
                    { separator: true },
                    { label: 'Détruire définitivement', icon: <I n="trash-2" />, danger: true, onClick: () => detruire(a) },
                  ]} />
                </td>
              </tr>
            ))}</tbody>
          </table> : <Empty>Aucune anomalie déclarée.</Empty>}
        </div>
      )}
    </div>
    {convertCible ? <Dialog title="Convertir en changelog" width={560} onClose={() => setConvertCible(null)}>
      <div style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
        {convErr ? <Banner tone="danger" title="Conversion impossible">{convErr}</Banner> : null}
        <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>
          Créera une entrée dans « Nouveautés » puis supprimera cette déclaration.
        </div>
        <label style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-faint)' }}>Slug</span>
          <Input value={convSlug} onChange={e => setConvSlug(e.target.value)} />
        </label>
        <label style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-faint)' }}>Titre</span>
          <Input value={convTitle} onChange={e => setConvTitle(e.target.value)} />
        </label>
        <label style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-faint)' }}>Texte (Markdown)</span>
          <textarea value={convBody} onChange={e => setConvBody(e.target.value)} rows={8}
            style={{ padding: '10px 12px', borderRadius: 6, border: '1px solid var(--border-default)',
                     background: 'var(--surface-app)', color: 'var(--text-strong)', fontSize: 13,
                     fontFamily: 'inherit', resize: 'vertical' }} />
        </label>
        <div>
          <Button variant="primary" icon={<I n="megaphone" />} disabled={busy === 'convert:' + convertCible.id}
                  onClick={convertir}>Convertir</Button>
        </div>
      </div>
    </Dialog> : null}
  </div>;
}

window.AnomaliesAdmin = AnomaliesAdmin;
