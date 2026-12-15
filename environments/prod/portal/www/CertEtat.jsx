/* État des certificats émis — admin uniquement : liste, consultation, révocation,
   suppression du suivi. La création vit dans CertCreation.jsx.
   - Let's Encrypt par sous-domaine : /api/certs/letsencrypt
   - PKI interne OpenBao : /api/certs/pki
   Chaque composant porte son état : changer d'onglet le recharge, donc une
   émission faite dans l'onglet de création apparaît ici sans actualiser. */

const CERT_TABLE_LIMIT = 5;

function CertTable({ headers, rows, renderRow, emptyText, libraryTitle }) {
  const { Button, Dialog } = window.PortalAdminDesignSystem_d1545d;
  const [showAll, setShowAll] = React.useState(false);
  if (rows.length === 0) return <p style={cs.muted}>{emptyText}</p>;
  const renderTable = (list) => (
    <table style={cs.table}>
      <thead><tr>{headers.map((h, i) => <th key={i} style={cs.th}>{h}</th>)}</tr></thead>
      <tbody>{list.map(renderRow)}</tbody>
    </table>
  );
  return (
    <React.Fragment>
      {renderTable(rows.slice(0, CERT_TABLE_LIMIT))}
      {rows.length > CERT_TABLE_LIMIT && (
        <div style={{ marginTop: 8 }}>
          <Button variant="ghost" size="sm" icon={cIcon({ n: 'library' })} onClick={() => setShowAll(true)}>
            Voir toute la bibliothèque ({rows.length})
          </Button>
        </div>
      )}
      {showAll && (
        <Dialog title={libraryTitle} width={860} onClose={() => setShowAll(false)}>
          <div style={{ padding: 20, maxHeight: '70vh', overflowY: 'auto' }}>{renderTable(rows)}</div>
        </Dialog>
      )}
    </React.Fragment>
  );
}

