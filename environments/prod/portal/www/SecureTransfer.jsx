/* Hero 4 — Transfert sécurisé. Deux onglets :
   - Journal des scans (synthèse + moteur ClamAV + table, lignes infectées surlignées)
   - Drives (liste, taux de remplissage, purge unitaire ou en masse) */
function SecureTransfer(props) {
  const { Button, Badge, Select, Tabs, Dialog, Checkbox, Banner } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  // Journal des scans RÉEL : GET .../drives/scan-log -> {summary:{CLEAN,INFECTED,ERROR}, scans:[...]}.
  const [scans, setScans] = React.useState(null);        // null=chargement | [...]
  const [scanSummary, setScanSummary] = React.useState(null);
  const [scansErr, setScansErr] = React.useState(null);
  const [clamav, setClamav] = React.useState(null);      // {version, dbVersion, dbDate, signatures}
  React.useEffect(() => {
    window.PortalAPI.api('/api/vms/guacamole/agent/clamav/info')
      .then(r => r.json().catch(() => ({})).then(b => (r.ok ? (b.data || b) : null)))
      .then(setClamav).catch(() => setClamav(null));
  }, []);
  const loadScans = React.useCallback(() => {
    setScansErr(null);
    window.PortalAPI.api('/api/applications/guacamole-web/drives/scan-log')
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        if (ok) {
          setScanSummary(b.summary || {});
          setScans((b.scans || []).map(s => ({
            date: (s.scanned_at || '').replace('T', ' ').slice(0, 19), source: s.source,
            username: s.username, file: s.file_name, zone: s.zone, size_bytes: s.size_bytes,
            // verdict CLEAN/INFECTED/ERROR -> code interne pour les badges.
            verdict: s.verdict === 'INFECTED' ? 'infected' : s.verdict === 'ERROR' ? 'error' : 'sain',
            action: s.action, threat: s.threat,
          })));
        } else { setScans([]); setScansErr((b && b.error) || ('HTTP ' + status)); }
      })
      .catch(() => { setScans([]); setScansErr('Réseau indisponible'); });
  }, []);
  React.useEffect(() => { loadScans(); }, [loadScans]);
  const [tab, setTab] = React.useState('scans');
  // Drives RÉELS via l'agent hôte-Guacamole (GET .../drives -> [{name,file_count,size_bytes,mtime}]).
  const [drives, setDrives] = React.useState(null); // null=chargement | []=vide | [...]
  const [drivesErr, setDrivesErr] = React.useState(null);
  const [sel, setSel] = React.useState({});
  const [purge, setPurge] = React.useState(null); // {names:[], all?} | null
  const [purging, setPurging] = React.useState(false);

  const loadDrives = React.useCallback(() => {
    setDrivesErr(null);
    window.PortalAPI.api('/api/applications/guacamole-web/drives')
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        if (ok) setDrives((b.drives || []).map(d => ({ name: d.name, files: d.file_count, sizeBytes: d.size_bytes, mtime: d.mtime })));
        else { setDrives([]); setDrivesErr((b && b.error) || ('HTTP ' + status)); }
      })
      .catch(() => { setDrives([]); setDrivesErr('Réseau indisponible'); });
  }, []);
  React.useEffect(() => { loadDrives(); }, [loadDrives]);

  const fmtSize = (b) => b == null ? '—' : b >= 1e9 ? (b / 1e9).toFixed(1) + ' Go' : b >= 1e6 ? Math.round(b / 1e6) + ' Mo' : b >= 1e3 ? Math.round(b / 1e3) + ' Ko' : b + ' o';
  const fmtDate = (ep) => ep ? new Date(ep * 1000).toISOString().replace('T', ' ').slice(0, 16) : '—';

  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [tab, purge, drives]);

  const counts = {
    infected: (scanSummary && scanSummary.INFECTED) || 0,
    sain: (scanSummary && scanSummary.CLEAN) || 0,
    error: (scanSummary && scanSummary.ERROR) || 0,
  };
  const verdictBadge = {
    sain: <Badge tone="success">SAIN</Badge>,
    infected: <Badge tone="danger" solid>INFECTÉ</Badge>,
    error: <Badge tone="warning">ERREUR</Badge>,
  };
  const summary = [
    { n: counts.infected, label: 'Infectés', accent: 'var(--danger)', wash: 'var(--danger-wash)', icon: 'shield-alert' },
    { n: counts.sain, label: 'Sains', accent: 'var(--success)', wash: 'var(--success-wash)', icon: 'shield-check' },
    { n: counts.error, label: 'Erreurs', accent: 'var(--warning)', wash: 'var(--warning-wash)', icon: 'alert-octagon' },
  ];

  const selNames = Object.keys(sel).filter(k => sel[k]);
  const allChecked = (drives || []).length > 0 && selNames.length === (drives || []).length;
  const toggleAll = () => { const v = !allChecked; const next = {}; (drives || []).forEach(d => { next[d.name] = v; }); setSel(next); };
  const doPurge = () => {
    setPurging(true);
    const payload = purge.all ? { all: true } : { names: purge.names };
    window.PortalAPI.api('/api/applications/guacamole-web/drives/purge',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        setPurging(false); setSel({}); setPurge(null);
        if (!ok) { window.alert((b && b.error) || ('Purge impossible (HTTP ' + status + ').')); return; }
        loadDrives();
      })
      .catch(() => { setPurging(false); setPurge(null); window.alert('Purge impossible (réseau).'); });
  };

  const actions = tab === 'scans'
    ? (<>
        <div style={{ width: 180 }}>
          <Select options={[{ value: 'all', label: 'Tous les verdicts' }, { value: 'sain', label: 'Sains' }, { value: 'infected', label: 'Infectés' }, { value: 'error', label: 'Erreurs' }]} />
        </div>
        <Button variant="primary" size="sm" icon={<I n="refresh-cw" />} onClick={loadScans}>Rafraîchir</Button>
      </>)
    : (<>
        <Button variant="secondary" size="sm" icon={<I n="refresh-cw" />} onClick={loadDrives}>Rafraîchir</Button>
        {selNames.length > 0 && <Button variant="danger" icon={<I n="trash-2" />} onClick={() => setPurge({ names: selNames })}>Purger la sélection ({selNames.length})</Button>}
        <Button variant="secondary" icon={<I n="eraser" />} disabled={!(drives || []).length} onClick={() => setPurge({ all: true })}>Tout purger</Button>
      </>);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Transfert sécurisé', actions })}
      <div style={{ padding: '0 32px', background: 'var(--surface-card)', borderBottom: '1px solid var(--border-subtle)' }}>
        <Tabs active={tab} onChange={setTab} items={[
          { id: 'scans', label: 'Journal des scans', icon: <I n="scan-line" />, count: (scans || []).length },
          { id: 'drives', label: 'Drives', icon: <I n="hard-drive" />, count: (drives || []).length },
        ]} />
      </div>

      <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
        {tab === 'scans' && (
          <React.Fragment>
            {/* Sas antivirus ClamAV — version/signatures RÉELLES via l'agent + indicateurs du journal. */}
            <div style={sm.engine}>
              <span style={{ ...sm.iconTile, width: 36, height: 36, background: 'var(--success-wash)', color: 'var(--success)' }}><I n="shield-check" /></span>
              <div style={{ display: 'flex', gap: 28, flexWrap: 'wrap', alignItems: 'center' }}>
                <div><div style={sm.engLbl}>Moteur ClamAV</div><div style={sm.engVal}>{clamav && clamav.version ? clamav.version : '—'}</div></div>
                <div><div style={sm.engLbl}>Base de signatures</div><div style={sm.engVal}>{clamav && clamav.dbVersion ? '#' + clamav.dbVersion : '—'}{clamav && clamav.dbDate ? ' · ' + clamav.dbDate : ''}</div></div>
                <div><div style={sm.engLbl}>Signatures</div><div style={sm.engVal}>{clamav && clamav.signatures != null ? clamav.signatures.toLocaleString('fr-FR') : '—'}</div></div>
                <div><div style={sm.engLbl}>Fichiers scannés</div><div style={sm.engVal}>{scans ? scans.length : '—'}</div></div>
              </div>
              <Button variant="secondary" size="sm" icon={<I n="refresh-cw" />} style={{ marginLeft: 'auto' }} onClick={loadScans}>Rafraîchir</Button>
            </div>
            {scansErr && <div style={{ margin: '12px 0' }}><Banner tone="danger" title="Journal indisponible">{scansErr}</Banner></div>}
            {scans === null && <div style={{ color: 'var(--text-muted)', fontSize: 14, marginTop: 12 }}>Chargement du journal…</div>}

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 16, margin: '20px 0 24px' }}>
              {summary.map(s => (
                <div key={s.label} style={{ ...sm.card, borderLeft: `3px solid ${s.accent}` }}>
                  <div style={{ ...sm.iconTile, background: s.wash, color: s.accent }}><I n={s.icon} /></div>
                  <div>
                    <div style={{ fontSize: 28, fontWeight: 700, color: 'var(--text-strong)', lineHeight: 1 }}>{s.n}</div>
                    <div style={sm.label}>{s.label}</div>
                  </div>
                </div>
              ))}
            </div>

            <div style={st.card}>
              <div style={{ overflowX: 'auto' }}>
                <table style={st.table}>
                  <thead><tr>{['Date', 'Source', 'Utilisateur', 'Fichier', 'Sens', 'Taille', 'Verdict', 'Action', 'Menace'].map(h => <th key={h} style={st.th}>{h}</th>)}</tr></thead>
                  <tbody>
                    {(scans || []).map((row, i) => {
                      const bad = row.verdict === 'infected'; const err = row.verdict === 'error';
                      return (
                        <tr key={i} style={{ background: bad ? 'var(--danger-wash)' : err ? 'var(--warning-wash)' : 'transparent' }}
                          onMouseEnter={e => { if (!bad && !err) e.currentTarget.style.background = 'var(--surface-hover)'; }}
                          onMouseLeave={e => { if (!bad && !err) e.currentTarget.style.background = 'transparent'; }}>
                          <td style={{ ...st.td, color: 'var(--text-muted)', fontVariantNumeric: 'tabular-nums' }}>{row.date}</td>
                          <td style={st.td}>{row.source || 'local'}</td>
                          <td style={st.td}>{row.user}</td>
                          <td style={st.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 13, color: 'var(--text-strong)' }}>{row.file}</span></td>
                          <td style={st.td}>{row.dir === 'in' ? <span style={{ ...dir.base, color: 'var(--accent)' }}><I n="arrow-down-left" /> Entrée</span> : <span style={{ ...dir.base, color: 'var(--text-muted)' }}><I n="arrow-up-right" /> Sortie</span>}</td>
                          <td style={{ ...st.td, fontFamily: 'var(--font-mono)', fontSize: 13, color: 'var(--text-body)' }}>{row.size}</td>
                          <td style={st.td}>{verdictBadge[row.verdict]}</td>
                          <td style={{ ...st.td, color: 'var(--text-muted)' }}>{row.action}</td>
                          <td style={st.td}>{row.threat ? <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--danger-text)' }}>{row.threat}</span> : <span style={{ color: 'var(--text-faint)' }}>—</span>}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </React.Fragment>
        )}

        {tab === 'drives' && (
          <React.Fragment>
            {drivesErr && <div style={{ marginBottom: 16 }}><Banner tone="danger" title="Drives indisponibles">{drivesErr} — agent hôte-Guacamole injoignable ou non configuré.</Banner></div>}
            {drives === null ? (
              <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement des drives…</div>
            ) : drives.length === 0 && !drivesErr ? (
              <div style={{ color: 'var(--text-faint)', fontSize: 14 }}>Aucun drive.</div>
            ) : drives.length > 0 && (
          <div style={st.card}>
            <table style={st.table}>
              <thead>
                <tr>
                  <th style={{ ...st.th, width: 36 }}><Checkbox checked={allChecked} onChange={toggleAll} /></th>
                  {['Drive (utilisateur)', 'Taille', 'Fichiers', 'Dernière activité', ''].map(h => <th key={h} style={st.th}>{h}</th>)}
                </tr>
              </thead>
              <tbody>
                {drives.map(d => {
                  const checked = !!sel[d.name];
                  return (
                    <tr key={d.name} style={{ background: checked ? 'var(--surface-selected)' : 'transparent' }}>
                      <td style={st.td}><Checkbox checked={checked} onChange={() => setSel(s => ({ ...s, [d.name]: !s[d.name] }))} /></td>
                      <td style={st.td}><span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--text-strong)', fontSize: 13 }}>{d.name}</span></td>
                      <td style={{ ...st.td, fontVariantNumeric: 'tabular-nums' }}>{fmtSize(d.sizeBytes)}</td>
                      <td style={{ ...st.td, fontVariantNumeric: 'tabular-nums' }}>{d.files}</td>
                      <td style={{ ...st.td, color: 'var(--text-muted)' }}>{fmtDate(d.mtime)}</td>
                      <td style={{ ...st.td, textAlign: 'right' }}>
                        <Button variant="secondary" size="sm" icon={<I n="trash-2" />} onClick={() => setPurge({ names: [d.name] })}>Purger</Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
            )}
          </React.Fragment>
        )}
      </div>

      {purge && (
        <Dialog title={purge.all ? 'Purger tous les drives' : purge.names.length > 1 ? `Purger ${purge.names.length} drives` : 'Purger le drive'} onClose={() => setPurge(null)}
          footer={<>
            <Button variant="secondary" onClick={() => setPurge(null)}>Annuler</Button>
            <Button variant="danger" icon={<I n="trash-2" />} onClick={doPurge} disabled={purging}>{purging ? 'Purge…' : 'Confirmer la purge'}</Button>
          </>}>
          <p style={{ margin: '0 0 12px', color: 'var(--text-body)' }}>
            Cette action vide définitivement {purge.all ? 'l\'ensemble des drives' : purge.names.length > 1 ? 'les drives sélectionnés' : 'le drive'} et supprime tous les fichiers stockés. Elle est irréversible.
          </p>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
            {(purge.names || []).map(n => <Badge key={n} tone="neutral" mono>{n}</Badge>)}
          </div>
        </Dialog>
      )}
    </div>
  );
}

const sm = {
  engine: { display: 'flex', alignItems: 'center', gap: 16, background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '14px 18px', boxShadow: 'var(--shadow-sm)' },
  engLbl: { fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)' },
  engVal: { fontSize: 13, fontWeight: 600, color: 'var(--text-strong)', fontFamily: 'var(--font-mono)', marginTop: 2 },
  card: { display: 'flex', alignItems: 'center', gap: 16, background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '18px 20px', boxShadow: 'var(--shadow-sm)' },
  iconTile: { width: 42, height: 42, flex: '0 0 auto', borderRadius: 10, display: 'flex', alignItems: 'center', justifyContent: 'center' },
  label: { fontSize: 12, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-muted)', marginTop: 4 },
};
const st = {
  card: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', boxShadow: 'var(--shadow-sm)' },
  table: { width: '100%', borderCollapse: 'collapse', minWidth: 920 },
  th: { textAlign: 'left', padding: '10px 14px', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)', whiteSpace: 'nowrap' },
  td: { padding: '10px 14px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, whiteSpace: 'nowrap', verticalAlign: 'middle' },
};
const dir = { base: { display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 13, fontWeight: 500 } };

window.SecureTransfer = SecureTransfer;
