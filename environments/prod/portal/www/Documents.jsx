/* Documents utiles — fichiers choisis dans le dossier sécurisé par un admin ou un titulaire
 * de la capacité documents.manage. Chaque document porte son RÔLE ÉMETTEUR, qui fixe sa
 * population : la liste rendue par le serveur est déjà limitée à celle de l'appelant.
 * Liste : GET /api/documents. Ajout : POST /api/documents {path, role} (fichier de
 * GET /api/applications/guacamole-web/drives/files). Suppression : DELETE /api/documents/<id>.
 * Chaque document a un lien relatif /api/documents/<id>, à coller dans une page d'aide. */
function Documents(props) {
  const R = window.PortalRoles;
  const data = (props && props.data) || {};
  const [role, setRole] = React.useState('');
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const [docs, setDocs] = React.useState(null);
  const [max, setMax] = React.useState({ bytes: 10485760, count: 20 });
  const [busy, setBusy] = React.useState(false);
  const [err, setErr] = React.useState(null);
  const [copied, setCopied] = React.useState(null);
  const [drive, setDrive] = React.useState(null);
  const [pick, setPick] = React.useState('');

  const load = () => window.PortalAPI.apiJson('/api/documents')
    .then(r => { setDocs((r && r.documents) || []); setMax({ bytes: r.maxBytes, count: r.maxCount }); })
    .catch(status => { setDocs([]); setErr(status === 403 ? 'Liste réservée aux titulaires de la capacité documents.manage.' : 'Liste indisponible.'); });
  React.useEffect(() => { load(); loadDrive(); }, []);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [docs, busy]);

  const fail = (r, defaut) => R.read(r).then(({ status, body }) => R.errorText(body, status, defaut));
  const loadDrive = () => window.PortalAPI.apiJson('/api/applications/guacamole-web/drives/files')
    .then(r => setDrive((r && r.files) || [])).catch(() => setDrive([]));
  const add = () => {
    if (!pick) return;
    setErr(null); setBusy(true);
    window.PortalAPI.api('/api/documents', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: pick, role: role }) })
      .then(r => r.ok ? (setPick(''), load()) : fail(r, 'Ajout refusé (HTTP ' + r.status + ')').then(m => setErr(m)))
      .catch(() => setErr('Ajout impossible.'))
      .finally(() => setBusy(false));
  };
  const remove = (d) => {
    if (!confirm('Supprimer « ' + d.name + ' » ? Les liens vers ce document cesseront de fonctionner.')) return;
    setErr(null);
    window.PortalAPI.api('/api/documents/' + d.id, { method: 'DELETE' })
      .then(r => r.ok ? load() : fail(r, 'Suppression impossible').then(m => setErr(m)))
      .catch(() => setErr('Suppression impossible.'));
  };
  const copy = (d) => {
    const lien = '[' + d.name + '](/api/documents/' + d.id + ')';
    (navigator.clipboard ? navigator.clipboard.writeText(lien) : Promise.reject())
      .then(() => { setCopied(d.id); setTimeout(() => setCopied(null), 2000); })
      .catch(() => window.prompt('Lien Markdown à copier :', lien));
  };
  const taille = (n) => n >= 1048576 ? (n / 1048576).toFixed(1) + ' Mo' : Math.max(1, Math.round(n / 1024)) + ' Ko';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Documents utiles' })}
      <div style={{ flex: 1, overflow: 'auto', padding: '20px 24px' }}>
        <div style={{ maxWidth: 900, background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '24px 28px', boxShadow: 'var(--shadow-sm)' }}>
          <p style={{ margin: '0 0 16px', fontSize: 13.5, color: 'var(--text-muted)' }}>
            Un document se choisit dans « Mes fichiers » (dossier sécurisé, fichiers déjà analysés par l’antivirus), où il doit d’abord être déposé. Il n’est visible que de la population de son rôle émetteur ({max.count} au plus par rôle, {Math.round(max.bytes / 1048576)} Mo chacun).
            « Copier le lien » donne une ligne Markdown à coller dans une page d’aide.
          </p>
          <window.RolePicker data={data} cap="documents.manage" value={role} onChange={setRole} />
          <div style={{ marginBottom: 16, display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <select value={pick} disabled={busy} onChange={e => setPick(e.target.value)} style={{ minWidth: 320, padding: 6 }}>
              <option value="">Choisir un fichier de Mes fichiers…</option>
              {(drive || []).map(f => <option key={f.path} value={f.path}>{f.path}</option>)}
            </select>
            <button disabled={busy || !pick || !role} onClick={add}>{busy ? 'Ajout…' : 'Ajouter'}</button>
            <button onClick={loadDrive} title="Recharger Mes fichiers" style={{ border: 0, background: 'transparent', cursor: 'pointer', color: 'var(--text-muted)' }}>Actualiser</button>
          </div>
          {drive !== null && drive.length === 0 && <div style={{ color: 'var(--text-faint)', fontSize: 13, marginBottom: 12 }}>Mes fichiers est vide : le document doit d’abord y être déposé (« Mes fichiers (drive) »).</div>}
          {err && <div style={{ color: 'var(--danger,#e5484d)', fontSize: 13.5, marginBottom: 12 }}>{err}</div>}
          {docs === null && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement…</div>}
          {docs !== null && docs.length === 0 && <div style={{ color: 'var(--text-faint)', fontSize: 13.5 }}>Aucun document.</div>}
          {docs !== null && docs.length > 0 && (
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13.5 }}>
              <thead><tr style={{ textAlign: 'left', color: 'var(--text-muted)' }}>
                {['Document', 'Rôle émetteur', 'Taille', 'Ajouté par', 'Date', ''].map(h => <th key={h} style={{ padding: '6px 8px', fontWeight: 600 }}>{h}</th>)}
              </tr></thead>
              <tbody>{docs.map(d => (
                <tr key={d.id} style={{ borderTop: '1px solid var(--border-subtle)' }}>
                  <td style={{ padding: '8px' }}><a href={'/api/documents/' + d.id}>{d.name}</a></td>
                  <td style={{ padding: '8px' }}>{R.roleLabel(data, d.role)}</td>
                  <td style={{ padding: '8px' }}>{taille(d.size)}</td>
                  <td style={{ padding: '8px' }}>{d.uploaded_by}</td>
                  <td style={{ padding: '8px' }}>{new Date(d.uploaded_at).toLocaleDateString('fr-FR')}</td>
                  <td style={{ padding: '8px', whiteSpace: 'nowrap', textAlign: 'right' }}>
                    <button onClick={() => copy(d)} style={{ border: 0, background: 'transparent', cursor: 'pointer', color: 'var(--text-muted)', marginRight: 8 }}>
                      <I n="link" style={{ width: 15, height: 15, verticalAlign: 'middle' }} /> {copied === d.id ? 'Copié' : 'Copier le lien'}
                    </button>
                    <button title="Supprimer" onClick={() => remove(d)} style={{ border: 0, background: 'transparent', cursor: 'pointer', color: 'var(--danger,#e5484d)' }}>
                      <I n="trash-2" style={{ width: 15, height: 15 }} />
                    </button>
                  </td>
                </tr>))}</tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}

window.Documents = Documents;
