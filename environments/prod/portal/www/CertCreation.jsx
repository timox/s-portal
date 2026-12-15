/* Création de certificats — admin uniquement.
   - Let's Encrypt par sous-domaine : publier le nom dans la zone publique
     (POST /api/dns/records, facultatif) puis émettre (POST /api/certs/letsencrypt,
     DNS-01 : le certificat ne dépend pas de l'enregistrement A).
   - PKI interne : POST /api/certs/pki (noms alternatifs, IP, rôle internal | infra),
     à l'unité ou en lot (une requête par ligne). Certificat seul : le DNS interne se gère à part.
   Le DNS est en split-brain : le DNS public (zone du fournisseur) et le DNS interne
   sont deux choses distinctes. Contrat : credentials-api/openapi.yaml. */

const certCopy = (text) => { try { navigator.clipboard && navigator.clipboard.writeText(text || ''); } catch (e) {} };
const certDownload = (name, text) => {
  const blob = new Blob([text || ''], { type: 'application/x-pem-file' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};

const apiError = (r, fallback) => r.json().then(d => d.error || fallback).catch(() => fallback);

function IssuedDialog({ title, items, exportBase, onClose }) {
  const { Button, Dialog } = window.PortalAdminDesignSystem_d1545d;
  return (
    <Dialog title={title} width={640} onClose={onClose}>
      <div style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
        {items.filter(i => i.value).map(i => (
          <PemBlock key={i.filename} label={i.label} value={i.value} onCopy={certCopy} onDownload={certDownload} filename={i.filename} warn={i.warn} />
        ))}
        <ExportTable base={exportBase} />
        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <Button variant="primary" size="sm" onClick={onClose}>Fermer</Button>
        </div>
      </div>
    </Dialog>
  );
}

function CertCreateLe() {
  const { Button, Banner } = window.PortalAdminDesignSystem_d1545d;
  const [fqdn, setFqdn] = React.useState('');
  const [busy, setBusy] = React.useState(null); // 'dns' | 'cert'
  const [dnsMsg, setDnsMsg] = React.useState(null); // {tone, text}
  const [err, setErr] = React.useState(null);
  const [issued, setIssued] = React.useState(null); // {fqdn, cert, key}
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });
  const name = fqdn.trim().toLowerCase();

  const publish = () => {
    setErr(null); setDnsMsg(null);
    if (!name) { setErr('Sous-domaine requis (ex : monapp.example.com).'); return; }
    if (!confirm('Publier ' + name + ' dans la zone publique ? Le nom devient résolu sur Internet vers la VIP publique. Kemp doit aussi le déclarer pour qu\'il soit routé.')) return;
    setBusy('dns');
    window.PortalAPI.api('/api/dns/records', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ fqdn: name }),
    }).then(r => r.ok
      ? r.json().then(d => setDnsMsg({ tone: 'success', text: 'Publié : ' + d.name + ' → ' + d.content + ' (TTL ' + d.ttl + ' s). La propagation chez les résolveurs publics peut prendre jusqu\'au TTL ; contrôle dans l\'onglet DNS.' }))
      : apiError(r, 'Publication refusée').then(m => r.status === 409
        ? setDnsMsg({ tone: 'info', text: m + '. Rien n\'est modifié ; l\'émission du certificat reste possible.' })
        : setErr(m)))
      .catch(e => setErr('Publication impossible : ' + errorText(e)))
      .finally(() => setBusy(null));
  };

  const issue = () => {
    setErr(null);
    if (!name) { setErr('Sous-domaine requis (ex : monapp.example.com).'); return; }
    setBusy('cert');
    window.PortalAPI.api('/api/certs/letsencrypt', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ fqdn: name }),
    }).then(r => r.ok
      ? window.PortalAPI.apiJson('/api/certs/letsencrypt/' + encodeURIComponent(name) + '/material')
        .then(m => setIssued({ ...m, fqdn: name }))
      : apiError(r, 'Émission refusée').then(setErr))
      .catch(e => setErr('Émission impossible : ' + errorText(e)))
      .finally(() => setBusy(null));
  };

  return (
    <section>
      <h2 style={cs.h2}>Nouveau certificat Let's Encrypt</h2>
      <p style={cs.intro}>
        Certificat pour un sous-domaine, validé par DNS-01 : le TXT de validation est
        écrit puis retiré automatiquement, sans port entrant. Publier le nom dans la
        zone publique est une étape distincte et facultative, le certificat n'en dépend pas.
        Le DNS interne se gère à part.
      </p>
      {err && <div style={{ marginBottom: 16 }}><Banner tone="error" title="Opération refusée">{err}</Banner></div>}
      <div style={cs.form}>
        <input type="text" placeholder="monapp.example.com" value={fqdn}
          onChange={e => setFqdn(e.target.value)} style={cs.input} />
      </div>

      <h3 style={{ ...cs.h2, fontSize: 14 }}>1. Publier le nom (facultatif)</h3>
      <div style={cs.form}>
        <Button variant="secondary" size="sm" icon={cIcon({ n: 'globe' })} onClick={publish} disabled={busy !== null}>
          {busy === 'dns' ? 'Publication…' : 'Publier dans la zone publique'}
        </Button>
      </div>
      {dnsMsg && <div style={{ marginBottom: 16 }}><Banner tone={dnsMsg.tone} title="DNS public">{dnsMsg.text}</Banner></div>}

      <h3 style={{ ...cs.h2, fontSize: 14, marginTop: 8 }}>2. Émettre le certificat</h3>
      <div style={cs.form}>
        <Button variant="primary" size="sm" icon={cIcon({ n: 'shield-plus' })} onClick={issue} disabled={busy !== null}>
          {busy === 'cert' ? 'Émission en cours (jusqu\'à 3 min)…' : 'Émettre le certificat'}
        </Button>
      </div>

      {issued && <IssuedDialog title={'Certificat Let\'s Encrypt — ' + issued.fqdn} onClose={() => setIssued(null)}
        exportBase={'/api/certs/letsencrypt/' + encodeURIComponent(issued.fqdn)}
        items={[{ label: 'Certificat (public)', value: issued.cert, filename: issued.fqdn + '.crt' },
                { label: 'Clé privée', value: issued.key, filename: issued.fqdn + '.key', warn: true }]} />}
    </section>
  );
}