function CertLeEtat() {
  const { Button, Banner, Dialog } = window.PortalAdminDesignSystem_d1545d;
  const [certs, setCerts] = React.useState([]);
  const [email, setEmail] = React.useState(null);
  const [loading, setLoading] = React.useState(true);
  const [err, setErr] = React.useState(null);
  const [actionErr, setActionErr] = React.useState(null);
  const [material, setMaterial] = React.useState(null); // {fqdn, cert, key, ...} affiché en Dialog
  const [materialErr, setMaterialErr] = React.useState(null);
  const [materialLoading, setMaterialLoading] = React.useState(null); // fqdn en cours de chargement

  const load = React.useCallback(() => {
    setLoading(true); setErr(null);
    window.PortalAPI.apiJson('/api/certs/letsencrypt')
      .then(d => { setCerts(Array.isArray(d.certs) ? d.certs : []); setEmail(d.email || null); setLoading(false); })
      .catch(e => { setErr(e); setLoading(false); });
  }, []);
  React.useEffect(load, [load]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const view = (fqdn) => {
    setMaterialErr(null); setMaterialLoading(fqdn);
    window.PortalAPI.apiJson('/api/certs/letsencrypt/' + encodeURIComponent(fqdn) + '/material')
      .then(d => { setMaterial(d); setMaterialLoading(null); })
      .catch(e => { setMaterialErr('Lecture impossible pour ' + fqdn + ' : ' + errorText(e)); setMaterialLoading(null); });
  };

  const remove = (fqdn) => {
    if (!confirm('Supprimer définitivement le suivi de « ' + fqdn + ' » ? Certificat et clé ne seront plus consultables ici.')) return;
    setActionErr(null);
    window.PortalAPI.api('/api/certs/letsencrypt/' + encodeURIComponent(fqdn), { method: 'DELETE' })
      .then(r => { if (r.ok) load(); else r.json().then(d => setActionErr(d.error || 'Suppression impossible')).catch(() => setActionErr('Suppression impossible')); })
      .catch(e => setActionErr('Suppression impossible : ' + errorText(e)));
  };

  return (
    <section>
      <h2 style={cs.h2}>Let's Encrypt — sous-domaines</h2>
      <p style={cs.intro}>
        Certificats émis par sous-domaine (validation DNS-01), avec leur échéance.
        L'émission se fait dans l'onglet « Nouveau Let's Encrypt ».
      </p>
      {email && (
        <p style={cs.muted}>
          Compte ACME : <strong>{email}</strong> (configuré dans l'inventaire, non modifiable ici).
        </p>
      )}
      {actionErr && <div style={{ marginBottom: 16 }}><Banner tone="error" title="Opération refusée">{actionErr}</Banner></div>}
      {err && <div style={{ marginBottom: 16 }}><Banner tone="error" title="Chargement impossible">{errorText(err)}</Banner></div>}
      {loading ? <p style={cs.muted}>Chargement…</p> : (
        <CertTable
          headers={['Sous-domaine', 'Émis le', 'Expire le', '']}
          rows={certs}
          emptyText="Aucun certificat par sous-domaine émis."
          libraryTitle="Bibliothèque — Let's Encrypt (sous-domaines)"
          renderRow={c => (
            <tr key={c.fqdn}>
              <td style={cs.td}>{c.fqdn}</td>
              <td style={cs.td}>{c.issued_at || '—'}</td>
              <td style={cs.td}>{c.expires_at || '—'}</td>
              <td style={{ ...cs.td, display: 'flex', gap: 6 }}>
                <Button variant="ghost" size="sm" onClick={() => view(c.fqdn)} disabled={materialLoading === c.fqdn}>
                  {materialLoading === c.fqdn ? 'Lecture…' : 'Voir / télécharger'}
                </Button>
                <Button variant="ghost" size="sm" onClick={() => remove(c.fqdn)}>Supprimer</Button>
              </td>
            </tr>
          )}
        />
      )}
      {materialErr && <div style={{ marginTop: 12 }}><Banner tone="error" title="Lecture impossible">{materialErr}</Banner></div>}

      {material ? <Dialog title={'Certificat LE — ' + material.fqdn} width={640} onClose={() => setMaterial(null)}>
        <div style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>
            {material.issued_at ? <span>Émis le {material.issued_at}</span> : null}
            {material.expires_at ? <span> — expire le {material.expires_at}</span> : null}
          </div>
          <PemBlock label="Certificat (public)" value={material.cert} onCopy={certCopy} onDownload={certDownload} filename={material.fqdn + '.crt'} />
          <PemBlock label="Clé privée" value={material.key} onCopy={certCopy} onDownload={certDownload} filename={material.fqdn + '.key'} warn />
          <ExportTable base={'/api/certs/letsencrypt/' + encodeURIComponent(material.fqdn)} />
        </div>
      </Dialog> : null}
    </section>
  );
}

function CertPkiEtat() {
  const { Button, Banner, Dialog } = window.PortalAdminDesignSystem_d1545d;
  const [status, setStatus] = React.useState(null);
  const [certs, setCerts] = React.useState([]);
  const [loading, setLoading] = React.useState(true);
  const [err, setErr] = React.useState(null);
  const [actionErr, setActionErr] = React.useState(null);
  const [material, setMaterial] = React.useState(null); // relecture a posteriori (persisté depuis 2026-09-23)
  const [materialErr, setMaterialErr] = React.useState(null);
  const [materialLoading, setMaterialLoading] = React.useState(null); // serial en cours de chargement

  const load = React.useCallback(() => {
    setLoading(true); setErr(null);
    window.PortalAPI.apiJson('/api/certs/pki')
      .then(d => { setStatus(d.status || null); setCerts(Array.isArray(d.certs) ? d.certs : []); setLoading(false); })
      .catch(e => { setErr(e); setLoading(false); });
  }, []);
  React.useEffect(load, [load]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const view = (serial) => {
    setMaterialErr(null); setMaterialLoading(serial);
    window.PortalAPI.apiJson('/api/certs/pki/' + encodeURIComponent(serial) + '/material')
      .then(d => { setMaterial(d); setMaterialLoading(null); })
      .catch(e => { setMaterialErr('Lecture impossible pour ' + serial + ' : ' + errorText(e)); setMaterialLoading(null); });
  };

  const revoke = (serial) => {
    if (!confirm('Révoquer le certificat « ' + serial + ' » ?')) return;
    setActionErr(null);
    window.PortalAPI.api('/api/certs/pki/' + encodeURIComponent(serial) + '/revoke', { method: 'POST' })
      .then(r => { if (r.ok) load(); else r.json().then(d => setActionErr(d.error || 'Révocation impossible')).catch(() => setActionErr('Révocation impossible')); })
      .catch(e => setActionErr('Révocation impossible : ' + errorText(e)));
  };

  const remove = (serial) => {
    if (!confirm('Supprimer définitivement le suivi de « ' + serial + ' » ? Le certificat/clé ne seront plus consultables ici. Sans effet sur un usage déjà en place ailleurs (pensez à révoquer si besoin).')) return;
    setActionErr(null);
    window.PortalAPI.api('/api/certs/pki/' + encodeURIComponent(serial), { method: 'DELETE' })
      .then(r => { if (r.ok) load(); else r.json().then(d => setActionErr(d.error || 'Suppression impossible')).catch(() => setActionErr('Suppression impossible')); })
      .catch(e => setActionErr('Suppression impossible : ' + errorText(e)));
  };

  return (
    <section>
      <h2 style={cs.h2}>PKI interne</h2>
      <p style={cs.intro}>
        Certificats émis par la PKI d'OpenBao. Certificat, clé privée et chaîne sont conservés
        (même coffre que les credentials utilisateur) : consultables et re-téléchargeables à tout
        moment. L'émission se fait dans l'onglet « Nouveau PKI interne ».
      </p>
      {actionErr && <div style={{ marginBottom: 16 }}><Banner tone="error" title="Opération refusée">{actionErr}</Banner></div>}
      {err && <div style={{ marginBottom: 16 }}><Banner tone="error" title="Chargement impossible">{errorText(err)}</Banner></div>}
      {!loading && status && (
        <div style={cs.statusCard}>
          <span>CA : <strong>{status.ca_present ? 'active' : 'absente'}</strong></span>
          {(status.roles || []).map(r => (
            <span key={r.name}>Rôle <strong>{r.name}</strong> : {r.present
              ? (r.allowed_domains || []).join(', ') + ', ' + (r.max_ttl_seconds ? Math.round(r.max_ttl_seconds / 86400) + ' jours max' : 'durée non lue')
              : <strong>absent d'OpenBao</strong>}</span>
          ))}
        </div>
      )}
      {loading ? <p style={cs.muted}>Chargement…</p> : (
        <CertTable
          headers={['Common name', 'Rôle', 'Usage', 'Demandé par', 'Expire le', 'État', '']}
          rows={certs}
          emptyText="Aucun certificat interne émis."
          libraryTitle="Bibliothèque — PKI interne"
          renderRow={c => (
            <tr key={c.serial_number}>
              <td style={cs.td}>{c.common_name}
                {((c.alt_names || []).length + (c.ip_sans || []).length) > 0 &&
                  <div style={cs.muted}>{[...(c.alt_names || []), ...(c.ip_sans || [])].join(', ')}</div>}</td>
              <td style={cs.td}>{c.role || 'internal'}</td>
              <td style={cs.td}>{c.usage || '—'}</td>
              <td style={cs.td}>{c.requested_by || '—'}</td>
              <td style={cs.td}>{c.expires_at || '—'}</td>
              {/* Même badge et même palette que l'onglet Inventaire (StatusBadge, CertInventaire.jsx). */}
              <td style={cs.td}>{c.revoked_at
                ? <span title={'Révoqué le ' + c.revoked_at}><StatusBadge label="Révoqué" tone="danger" /></span>
                : <StatusBadge label="Valide" tone="success" />}</td>
              <td style={{ ...cs.td, display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                <Button variant="ghost" size="sm" onClick={() => view(c.serial_number)} disabled={materialLoading === c.serial_number}>
                  {materialLoading === c.serial_number ? 'Lecture…' : 'Voir / télécharger'}
                </Button>
                {!c.revoked_at && <Button variant="ghost" size="sm" onClick={() => revoke(c.serial_number)}>Révoquer</Button>}
                <Button variant="ghost" size="sm" onClick={() => remove(c.serial_number)}>Supprimer</Button>
              </td>
            </tr>
          )}
        />
      )}
      {materialErr && <div style={{ marginTop: 12 }}><Banner tone="error" title="Lecture impossible">{materialErr}</Banner></div>}

      {material ? <Dialog title={'Certificat — ' + material.common_name} width={640} onClose={() => setMaterial(null)}>
        <div style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>
            Serial : <code style={{ fontFamily: 'var(--font-mono)' }}>{material.serial_number}</code>
            {material.issued_at ? <span> — émis le {material.issued_at}</span> : null}
            {material.expires_at ? <span> — expire le {material.expires_at}</span> : null}
          </div>
          <PemBlock label="Certificat (public)" value={material.certificate} onCopy={certCopy} onDownload={certDownload} filename={(material.serial_number || 'cert') + '.crt'} />
          <PemBlock label="Clé privée" value={material.private_key} onCopy={certCopy} onDownload={certDownload} filename={(material.serial_number || 'cert') + '.key'} warn />
          <ExportTable base={'/api/certs/pki/' + encodeURIComponent(material.serial_number)} />
        </div>
      </Dialog> : null}
    </section>
  );
}

window.CertLeEtat = CertLeEtat;
window.CertPkiEtat = CertPkiEtat;
