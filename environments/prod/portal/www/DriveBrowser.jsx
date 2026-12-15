/* Mes fichiers (drive) — vue UTILISATEUR du lecteur réseau Guacamole personnel.
   Données RÉELLES : GET /api/applications/guacamole-web/drives/files (fichiers du
   drive de l'utilisateur courant, isolé côté serveur par oauth2-proxy). Actions :
   - télécharger (ancre directe vers /drives/file?path=, cookie de session)
   - supprimer (DELETE /drives/file?path=)
   - transférer vers Fichiers (POST /drives/file/transfer?path=), si transferToFichiers
     (Fichiers déployé) : déplacement
   Équivalent détaillé de l'extension de transfert de fichiers ; affiche aussi le
   verdict du sas antivirus (ClamAV) quand il est disponible. Pas de mock. */
function DriveBrowser(props) {
  const { Button, Badge, Banner } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const [data, setData] = React.useState(null);   // {files, count, total_bytes} | null
  const [loading, setLoading] = React.useState(true);
  const [err, setErr] = React.useState(null);
  const [confirm, setConfirm] = React.useState(null);  // path en attente de confirmation
  const [busy, setBusy] = React.useState(null);        // path en cours de suppression
  const [moving, setMoving] = React.useState(null);    // path en cours de transfert vers Fichiers
  const [busyTop, setBusyTop] = React.useState(null);  // 'scan' | 'upload' | null
  const [notice, setNotice] = React.useState(null);    // {tone, title, msg}
  const [pending, setPending] = React.useState([]);    // noms en attente d'arrivée au drive (post-upload)
  const fileInput = React.useRef(null);

  const load = React.useCallback(() => {
    setLoading(true); setErr(null);
    window.PortalAPI.apiJson('/api/applications/guacamole-web/drives/files')
      .then(d => { setData(d); setLoading(false); })
      .catch(code => { setErr(code === 503 ? 'service' : 'erreur'); setLoading(false); });
  }, []);

  // Après un upload, le fichier transite staging -> scan AV -> drive (~10-15 s).
  // On poll la liste jusqu'à son arrivée puis on arrête. Garde-fou : ~60 s max
  // (un fichier infecté est mis en quarantaine et n'arrivera jamais au drive).
  const polling = pending.length > 0;
  React.useEffect(() => {
    if (!polling) return;
    let n = 0;
    const iv = setInterval(() => {
      n += 1;
      window.PortalAPI.apiJson('/api/applications/guacamole-web/drives/files')
        .then(d => {
          setData(d);
          const have = new Set([...(d.files || []).map(f => f.name), ...(d.files || []).map(f => f.path)]);
          setPending(prev => prev.filter(nm => !have.has(nm)));
        })
        .catch(() => {});
      if (n >= 20) setPending([]);   // stop après ~60 s même si rien n'arrive
    }, 3000);
    return () => clearInterval(iv);
  }, [polling]);
  React.useEffect(() => { load(); }, [load]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [data, loading, confirm, busy, moving, busyTop, notice, pending.length]);

  const files = (data && data.files) || [];
  const dlHref = (p) => window.PortalAPI.base + '/api/applications/guacamole-web/drives/file?path=' + encodeURIComponent(p);
  const del = (p) => {
    setBusy(p);
    window.PortalAPI.api('/api/applications/guacamole-web/drives/file?path=' + encodeURIComponent(p), { method: 'DELETE' })
      .then(r => { if (!r.ok) throw r.status; return r.json(); })
      .then(() => { setConfirm(null); setBusy(null); load(); })
      .catch(() => { setBusy(null); setErr('delete'); });
  };

  // Déplacer vers Fichiers (dossier « Depuis Guacamole ») : le fichier quitte le
  // drive une fois le dépôt confirmé par Fichiers.
  const transfer = (p) => {
    setMoving(p); setNotice(null);
    window.PortalAPI.api('/api/applications/guacamole-web/drives/file/transfer?path=' + encodeURIComponent(p), { method: 'POST' })
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, b })))
      .then(({ ok, b }) => {
        setMoving(null);
        if (!ok) { setNotice({ tone: 'danger', title: 'Transfert vers Fichiers échoué', msg: (b && b.error) || '' }); return; }
        setNotice(b.deletedFromDrive
          ? { tone: 'success', title: 'Transféré vers Fichiers', msg: p + ' est dans le dossier « ' + b.folder + ' » de Fichiers.' }
          : { tone: 'warning', title: 'Copié vers Fichiers', msg: p + ' est dans le dossier « ' + b.folder + ' » de Fichiers, mais n\'a pas pu être retiré de Mes fichiers.' });
        load();
      })
      .catch(() => { setMoving(null); setNotice({ tone: 'danger', title: 'Transfert vers Fichiers échoué', msg: 'Service indisponible.' }); });
  };

  const fmtB = (b) => { if (b == null) return '—'; if (b < 1024) return b + ' o'; if (b < 1e6) return (b / 1024).toFixed(0) + ' Ko'; if (b < 1e9) return (b / 1e6).toFixed(1) + ' Mo'; return (b / 1e9).toFixed(2) + ' Go'; };
  const fmtD = (s) => { if (!s) return '—'; try { return new Date(s * 1000).toLocaleString('fr-FR'); } catch (e) { return '—'; } };
  const scanBadge = (v) => {
    if (!v || !v.verdict) return <span style={{ color: 'var(--text-faint)', fontSize: 12 }}>—</span>;
    if (v.verdict === 'CLEAN') return <Badge tone="success">Sain</Badge>;
    if (v.verdict === 'INFECTED') return <Badge tone="danger" solid>Infecté</Badge>;
    return <Badge tone="warning">{v.verdict}</Badge>;
  };

  // Relancer un scan ClamAV du dossier (la log est déposée dans le drive).
  const doScan = () => {
    setBusyTop('scan'); setNotice(null);
    window.PortalAPI.api('/api/applications/guacamole-clamav/scan', { method: 'POST' })
      .then(r => r.json().then(b => ({ ok: r.ok, b })))
      .then(({ ok, b }) => {
        setBusyTop(null);
        if (!ok) { setNotice({ tone: 'danger', title: 'Scan échoué', msg: (b && b.error) || '' }); return; }
        const v = b.verdict;
        setNotice({
          tone: v === 'INFECTED' ? 'danger' : v === 'ERROR' ? 'warning' : 'success',
          title: v === 'INFECTED' ? 'Menace détectée' : v === 'ERROR' ? 'Scan terminé avec erreurs' : 'Scan terminé — aucune menace',
          msg: 'Journal : ' + b.logFile + (b.infected && b.infected.length ? ' · Infectés : ' + b.infected.join(', ') : ''),
        });
        load();
      })
      .catch(() => { setBusyTop(null); setNotice({ tone: 'danger', title: 'Scan échoué', msg: 'Service indisponible.' }); });
  };
  // Téléverser : passe par le SAS antivirus (staging -> scan -> drive).
  const onPick = (e) => {
    const fl = Array.from(e.target.files || []);
    e.target.value = '';
    if (!fl.length) return;
    // Rejet CÔTÉ CLIENT des fichiers trop gros AVANT tout envoi : message clair,
    // pas de reset de connexion opaque (l'agent renvoie 413 en cours d'envoi sinon).
    // Limite = celle de l'agent drive, exposée par l'API (maxUploadBytes).
    const maxBytes = (data && data.maxUploadBytes) || 524288000;
    const tooBig = fl.filter(f => f.size > maxBytes);
    const okFiles = fl.filter(f => f.size <= maxBytes);
    const tooBigNote = tooBig.length
      ? tooBig.length + ' fichier(s) trop volumineux (max ' + fmtB(maxBytes) + ') : '
        + tooBig.map(f => f.name).join(', ')
      : '';
    if (!okFiles.length) {
      setNotice({ tone: 'danger', title: 'Fichier trop volumineux', msg: tooBigNote });
      return;
    }
    setBusyTop('upload'); setNotice(null);
    // Étape 1 : ticket court auth-gardé (petit POST, passe par l'auth-request oauth2).
    // Étape 2 : envoi du fichier sur le path BYPASSÉ — gros body OK — ticket en header.
    const base = window.PortalAPI.base;
    const up = (f) =>
      window.PortalAPI.api('/api/applications/guacamole-web/drives/upload-ticket', { method: 'POST' })
        .then(r => r.ok ? r.json() : Promise.reject(r.status))
        .then(t => fetch(base + '/api/applications/guacamole-web/drives/upload?name=' + encodeURIComponent(f.name), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'X-Upload-Ticket': t.ticket },
          body: f,
        }))
        .then(r => { if (!r.ok) return Promise.reject(r.status); });
    Promise.allSettled(okFiles.map(up)).then(res => {
      setBusyTop(null);
      const okNames = okFiles.filter((f, i) => res[i].status === 'fulfilled').map(f => f.name);
      const ko = res.length - okNames.length;
      const parts = [];
      if (tooBig.length) parts.push(tooBigNote);
      if (ko) parts.push(ko + ' envoi(s) échoué(s)');
      setNotice(parts.length ? { tone: 'warning', title: 'Certains fichiers non envoyés', msg: parts.join(' · ') } : null);
      // Déclenche l'attente animée : on guette l'arrivée au drive après le scan.
      if (okNames.length) setPending(p => [...new Set([...p, ...okNames])]);
    });
  };

  const maxUpBytes = (data && data.maxUploadBytes) || 524288000;
  const totalLabel = data ? data.count + ' fichier' + (data.count > 1 ? 's' : '') + ' · ' + fmtB(data.total_bytes) + ' · max ' + fmtB(maxUpBytes) + ' / fichier' : '';
  const actions = (
    <span style={{ display: 'inline-flex', gap: 8 }}>
      <input ref={fileInput} type="file" multiple style={{ display: 'none' }} onChange={onPick} />
      <Button variant="secondary" icon={<I n="upload" />} onClick={() => fileInput.current && fileInput.current.click()} disabled={!!busyTop}>{busyTop === 'upload' ? 'Envoi…' : 'Téléverser'}</Button>
      <Button variant="secondary" icon={<I n="shield-check" />} onClick={doScan} disabled={!!busyTop}>{busyTop === 'scan' ? 'Scan…' : 'Relancer un scan'}</Button>
      <Button variant="secondary" icon={<I n="refresh-cw" />} onClick={load} disabled={!!busyTop}>Rafraîchir</Button>
    </span>
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <style>{'@keyframes dz-spin{to{transform:rotate(360deg)}}@keyframes dz-pulse{0%,100%{opacity:1}50%{opacity:.45}}'}</style>
      {window.PageHeader({ title: 'Mes fichiers (drive)', subtitle: totalLabel, actions })}
      <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
        <div style={{ marginBottom: 20 }}>
          <Banner tone="neutral" title="Lecteur réseau partagé">
            Ces fichiers transitent par le lecteur « Partage » des sessions RDP (bastion Guacamole).
            Téléchargement, suppression, téléversement et relance d'une analyse antivirus possibles — sans ouvrir de session.
            Tout téléversement passe par le sas antivirus (analyse ClamAV avant livraison) ; les fichiers sont isolés, accès strictement personnel.
          </Banner>
        </div>

        {pending.length > 0 && (
          <div style={db.waiting}>
            <span style={{ display: 'inline-flex', animation: 'dz-spin 0.9s linear infinite' }}><I n="loader-circle" style={{ width: 18, height: 18 }} /></span>
            <span style={{ animation: 'dz-pulse 1.4s ease-in-out infinite' }}>
              Analyse antivirus en cours — en attente de {pending.length} fichier{pending.length > 1 ? 's' : ''} :{' '}
              <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12.5 }}>{pending.join(', ')}</span>
            </span>
          </div>
        )}

        {notice && (
          <div style={{ marginBottom: 16 }}>
            <Banner tone={notice.tone} title={notice.title}>{notice.msg}</Banner>
          </div>
        )}

        {err === 'service' && <Banner tone="warning" title="Drive non disponible">Le service de drive n'est pas configuré sur cette instance.</Banner>}
        {err === 'erreur' && <Banner tone="danger" title="Erreur">Impossible de charger les fichiers (drive injoignable).</Banner>}
        {err === 'delete' && <Banner tone="danger" title="Suppression échouée">Le fichier n'a pas pu être supprimé.</Banner>}

        {loading && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement des fichiers…</div>}

        {!loading && !err && files.length === 0 && (
          <div style={db.empty}>
            <I n="folder-open" style={{ width: 40, height: 40, color: 'var(--text-faint)' }} />
            <div style={{ fontSize: 15, fontWeight: 600, color: 'var(--text-muted)' }}>Le drive est vide</div>
            <div style={{ fontSize: 13, color: 'var(--text-faint)' }}>Les fichiers échangés via le lecteur « Partage » des sessions RDP apparaîtront ici.</div>
          </div>
        )}

        {!loading && files.length > 0 && (
          <div style={db.card}>
            <table style={db.table}>
              <thead>
                <tr>
                  <th style={db.th}>Fichier</th>
                  <th style={{ ...db.th, textAlign: 'right' }}>Taille</th>
                  <th style={db.th}>Modifié</th>
                  <th style={db.th}>Antivirus</th>
                  <th style={{ ...db.th, textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {files.map(f => {
                  const confirming = confirm === f.path;
                  const deleting = busy === f.path;
                  return (
                    <tr key={f.path}>
                      <td style={db.td}>
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 9 }}>
                          <I n="file" style={{ width: 16, height: 16, color: 'var(--text-faint)' }} />
                          <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12.5, color: 'var(--text-strong)', wordBreak: 'break-all' }}>{f.path}</span>
                        </span>
                      </td>
                      <td style={{ ...db.td, textAlign: 'right', fontVariantNumeric: 'tabular-nums', color: 'var(--text-body)' }}>{fmtB(f.size_bytes)}</td>
                      <td style={{ ...db.td, color: 'var(--text-muted)', fontSize: 12.5 }}>{fmtD(f.mtime)}</td>
                      <td style={db.td}>{scanBadge(f.scan)}</td>
                      <td style={{ ...db.td, textAlign: 'right' }}>
                        {confirming ? (
                          <span style={{ display: 'inline-flex', gap: 8, alignItems: 'center', justifyContent: 'flex-end' }}>
                            <span style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>Supprimer ?</span>
                            <Button variant="danger" size="sm" onClick={() => del(f.path)} disabled={deleting}>{deleting ? '…' : 'Oui'}</Button>
                            <Button variant="ghost" size="sm" onClick={() => setConfirm(null)} disabled={deleting}>Non</Button>
                          </span>
                        ) : (
                          <span style={{ display: 'inline-flex', gap: 8, justifyContent: 'flex-end' }}>
                            <a href={dlHref(f.path)} download style={db.dl} title="Télécharger"><I n="download" style={{ width: 15, height: 15 }} /> Télécharger</a>
                            {data && data.transferToFichiers && <Button variant="ghost" size="sm" icon={<I n="folder-up" />} onClick={() => transfer(f.path)} disabled={moving === f.path} title="Déplacer vers Fichiers, dossier « Depuis Guacamole »">{moving === f.path ? 'Transfert…' : 'Transférer vers Fichiers'}</Button>}
                            <Button variant="ghost" size="sm" icon={<I n="trash-2" />} onClick={() => setConfirm(f.path)}>Supprimer</Button>
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

const db = {
  card: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', boxShadow: 'var(--shadow-sm)' },
  table: { width: '100%', borderCollapse: 'collapse' },
  th: { textAlign: 'left', padding: '11px 16px', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)' },
  td: { padding: '12px 16px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, verticalAlign: 'middle' },
  dl: { display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5, fontWeight: 600, color: 'var(--text-link)', textDecoration: 'none', padding: '5px 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--border-subtle)' },
  empty: { display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 10, padding: '64px 0', textAlign: 'center' },
  waiting: { display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16, padding: '12px 16px', borderRadius: 'var(--radius-lg)', border: '1px solid var(--border-subtle)', background: 'var(--surface-sunken)', color: 'var(--text-muted)', fontSize: 13.5 },
};

window.DriveBrowser = DriveBrowser;
