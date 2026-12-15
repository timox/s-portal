/* Certificats — admin uniquement.
   - Inventaire et contrôle DNS (lecture seule) : CertInventaire.jsx
   - État des certificats émis : CertEtat.jsx (Let's Encrypt, PKI interne)
   - Création : CertCreation.jsx (Let's Encrypt par DNS-01, PKI interne)
   - Wildcard envoyé par un admin (PEM + clé + intermédiaires), stocké dans
     OpenBao avec tous ses formats : /api/certs/wildcard
   Le renouvellement du wildcard Let's Encrypt (DNS-01 manuel) reste géré à la
   main par renew-letsencrypt.sh : le wildcard d'ici est une bibliothèque de
   formats, pas ce qu'Ansible déploie.

   Erreurs et confirmations en Banner/Dialog persistants (pas d'alert() qui
   disparaît) : chaque échec est aussi journalisé côté credentials-api
   (routes/certs.py), donc visible dans le même Grafana/Loki que le reste de
   l'infra — c'est l'historique demandé, pas une UI de logs à réinventer ici. */

const cIcon = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;

const errorText = (err) => typeof err === 'number' ? 'Erreur HTTP ' + err : ((err && err.message) || String(err || 'Erreur inconnue'));

/* Onglets de la page. Un nouvel écran = une entrée ici + un bloc `tab === id`
   dans Certificats(). */
const CERT_TABS = [
  { id: 'inventaire', label: 'Inventaire', icon: 'list-checks' },
  { id: 'dns', label: 'DNS', icon: 'globe' },
  { id: 'etat-le', label: 'Let\'s Encrypt', icon: 'shield-check' },
  { id: 'creer-le', label: 'Nouveau Let\'s Encrypt', icon: 'shield-plus' },
  { id: 'etat-pki', label: 'PKI interne', icon: 'key-round' },
  { id: 'creer-pki', label: 'Nouveau PKI interne', icon: 'shield-plus' },
  { id: 'wildcard', label: 'Wildcard', icon: 'asterisk' },
];

