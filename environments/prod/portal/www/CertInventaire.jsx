/* Inventaire des certificats et contrôle DNS — admin uniquement, lecture seule.
   - Inventaire : /api/certs/inventory (certificats toutes filières, échéance)
   - DNS : /api/dns/check (noms exposés en externe, DNS public et interne)
   Le DNS est en split-brain : la colonne « DNS public » vient d'un résolveur
   public (DNS sur HTTPS), « DNS interne » du résolveur interne. Ne jamais les
   confondre. Contrat : credentials-api/openapi.yaml. Rien n'est stocké. */

const CERT_STATUS = {
  ok: { label: 'Valide', tone: 'success' },
  info: { label: 'À surveiller', tone: 'muted' },
  plan: { label: 'À planifier', tone: 'warning' },
  critical: { label: 'Critique', tone: 'danger' },
  expired: { label: 'Expiré', tone: 'danger' },
  revoked: { label: 'Révoqué', tone: 'danger' },
};
const CERT_SOURCE = { sectigo: 'Sectigo', letsencrypt: "Let's Encrypt", 'openbao-pki': 'PKI interne', ca: 'Autorité' };
const CERT_RENEWAL = { manual: 'Manuel', ansible: 'Ansible', acme: 'ACME', 'on-demand': 'À la demande' };

const DNS_STATUS = {
  ok: { label: 'Conforme', tone: 'success' },
  diverge: { label: 'Divergent', tone: 'warning' },
  missing: { label: 'Non publié', tone: 'danger' },
  unreachable: { label: 'Injoignable', tone: 'danger' },
};
const DNS_FINDING = {
  undeclared_exposure: 'Exposé mais non déclaré dans le portail',
  declared_not_exposed: 'Déclaré mais absent du DNS public',
  wrong_target: 'DNS public : mauvaise cible',
  not_published: 'Non publié par le DNS public',
  internal_wrong_target: 'DNS interne : mauvaise cible',
  kemp_no_route: 'Kemp ne route pas ce nom',
};

const tones = {
  success: { background: 'var(--success-wash)', color: 'var(--success-text)' },
  warning: { background: 'var(--warning-wash)', color: 'var(--warning-text)' },
  danger: { background: 'var(--danger-wash)', color: 'var(--danger-text)' },
  muted: { background: 'var(--surface-sunken)', color: 'var(--text-muted)' },
};

// Le texte porte le sens : la couleur seule ne suffit pas (accessibilité).
const StatusBadge = ({ label, tone }) => (
  <span style={{ ...tones[tone], padding: '2px 8px', borderRadius: 4, fontSize: 12, fontWeight: 500, whiteSpace: 'nowrap' }}>{label}</span>
);

const dateFr = (iso) => new Date(iso).toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric' });

const SourcesBanner = ({ sources }) => {
  const { Banner } = window.PortalAdminDesignSystem_d1545d;
  const down = (sources || []).filter(s => !s.ok);
  if (down.length === 0) return null;
  return (
    <div style={{ marginBottom: 12 }}>
      <Banner tone="warning" title="Source muette : ses résultats sont absents">
        {down.map(s => s.name + (s.error ? ' (' + s.error + ')' : '')).join(' ; ')}
      </Banner>
    </div>
  );
};

function useRead(path) {
  const [state, setState] = React.useState({ loading: true, data: null, err: null });
  const load = React.useCallback(() => {
    setState(s => ({ ...s, loading: true, err: null }));
    window.PortalAPI.apiJson(path)
      .then(data => setState({ loading: false, data, err: null }))
      .catch(err => setState({ loading: false, data: null, err }));
  }, [path]);
  React.useEffect(load, [load]);
  return [state, load];
}