const PKI_ROLES = [
  { id: 'internal', label: 'Interne — 90 jours (example.com, example.lan)' },
  { id: 'infra', label: 'Infrastructure — 2 ans (example.lan : hyperviseurs, iDRAC, baies)' },
];

/* Une valeur est une adresse IP (SAN IP) si elle a la forme IPv4 ou contient « : »
   (IPv6) ; sinon c'est un nom DNS (SAN DNS). L'API valide chaque valeur. */
const isIp = (v) => /^\d{1,3}(\.\d{1,3}){3}$/.test(v) || v.includes(':');
const splitNames = (text) => text.split(/[\s,;]+/).map(v => v.trim()).filter(Boolean);

/* Import en lot. Une ligne = un certificat : « <CN> [SAN DNS ...] [SAN IP ...] ».
   Une ligne commençant par # est un commentaire ; le dernier commentaire lu
   devient l'usage des lignes qui le suivent. */
const parsePkiList = (text) => {
  const rows = [];
  let usage = '';
  text.split(/\r?\n/).forEach(raw => {
    const line = raw.trim();
    if (!line) return;
    if (line.startsWith('#')) { usage = line.replace(/^#+\s*/, ''); return; }
    const [cn, ...rest] = splitNames(line);
    rows.push({
      common_name: cn.toLowerCase(),
      alt_names: rest.filter(v => !isIp(v)).map(v => v.toLowerCase()),
      ip_sans: rest.filter(isIp),
      usage,
    });
  });
  return rows;
};

const issuePki = (body) => window.PortalAPI.api('/api/certs/pki', {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
}).then(r => r.ok ? r.json() : apiError(r, 'Émission refusée').then(m => { throw new Error(m); }));

function PkiRoleSelect({ value, onChange }) {
  return (
    <select value={value} onChange={e => onChange(e.target.value)} style={cs.input}>
      {PKI_ROLES.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}
    </select>
  );
}

function CertCreatePki() {
  const { Button, Banner } = window.PortalAdminDesignSystem_d1545d;
  const [role, setRole] = React.useState('internal');
  const [cn, setCn] = React.useState('');
  const [sans, setSans] = React.useState('');
  const [usage, setUsage] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  const [err, setErr] = React.useState(null);
  const [issued, setIssued] = React.useState(null);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const issue = () => {
    const name = cn.trim().toLowerCase();
    const extra = splitNames(sans);
    setErr(null);
    if (!name) { setErr('Common name requis (ex : monapp.example.lan).'); return; }
    setBusy(true);
    issuePki({ common_name: name, alt_names: extra.filter(v => !isIp(v)).map(v => v.toLowerCase()),
               ip_sans: extra.filter(isIp), role, usage })
      .then(d => { setIssued({ ...d, common_name: name }); setCn(''); setSans(''); setUsage(''); })
      .catch(e => setErr(errorText(e)))
      .finally(() => setBusy(false));
  };

  return (
    <section>
      <h2 style={cs.h2}>Nouveau certificat de la PKI interne</h2>
      <p style={cs.intro}>
        Certificat pour un nom interne, émis par la PKI d'OpenBao. Certificat seul : l'enregistrement
        du nom dans le DNS interne se gère à part. Ce certificat n'a aucune confiance publique :
        il ne doit jamais être présenté à un navigateur externe.
      </p>
      <p style={cs.muted}>
        Le client TLS compare le nom saisi dans l'URL aux noms alternatifs du certificat ; il ne suit
        pas un CNAME. Chaque alias (CNAME) et chaque adresse IP utilisés pour joindre l'équipement
        doivent donc figurer dans les noms alternatifs. Un alias ajouté plus tard impose de réémettre.
      </p>
      <p style={cs.muted}>
        Rôle « Interne » : 90 jours, renouvellement en redemandant le certificat (ACME non activé,
        cf. « 2.1 Renouvellement automatique par ACME » de GESTION-CERTIFICATS.md). Rôle
        « Infrastructure » : 2 ans, pour les équipements renouvelés à la main.
      </p>
      {err && <div style={{ marginBottom: 16 }}><Banner tone="error" title="Émission refusée">{err}</Banner></div>}
      <div style={cs.form}>
        <PkiRoleSelect value={role} onChange={setRole} />
      </div>
      <div style={cs.form}>
        <input type="text" placeholder="Common name : monapp.example.lan" value={cn}
          onChange={e => setCn(e.target.value)} style={cs.input} />
        <input type="text" placeholder="Noms alternatifs et IP, séparés par des espaces (facultatif)" value={sans}
          onChange={e => setSans(e.target.value)} style={cs.input} />
        <input type="text" placeholder="Usage (facultatif)" value={usage}
          onChange={e => setUsage(e.target.value)} style={cs.input} />
      </div>
      <div style={cs.form}>
        <Button variant="primary" size="sm" icon={cIcon({ n: 'shield-plus' })} onClick={issue} disabled={busy}>
          {busy ? 'Émission…' : 'Émettre le certificat'}
        </Button>
      </div>

      {issued && <IssuedDialog title={'Certificat — ' + issued.common_name} onClose={() => setIssued(null)}
        exportBase={'/api/certs/pki/' + encodeURIComponent(issued.serial_number)}
        items={[{ label: 'Certificat (public)', value: issued.certificate, filename: (issued.serial_number || 'cert') + '.crt' },
                { label: 'Clé privée', value: issued.private_key, filename: (issued.serial_number || 'cert') + '.key', warn: true },
                { label: 'Chaîne CA', value: issued.ca_chain, filename: 'ca-chain.crt' }]} />}

      <CertImportPki />
    </section>
  );
}

function CertImportPki() {
  const { Button, Banner } = window.PortalAdminDesignSystem_d1545d;
  const [role, setRole] = React.useState('infra');
  const [text, setText] = React.useState('');
  const [results, setResults] = React.useState({}); // index -> {serial} | {error}
  const [busy, setBusy] = React.useState(false);
  const rows = React.useMemo(() => parsePkiList(text), [text]);

  const run = () => {
    if (!rows.length) return;
    if (!confirm('Émettre ' + rows.length + ' certificat(s) avec le rôle « ' + role + ' » ?')) return;
    setBusy(true); setResults({});
    // Une émission après l'autre : un refus n'arrête pas les suivantes.
    rows.reduce((p, row, i) => p.then(() => issuePki({ ...row, role })
      .then(d => setResults(r => ({ ...r, [i]: { serial: d.serial_number, expires: d.expires_at } })))
      .catch(e => setResults(r => ({ ...r, [i]: { error: errorText(e) } })))), Promise.resolve())
      .finally(() => setBusy(false));
  };
  const done = Object.values(results);
  const failed = done.filter(r => r.error).length;

  return (
    <div style={{ marginTop: 32 }}>
      <h3 style={{ ...cs.h2, fontSize: 14 }}>Import d'une liste</h3>
      <p style={cs.muted}>
        Une ligne par certificat : <code>&lt;common name&gt; [noms alternatifs ...] [adresses IP ...]</code>.
        Les lignes commençant par <code>#</code> sont des commentaires ; le dernier commentaire lu devient
        l'usage des certificats qui le suivent. Les certificats émis apparaissent dans l'onglet
        « PKI interne », d'où se téléchargent certificat, clé et formats.
      </p>
      <div style={cs.form}><PkiRoleSelect value={role} onChange={setRole} /></div>
      <textarea rows={10} style={cs.textarea} value={text} onChange={e => { setText(e.target.value); setResults({}); }}
        placeholder={'# Hyperviseurs\nhv1-mgmt.example.lan  hv1.example.lan  10.0.0.1'} />
      {rows.length > 0 && (
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13, margin: '12px 0' }}>
          <thead><tr>{['Common name', 'Noms alternatifs', 'IP', 'Usage', 'Résultat'].map(h =>
            <th key={h} style={{ ...cs.td, textAlign: 'left' }}>{h}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => {
            const res = results[i];
            return (
              <tr key={i}>
                <td style={cs.td}>{r.common_name}</td>
                <td style={cs.td}>{r.alt_names.join(', ') || '—'}</td>
                <td style={cs.td}>{r.ip_sans.join(', ') || '—'}</td>
                <td style={cs.td}>{r.usage || '—'}</td>
                <td style={cs.td}>{!res ? (busy ? 'En attente…' : '—')
                  : res.error ? <StatusBadge label={res.error} tone="danger" />
                  : <span title={'Série ' + res.serial}><StatusBadge label={'Émis, expire le ' + (res.expires || '?').slice(0, 10)} tone="success" /></span>}</td>
              </tr>
            );
          })}</tbody>
        </table>
      )}
      {done.length === rows.length && rows.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <Banner tone={failed ? 'error' : 'success'} title="Import terminé">
            {(rows.length - failed) + ' émis, ' + failed + ' refusé(s).'}
          </Banner>
        </div>
      )}
      <div style={cs.form}>
        <Button variant="primary" size="sm" icon={cIcon({ n: 'list-plus' })} onClick={run} disabled={busy || !rows.length}>
          {busy ? 'Émission en cours…' : 'Émettre ' + rows.length + ' certificat(s)'}
        </Button>
      </div>
    </div>
  );
}

window.CertCreateLe = CertCreateLe;
window.CertCreatePki = CertCreatePki;