function Certificats() {
  const { Button, Banner, Tabs } = window.PortalAdminDesignSystem_d1545d;
  const [tab, setTab] = React.useState('inventaire');

  const [wc, setWc] = React.useState(null); // {present, fqdn, ...} ou null tant que non chargé
  const [wcErr, setWcErr] = React.useState(null);
  const [wcCert, setWcCert] = React.useState('');
  const [wcKey, setWcKey] = React.useState('');
  const [wcChain, setWcChain] = React.useState('');
  const [wcKeyPassword, setWcKeyPassword] = React.useState('');
  const [wcSaving, setWcSaving] = React.useState(false);
  const [wcActionErr, setWcActionErr] = React.useState(null);
  const [wcMaterial, setWcMaterial] = React.useState(null); // PEM affichés dans la section

  const loadWc = React.useCallback(() => {
    setWcErr(null);
    window.PortalAPI.apiJson('/api/certs/wildcard').then(d => {
      setWc(d);
      if (!d.present) { setWcMaterial(null); return; }
      window.PortalAPI.apiJson('/api/certs/wildcard/material').then(setWcMaterial)
        .catch(e => setWcErr(new Error('Lecture des PEM impossible : ' + errorText(e))));
    }).catch(e => setWcErr(e));
  }, []);
  React.useEffect(() => { loadWc(); }, [loadWc]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const wcKeyEncrypted = /ENCRYPTED/.test(wcKey);

  const saveWc = () => {
    setWcActionErr(null);
    if (!wcCert.trim() || !wcKey.trim()) { setWcActionErr('Certificat et clé privée requis.'); return; }
    if (wcKeyEncrypted && !wcKeyPassword) { setWcActionErr('Mot de passe de la clé privée requis.'); return; }
    if (wc && wc.present && !confirm('Remplacer le wildcard enregistré (' + wc.fqdn + ', expire le ' + wc.expires_at + ') ?')) return;
    setWcActionErr(null); setWcSaving(true);
    // Ticket court (appel authentifié) puis envoi sur un path que HAProxy ne passe
    // pas par l'auth-request (corps trop gros pour son tampon) : même mécanisme que
    // l'envoi de fichiers de « Mes fichiers ».
    const fail = (msg) => setWcActionErr(msg);
    window.PortalAPI.api('/api/certs/wildcard/upload-ticket', { method: 'POST' })
      .then(t => t.ok ? t.json() : t.json().then(d => Promise.reject(new Error(d.error || 'Ticket refusé'))))
      .then(t => window.PortalAPI.api('/api/certs/wildcard/upload', {
        method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-Upload-Ticket': t.ticket },
        body: JSON.stringify({ cert: wcCert, key: wcKey, chain: wcChain, key_password: wcKeyEncrypted ? wcKeyPassword : '' }),
      }))
      .then(r => r.ok
        ? r.json().then(() => { setWcCert(''); setWcKey(''); setWcChain(''); setWcKeyPassword(''); loadWc(); })
        : r.json().then(d => fail(d.error || 'Enregistrement refusé')).catch(() => fail('Enregistrement refusé (HTTP ' + r.status + ')')))
      .catch(e => setWcActionErr('Enregistrement impossible : ' + errorText(e)))
      .finally(() => setWcSaving(false));
  };

  const deleteWc = () => {
    if (!confirm('Supprimer définitivement le wildcard enregistré ? Certificat, clé et tous les formats disparaissent d\'OpenBao. Sans effet sur le certificat déployé par Ansible.')) return;
    setWcActionErr(null);
    window.PortalAPI.api('/api/certs/wildcard', { method: 'DELETE' })
      .then(r => { if (r.ok) loadWc(); else r.json().then(d => setWcActionErr(d.error || 'Suppression impossible')).catch(() => setWcActionErr('Suppression impossible')); })
      .catch(e => setWcActionErr('Suppression impossible : ' + errorText(e)));
  };

  const copy = certCopy;
  const download = certDownload;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Certificats', subtitle: "Inventaire, DNS des noms exposés, wildcard, Let's Encrypt et PKI interne : état et création" })}
      <div style={{ padding: '0 32px' }}>
        <Tabs active={tab} onChange={setTab} items={CERT_TABS.map(t => ({ id: t.id, label: t.label, icon: cIcon({ n: t.icon }) }))} />
      </div>
      <div style={{ flex: 1, overflowY: 'auto', padding: 32, display: 'flex', flexDirection: 'column', gap: 32 }}>

        {tab === 'inventaire' && <CertInventory />}
        {tab === 'dns' && <DnsCheck />}
        {tab === 'etat-le' && <CertLeEtat />}
        {tab === 'etat-pki' && <CertPkiEtat />}
        {tab === 'creer-le' && <CertCreateLe />}
        {tab === 'creer-pki' && <CertCreatePki />}

        {tab === 'wildcard' && <React.Fragment>
        <section>
          <h2 style={cs.h2}>Wildcard</h2>
          <p style={cs.intro}>
            Certificat wildcard envoyé en PEM (certificat, clé privée,
            intermédiaires). Il est vérifié, conservé dans OpenBao, puis
            téléchargeable ci-dessous dans tous les formats. Ce n'est pas le
            certificat déployé par Ansible.
          </p>
          {wcActionErr && <div style={{ marginBottom: 16 }}><Banner tone="error" title="Opération refusée">{wcActionErr}</Banner></div>}
          {wcErr && <div style={{ marginBottom: 16 }}><Banner tone="error" title="Chargement impossible">{errorText(wcErr)}</Banner></div>}
          {wc && wc.present && (
            <React.Fragment>
              <div style={cs.statusCard}>
                <span>Nom : <strong>{wc.fqdn}</strong></span>
                <span>SAN : <strong>{(wc.sans || []).join(', ')}</strong></span>
                <span>Émis par : <strong>{wc.issuer}</strong></span>
                <span>Expire le : <strong>{wc.expires_at}</strong></span>
                <span>Intermédiaires : <strong>{wc.chain_length}</strong></span>
                <span>Envoyé par : <strong>{wc.uploaded_by}</strong> le {wc.uploaded_at}</span>
                <span>Empreinte SHA-256 : <code style={{ fontFamily: 'var(--font-mono)', fontSize: 11 }}>{wc.sha256}</code></span>
              </div>
              {wcMaterial && <div style={{ display: 'flex', flexDirection: 'column', gap: 14, marginBottom: 16 }}>
                <PemBlock label="Certificat seul (PEM)" value={wcMaterial.cert} onCopy={copy} onDownload={download} filename="wildcard.crt" />
                <PemBlock label="Autorités intermédiaires seules (PEM)" value={wcMaterial.chain} onCopy={copy} onDownload={download} filename="wildcard.chain.pem" />
                <PemBlock label="Clé privée déchiffrée (PKCS#8)" value={wcMaterial.key} onCopy={copy} onDownload={download} filename="wildcard.key" warn />
              </div>}
              <ExportTable base="/api/certs/wildcard" />
              <div style={{ display: 'flex', gap: 6, marginTop: 12 }}>
                <Button variant="ghost" size="sm" onClick={deleteWc}>Supprimer</Button>
              </div>
            </React.Fragment>
          )}
          {wc && !wc.present && <p style={cs.muted}>Aucun wildcard enregistré.</p>}
          <h3 style={{ ...cs.h2, fontSize: 14, marginTop: 20 }}>{wc && wc.present ? 'Remplacer le wildcard' : 'Enregistrer un wildcard'}</h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <PemInput label="Certificat (.pem, .crt) — intermédiaires acceptés à la suite" value={wcCert} onChange={setWcCert} />
            <PemInput label="Clé privée (.key, .pem) — chiffrée ou non" value={wcKey} onChange={setWcKey} />
            <PemInput label="Intermédiaires (facultatif si déjà dans le certificat)" value={wcChain} onChange={setWcChain} />
            {wcKeyEncrypted && <div>
              <p style={cs.muted}>Clé privée chiffrée : elle est déchiffrée à l'envoi et conservée sans mot de passe dans OpenBao.</p>
              <input type="password" placeholder="Mot de passe de la clé privée" value={wcKeyPassword}
                onChange={e => setWcKeyPassword(e.target.value)} style={cs.pwInput} autoComplete="off" />
            </div>}
            <div>
              <Button variant="primary" size="sm" icon={cIcon({ n: 'upload' })} onClick={saveWc} disabled={wcSaving}>
                {wcSaving ? 'Enregistrement…' : 'Enregistrer dans OpenBao'}
              </Button>
            </div>
          </div>
        </section>
        </React.Fragment>}
      </div>

    </div>
  );
}