function CertInventory() {
  const { Button, Banner } = window.PortalAdminDesignSystem_d1545d;
  const [{ loading, data, err }, load] = useRead('/api/certs/inventory');
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });
  const items = (data && data.items) || [];
  const counts = items.reduce((a, i) => ({ ...a, [i.status]: (a[i.status] || 0) + 1 }), {});
  return (
    <section>
      <h2 style={cs.h2}>Inventaire</h2>
      <p style={cs.intro}>
        Tous les certificats connus, triés par échéance. Les jours restants sont
        calculés à la lecture, d'après la date inscrite dans le certificat.
      </p>
      {err && <div style={{ marginBottom: 12 }}><Banner tone="error" title="Inventaire indisponible">{errorText(err)}</Banner></div>}
      {data && <SourcesBanner sources={data.sources} />}
      {data && (
        <div style={cs.statusCard}>
          {Object.keys(CERT_STATUS).map(k => (
            <span key={k}>{CERT_STATUS[k].label} : <strong>{counts[k] || 0}</strong></span>
          ))}
          <span>Seuils (jours) : info {data.thresholds.info_days}, planification {data.thresholds.plan_days}, critique {data.thresholds.critical_days}</span>
        </div>
      )}
      {data && items.length === 0 && <p style={cs.muted}>Aucun certificat.</p>}
      {items.length > 0 && (
        <table style={cs.table}>
          <thead><tr>{['État', 'Nom', 'Filière', 'Émetteur', 'Échéance', 'Renouvellement', 'Cohérence'].map(h => <th key={h} style={cs.th}>{h}</th>)}</tr></thead>
          <tbody>{items.map(i => (
            <tr key={i.id}>
              <td style={cs.td}><StatusBadge {...CERT_STATUS[i.status]} /></td>
              <td style={cs.td}>{i.subject}{i.sans && i.sans.length > 1 && <span style={cs.muted}> (+{i.sans.length - 1} SAN)</span>}</td>
              <td style={cs.td}>{CERT_SOURCE[i.source] || i.source}</td>
              <td style={cs.td}>{i.issuer}</td>
              <td style={cs.td}>{dateFr(i.not_after)} <span style={cs.muted}>({i.days_left} j)</span></td>
              <td style={cs.td}>{CERT_RENEWAL[i.renewal] || i.renewal}</td>
              <td style={cs.td}>{i.consistent ? 'Concordante' : <StatusBadge label="Série différente" tone="warning" />}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
      <div style={{ marginTop: 8 }}>
        <Button variant="ghost" size="sm" icon={cIcon({ n: 'refresh-cw' })} onClick={load} disabled={loading}>Actualiser</Button>
      </div>
    </section>
  );
}

const joinOrDash = (v) => (v && v.length ? v.join(', ') : '—');

function DnsCheck() {
  const { Button, Banner } = window.PortalAdminDesignSystem_d1545d;
  const [{ loading, data, err }, load] = useRead('/api/dns/check');
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });
  const items = (data && data.items) || [];
  return (
    <section>
      <h2 style={cs.h2}>DNS des noms exposés</h2>
      <p style={cs.intro}>
        Le DNS est en split-brain : le DNS public (zone du fournisseur, vu par
        un résolveur public) diffère volontairement du DNS interne. Un nom est
        exposé s'il figure dans la zone du fournisseur et résout vers la cible
        publique. Après une modification chez le fournisseur, le DNS public peut
        rester en retard jusqu'à l'expiration du TTL.
      </p>
      {err && <div style={{ marginBottom: 12 }}><Banner tone="error" title="Contrôle DNS indisponible">{errorText(err)}</Banner></div>}
      {data && <SourcesBanner sources={data.sources} />}
      {data && items.length === 0 && <p style={cs.muted}>Aucun nom exposé relevé.</p>}
      {items.length > 0 && (
        <table style={cs.table}>
          <thead><tr>{['État', 'Nom', 'DNS public', 'DNS interne', 'Constats'].map(h => <th key={h} style={cs.th}>{h}</th>)}</tr></thead>
          <tbody>{items.map(i => (
            <tr key={i.name}>
              <td style={cs.td}><StatusBadge {...DNS_STATUS[i.status]} /></td>
              <td style={cs.td}>{i.name}</td>
              <td style={cs.td}>{i.public ? joinOrDash(i.public.values) : '—'}</td>
              <td style={cs.td}>{joinOrDash(i.internal)}</td>
              <td style={cs.td}>{i.findings.length ? i.findings.map(f => DNS_FINDING[f] || f).join(' ; ') : '—'}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
      <div style={{ marginTop: 8 }}>
        <Button variant="ghost" size="sm" icon={cIcon({ n: 'refresh-cw' })} onClick={load} disabled={loading}>Actualiser</Button>
      </div>
    </section>
  );
}

window.CertInventory = CertInventory;
window.DnsCheck = DnsCheck;