let certFormatsCache = null;

/* Formats téléchargeables, catalogue servi par /api/certs/formats. Les formats
   protégés (.pfx, .p12, .jks, clé chiffrée) sont produits à chaque téléchargement :
   le clic ouvre une fenêtre qui demande le mot de passe (deux saisies), transmis en
   en-tête. Rien n'est verrouillé par un mot de passe d'émission. */
function ExportTable({ base }) {
  const { Button, Banner, Dialog } = window.PortalAdminDesignSystem_d1545d;
  const [formats, setFormats] = React.useState(certFormatsCache);
  const [shown, setShown] = React.useState(null); // {f, text, binary}
  const [ask, setAsk] = React.useState(null); // {f, action} : format protégé en attente du mot de passe
  const [pw, setPw] = React.useState('');
  const [pw2, setPw2] = React.useState('');
  const [err, setErr] = React.useState(null);
  const [busy, setBusy] = React.useState(null);
  React.useEffect(() => {
    if (certFormatsCache) return;
    window.PortalAPI.apiJson('/api/certs/formats')
      .then(d => { certFormatsCache = d.formats || []; setFormats(certFormatsCache); })
      .catch(e => setErr('Formats indisponibles : ' + errorText(e)));
  }, []);
  const fetchFile = (f, then, password) => {
    setErr(null); setBusy(f.id);
    const headers = password ? { 'X-Export-Password': password } : {};
    window.PortalAPI.api(base + '/export/' + f.id, { headers })
      .then(r => r.ok ? r.blob().then(blob => then(blob, r))
        : r.json().then(d => setErr(d.error || 'Opération impossible')).catch(() => setErr('Opération impossible')))
      .catch(e => setErr('Opération impossible : ' + errorText(e)))
      .finally(() => setBusy(null));
  };
  const get = (f, password) => fetchFile(f, (blob, r) => {
    const a = document.createElement('a');
    const name = (r.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/);
    a.href = URL.createObjectURL(blob); a.download = name ? name[1] : 'certificate.' + f.ext; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }, password);
  // Formats texte (PEM) : contenu tel quel. Formats binaires : base64, seule
  // représentation affichable (le fichier à utiliser reste le téléchargement).
  const show = (f, password) => fetchFile(f, (blob) => {
    if (blob.type === 'application/x-pem-file') { blob.text().then(text => setShown({ f, text, binary: false })); return; }
    blob.arrayBuffer().then(buf => {
      let bin = ''; new Uint8Array(buf).forEach(c => { bin += String.fromCharCode(c); });
      setShown({ f, text: btoa(bin).replace(/(.{64})/g, '$1\n'), binary: true });
    });
  }, password);
  // Format protégé : jamais sans mot de passe. 6 caractères au moins (exigence du format JKS).
  const run = (f, action) => {
    if (!f.password) { action(f); return; }
    setPw(''); setPw2(''); setAsk({ f, action });
  };
  const pwProblem = pw.length < 6 ? 'Au moins 6 caractères (exigence du format JKS).'
    : pw !== pw2 ? 'Les deux saisies diffèrent.' : null;
  const confirmPw = () => {
    if (pwProblem) return;
    const { f, action } = ask; setAsk(null); action(f, pw);
  };
  if (!formats) return err ? <Banner tone="error" title="Chargement impossible">{err}</Banner> : <p style={cs.muted}>Chargement…</p>;
  return (
    <div>
      {err && <div style={{ marginBottom: 8 }}><Banner tone="error" title="Téléchargement refusé">{err}</Banner></div>}
      <table style={cs.table}>
        <thead><tr><th style={cs.th}>Format</th><th style={cs.th}>Usage</th><th style={cs.th}></th></tr></thead>
        <tbody>{formats.map(f => (
          <tr key={f.id}>
            <td style={cs.td}>{f.label}{f.has_key ? <span style={cs.keyBadge}>clé privée{f.password ? ' + mot de passe' : ''}</span> : null}</td>
            <td style={{ ...cs.td, color: 'var(--text-muted)' }}>{f.usage}</td>
            <td style={{ ...cs.td, whiteSpace: 'nowrap' }}>
              <Button variant="ghost" size="sm" icon={cIcon({ n: 'eye' })} onClick={() => run(f, show)} disabled={busy === f.id}>Afficher</Button>{' '}
              <Button variant="secondary" size="sm" icon={cIcon({ n: 'download' })} onClick={() => run(f, get)} disabled={busy === f.id}>{busy === f.id ? '…' : 'Télécharger'}</Button>
            </td>
          </tr>
        ))}</tbody>
      </table>
      {ask && <Dialog title={'Mot de passe — ' + ask.f.label} width={520} onClose={() => setAsk(null)}>
        <form style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 12 }}
          onSubmit={e => { e.preventDefault(); confirmPw(); }}>
          <p style={cs.muted}>Ce fichier contient la clé privée : il est protégé par le mot de passe saisi ici.
            Le mot de passe n'est pas conservé ; un nouveau téléchargement peut en prendre un autre.</p>
          <input type="password" placeholder="Mot de passe" value={pw} onChange={e => setPw(e.target.value)}
            style={cs.pwInput} autoComplete="new-password" autoFocus />
          <input type="password" placeholder="Confirmer le mot de passe" value={pw2} onChange={e => setPw2(e.target.value)}
            style={cs.pwInput} autoComplete="new-password" />
          {pw && pwProblem && <div style={{ fontSize: 12, color: 'var(--color-warning, #b45)' }}>{pwProblem}</div>}
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <Button variant="secondary" size="sm" onClick={() => setAsk(null)}>Annuler</Button>
            <Button variant="primary" size="sm" type="submit" disabled={!!pwProblem}
              onClick={e => { e.preventDefault(); confirmPw(); }}>Continuer</Button>
          </div>
        </form>
      </Dialog>}
      {shown && <Dialog title={shown.f.label} width={640} onClose={() => setShown(null)}>
        <div style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 12 }}>
          {shown.binary && <Banner tone="info" title="Format binaire">
            Contenu affiché en base64 : il ne peut pas être copié dans un fichier
            tel quel. Utiliser « Télécharger » pour obtenir le fichier.
          </Banner>}
          <textarea readOnly rows={14} style={cs.textarea} value={shown.text} />
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <Button variant="secondary" size="sm" icon={cIcon({ n: 'copy' })}
              onClick={() => { try { navigator.clipboard && navigator.clipboard.writeText(shown.text); } catch (e) {} }}>Copier</Button>
            <Button variant="primary" size="sm" onClick={() => setShown(null)}>Fermer</Button>
          </div>
        </div>
      </Dialog>}
    </div>
  );
}

function PemInput({ label, value, onChange }) {
  const pick = (e) => {
    const files = Array.from(e.target.files || []);
    Promise.all(files.map(f => f.text())).then(texts => onChange((value ? value.replace(/\s*$/, '\n') : '') + texts.join('\n')));
    e.target.value = '';
  };
  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
        <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-strong)' }}>{label}</span>
        <input type="file" multiple accept=".pem,.crt,.cer,.key,.txt" onChange={pick} style={{ fontSize: 12 }} />
      </div>
      <textarea rows={4} style={cs.textarea} value={value} onChange={e => onChange(e.target.value)}
        placeholder="-----BEGIN ... -----" spellCheck={false} />
    </div>
  );
}

function PemBlock({ label, value, onCopy, onDownload, filename, warn }) {
  const { Button } = window.PortalAdminDesignSystem_d1545d;
  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
        <span style={{ fontSize: 13, fontWeight: 600, color: warn ? 'var(--color-warning, #b45)' : 'var(--text-strong)' }}>{label}</span>
        <div style={{ display: 'flex', gap: 6 }}>
          <Button variant="secondary" size="sm" icon={cIcon({ n: 'copy' })} onClick={() => onCopy(value)}>Copier</Button>
          <Button variant="secondary" size="sm" icon={cIcon({ n: 'download' })} onClick={() => onDownload(filename, value)}>Télécharger</Button>
        </div>
      </div>
      <textarea readOnly rows={6} style={cs.textarea} value={value || ''} />
    </div>
  );
}

const cs = {
  h2: { margin: '0 0 8px', fontSize: 16, fontWeight: 600, color: 'var(--text-strong)' },
  intro: { margin: '0 0 16px', fontSize: 13, color: 'var(--text-muted)', maxWidth: 640 },
  form: { display: 'flex', gap: 8, alignItems: 'center', marginBottom: 16, flexWrap: 'wrap' },
  input: { flex: '1 1 240px', padding: '8px 10px', fontSize: 13, border: '1px solid var(--border-subtle)', borderRadius: 6, background: 'var(--surface-card)', color: 'var(--text-strong)' },
  muted: { fontSize: 13, color: 'var(--text-faint)' },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: 13 },
  th: { textAlign: 'left', padding: '8px 10px', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-muted)', fontWeight: 500 },
  td: { padding: '8px 10px', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-strong)' },
  statusCard: { display: 'flex', gap: 24, flexWrap: 'wrap', padding: '10px 14px', marginBottom: 12, background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 8, fontSize: 13, color: 'var(--text-muted)' },
  textarea: { width: '100%', fontFamily: 'monospace', fontSize: 11, boxSizing: 'border-box' },
  keyBadge: { marginLeft: 8, padding: '1px 6px', fontSize: 11, borderRadius: 4, background: 'var(--surface-sunken)', color: 'var(--color-warning, #b45)' },
  // Champ isolé (fenêtre en colonne) : largeur fixe, sans la base flex de `input`.
  pwInput: { width: 280, maxWidth: '100%', padding: '8px 10px', fontSize: 13, border: '1px solid var(--border-subtle)', borderRadius: 6, background: 'var(--surface-card)', color: 'var(--text-strong)', boxSizing: 'border-box' },
  pfxInput: { flex: '0 1 200px', fontSize: 12, padding: '6px 8px', border: '1px solid var(--border-subtle)', borderRadius: 6, background: 'var(--surface-card)', color: 'var(--text-strong)' },
};

window.Certificats = Certificats;
