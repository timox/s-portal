/* Vision réelle : pour une population (un ou plusieurs groupes, comme un compte
   réel), ce que chaque tuile donne VRAIMENT — accès (évalué contre le haproxy.cfg
   rendu, puis Guacamole pour une publication) et affichage (catalogue moins le
   masquage de la vue reçue) — et ce que chaque DROIT ouvre, avec ce qui s'en sert
   (tuile, publication, route d'API). Lecture seule : GET /api/policy/effective.

   Deux écrans :
   - VisionReelle : une population choisie par ses groupes, bilan par groupe ;
   - VisionUtilisateur : un compte Keycloak, ses groupes réels, et les mêmes
     groupes modifiés à la main pour voir l'effet AVANT de changer l'annuaire. */

// Verdicts d'une tuile : ce que la population voit, et si le clic aboutit.
const VR_VERDICTS = {
  ok: { label: 'Cohérent', tone: 'success' },
  not_displayed: { label: 'Non affichée', tone: 'neutral' },
  tile_without_access: { label: 'Tuile sans droit', tone: 'danger' },
  app_decides: { label: "L'application décide", tone: 'neutral' },
  entry_refused: { label: 'Entrée refusée', tone: 'danger' },
  unknown: { label: 'Non évaluable', tone: 'warning' },
};
// Verdicts d'un droit : un droit n'exige pas de tuile, il exige un consommateur.
const VR_RIGHT_VERDICTS = {
  ok: { label: 'Cohérent', tone: 'success' },
  right_without_consumer: { label: 'Droit sans usage', tone: 'warning' },
  granted_unused: { label: 'Ouvert, rien d\'accessible', tone: 'warning' },
  consumer_without_access: { label: 'Usage sans droit', tone: 'danger' },
  app_decides: { label: "L'application décide", tone: 'neutral' },
  entry_refused: { label: 'Entrée refusée', tone: 'danger' },
  unknown: { label: 'Non évaluable', tone: 'warning' },
};
const VR_CONSUMERS = { tile: 'Tuile', publication: 'Publication', api: "Route d'API" };
const VR_DECISIONS = {
  granted: 'Ouvert', denied: 'Refusé', app_decides: "Délégué à l'application",
  external: 'Hors portail', not_deployed: 'Non déployé', unknown: 'Non évaluable',
};
const VR_SOURCES = { haproxy: 'HAProxy', guacamole: 'Guacamole', 'navigateur-confine': 'Navigateur confiné', 'api-v2': 'api-v2', inventaire: 'Inventaire' };
const VR_KINDS = { application: 'Application', link: 'Lien libre', publication: 'Publication' };
// Verdicts qui signalent une contradiction.
const VR_CONTRADICTIONS = ['tile_without_access', 'unknown'];
const VR_RIGHT_CONTRADICTIONS = ['right_without_consumer', 'granted_unused', 'consumer_without_access', 'unknown'];
const vrIssues = (d) => ({
  items: d.items.filter(i => VR_CONTRADICTIONS.indexOf(i.verdict) !== -1),
  rights: d.rights.filter(r => VR_RIGHT_CONTRADICTIONS.indexOf(r.verdict) !== -1),
});
// Décisions où un clic sur la tuile n'aboutit pas.
const VR_BLOQUE = ['denied', 'not_deployed'];

function vrFetch(groups) {
  return window.PortalAPI.apiJson('/api/policy/effective?groups=' + encodeURIComponent(groups.join(',')));
}

const vrStyles = {
  chip: (on) => ({ padding: '5px 11px', borderRadius: 999, border: '1px solid ' + (on ? 'var(--accent)' : 'var(--border-default)'), background: on ? 'var(--accent)' : 'var(--surface-card)', color: on ? '#fff' : 'var(--text-body)', fontSize: 12.5, cursor: 'pointer', fontFamily: 'var(--font-sans)' }),
  th: { padding: '9px 12px', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)', textAlign: 'left' },
  td: { padding: '9px 12px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, verticalAlign: 'top' },
  small: { fontSize: 11.5, color: 'var(--text-muted)', marginTop: 3 },
  card: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: 16, boxShadow: 'var(--shadow-sm)', marginBottom: 18 },
  titre: { fontWeight: 600, color: 'var(--text-strong)', marginBottom: 6 },
  aide: { fontSize: 12.5, color: 'var(--text-muted)', marginBottom: 10 },
  inp: { width: '100%', boxSizing: 'border-box', padding: '9px 11px', borderRadius: 8, border: '1px solid var(--border-default)', background: 'var(--surface-card)', color: 'var(--text-strong)', fontFamily: 'inherit', fontSize: 14 },
};

function VrIcon({ n, style }) {
  return <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
}

/* Entrée du portail, vue reçue, compteurs de verdicts et filtre. */
function VrEntete({ data, onlyIssues, setOnlyIssues }) {
  const { Badge, Banner } = window.PortalAdminDesignSystem_d1545d;
  const counts = {}, rcounts = {};
  data.items.forEach(i => { counts[i.verdict] = (counts[i.verdict] || 0) + 1; });
  data.rights.forEach(r => { rcounts[r.verdict] = (rcounts[r.verdict] || 0) + 1; });
  return (
    <React.Fragment>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center', marginBottom: 14 }}>
        <Badge tone={data.portalEntry.allowed ? 'success' : 'danger'}>{data.portalEntry.allowed ? 'Entrée du portail : admise' : 'Entrée du portail : refusée'}</Badge>
        <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>Vue reçue : <strong>{data.audience || 'aucune'}</strong></span>
        <span style={{ flex: 1 }} />
        <span style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>Tuiles</span>
        {Object.keys(VR_VERDICTS).filter(v => counts[v]).map(v => <Badge key={'t' + v} tone={VR_VERDICTS[v].tone}>{VR_VERDICTS[v].label} : {counts[v]}</Badge>)}
        <span style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>Droits</span>
        {Object.keys(VR_RIGHT_VERDICTS).filter(v => rcounts[v]).map(v => <Badge key={'r' + v} tone={VR_RIGHT_VERDICTS[v].tone}>{VR_RIGHT_VERDICTS[v].label} : {rcounts[v]}</Badge>)}
        <label style={{ fontSize: 13, display: 'inline-flex', gap: 6, alignItems: 'center', cursor: 'pointer' }}>
          <input type="checkbox" checked={onlyIssues} onChange={e => setOnlyIssues(e.target.checked)} /> Contradictions seules
        </label>
      </div>
      {!data.portalEntry.allowed && (
        <div style={{ marginBottom: 14 }}><Banner tone="warning" title="Population refusée à l'entrée">
          Aucun de ces groupes n'est admis par oauth2-proxy ({data.portalEntry.groups.join(', ')}) : aucune tuile n'est atteignable, quelles que soient les règles suivantes.
        </Banner></div>
      )}
    </React.Fragment>
  );
}

/* Accès tel que la barrière qui s'applique le décide (tuile ou droit). */
function VrAcces({ a }) {
  const { small } = vrStyles;
  return (
    <React.Fragment>
      <div>{VR_DECISIONS[a.decision] || a.decision} <span style={{ color: 'var(--text-faint)' }}>({VR_SOURCES[a.source] || a.source})</span></div>
      {a.grantedBy && a.grantedBy.length > 0 && <div style={small}>Ouvert par {a.grantedBy.join(', ')}</div>}
      {a.allowedGroups && a.allowedGroups.length > 0 && <div style={small}>Admis : {a.allowedGroups.join(', ')}</div>}
      {a.decision === 'granted' && a.source === 'haproxy' && !(a.allowedGroups || []).length && <div style={small}>Aucun groupe exigé : tout compte admis au portail</div>}
      {a.rule && <div style={{ ...small, fontFamily: 'var(--font-mono)', wordBreak: 'break-all' }}>{a.rule.length > 160 ? a.rule.slice(0, 160) + '…' : a.rule}</div>}
    </React.Fragment>
  );
}

/* Tableau tuile par tuile : accès, servie, masquée, verdict. */
function VrTable({ items }) {
  const { Badge } = window.PortalAdminDesignSystem_d1545d;
  const { th, td, small, card } = vrStyles;
  const oui = (b) => b ? 'Oui' : 'Non';
  return (
    <div style={{ ...card, padding: 0, overflow: 'hidden' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead><tr>
          <th style={th}>Tuile</th><th style={th}>Accès</th><th style={th}>Servie</th><th style={th}>Masquée</th><th style={th}>Verdict</th>
        </tr></thead>
        <tbody>
          {items.map(i => {
            const a = i.access || {};
            const v = VR_VERDICTS[i.verdict] || { label: i.verdict, tone: 'neutral' };
            return (
              <tr key={i.kind + ':' + i.id}>
                <td style={td}>
                  <div style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{i.displayLabel || i.label}</div>
                  <div style={small}>{VR_KINDS[i.kind] || i.kind} · <span style={{ fontFamily: 'var(--font-mono)' }}>{i.id}</span></div>
                </td>
                <td style={td}><VrAcces a={a} /></td>
                <td style={td}>
                  {oui(i.served)}
                  <div style={small}>{(i.displayGroups || []).length ? i.displayGroups.join(', ') : 'tous'}</div>
                </td>
                <td style={td}>{oui(i.masked)}</td>
                <td style={td}><Badge tone={v.tone}>{v.label}</Badge></td>
              </tr>
            );
          })}
          {!items.length && <tr><td style={{ ...td, color: 'var(--text-muted)' }} colSpan={5}>Aucune tuile à afficher.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

/* Tableau droit par droit : accès, consommateurs, lanceur, verdict. */
function VrDroits({ rights }) {
  const { Badge } = window.PortalAdminDesignSystem_d1545d;
  const { th, td, small, card } = vrStyles;
  return (
    <div style={{ ...card, padding: 0, overflow: 'hidden' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead><tr>
          <th style={th}>Droit</th><th style={th}>Accès</th><th style={th}>Consommateurs</th><th style={th}>Verdict</th>
        </tr></thead>
        <tbody>
          {rights.map(r => {
            const v = VR_RIGHT_VERDICTS[r.verdict] || { label: r.verdict, tone: 'neutral' };
            return (
              <tr key={r.id}>
                <td style={td}>
                  <div style={{ fontWeight: 600, color: 'var(--text-strong)', fontFamily: 'var(--font-mono)' }}>{r.id}</div>
                  {r.url && <div style={{ ...small, wordBreak: 'break-all' }}>{r.url}</div>}
                  {r.launch && <div style={small}>Lanceur : <span style={{ fontFamily: 'var(--font-mono)' }}>{r.launch}</span></div>}
                </td>
                <td style={td}><VrAcces a={r.access || {}} /></td>
                <td style={td}>
                  {r.consumers.map(c => (
                    <div key={c.kind + ':' + c.ref} style={{ fontSize: 13, color: c.reachable ? 'var(--text-body)' : 'var(--text-faint)' }}>
                      {VR_CONSUMERS[c.kind] || c.kind} <span style={{ fontFamily: 'var(--font-mono)' }}>{c.ref}</span>{c.reachable ? '' : ' (non accessible)'}
                    </div>
                  ))}
                  {!r.consumers.length && <div style={small}>Aucun</div>}
                </td>
                <td style={td}><Badge tone={v.tone}>{v.label}</Badge></td>
              </tr>
            );
          })}
          {!rights.length && <tr><td style={{ ...td, color: 'var(--text-muted)' }} colSpan={4}>Aucun droit à afficher.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

function VisionReelle({ manifest }) {
  const { Badge, Button, Banner } = window.PortalAdminDesignSystem_d1545d;
  const { chip, card, titre, aide } = vrStyles;
  const portal = (manifest.accessMatrix || {}).portal || {};
  const audiences = (portal.admin_groups || []).concat(portal.user_groups || []);
  const [groups, setGroups] = React.useState(audiences.indexOf('example-user-portail') !== -1 ? ['example-user-portail'] : audiences.slice(0, 1));
  const [data, setData] = React.useState(null);
  const [err, setErr] = React.useState(null);
  const [onlyIssues, setOnlyIssues] = React.useState(false);
  const [bilan, setBilan] = React.useState(null);

  React.useEffect(() => {
    if (!groups.length) { setData(null); return; }
    let vivant = true;
    setErr(null);
    vrFetch(groups)
      .then(d => { if (vivant) setData(d); })
      .catch(e => { if (vivant) { setData(null); setErr((e && e.message) || 'indisponible'); } });
    return () => { vivant = false; };
  }, [groups.join(',')]);

  const chargerBilan = () => {
    setBilan('loading');
    Promise.all(audiences.map(a => vrFetch([a]).then(d => Object.assign({ group: a }, vrIssues(d)))))
      .then(setBilan)
      .catch(e => setBilan({ error: (e && e.message) || 'indisponible' }));
  };

  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const shown = data ? (onlyIssues ? vrIssues(data) : data) : null;
  const toggle = (g) => setGroups(groups.indexOf(g) === -1 ? groups.concat(g) : groups.filter(x => x !== g));

  return (
    <div>
      <div style={card}>
        <div style={titre}>Population évaluée</div>
        <div style={aide}>
          Groupes portés par un compte réel. Les droits sont évalués contre la configuration HAProxy en service ; l'affichage suit le catalogue et le masquage de la vue reçue.
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 6 }}>
          {audiences.map(a => <button key={a} type="button" style={chip(groups.indexOf(a) !== -1)} onClick={() => toggle(a)}>{a}</button>)}
        </div>
        <window.GroupPicker value={groups} onChange={setGroups} emptyText="Aucun groupe choisi." placeholder="Ajouter un autre groupe (ex. example-user-guacamole)…" />
      </div>

      {err && <div style={{ marginBottom: 18 }}><Banner tone="danger" title="Vision réelle indisponible">GET /api/policy/effective n'a pas répondu ({String(err)}).</Banner></div>}

      {data && (
        <React.Fragment>
          <VrEntete data={data} onlyIssues={onlyIssues} setOnlyIssues={setOnlyIssues} />
          <VrTable items={shown.items} />
          <VrDroits rights={shown.rights} />
        </React.Fragment>
      )}

      <div style={card}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div style={{ fontWeight: 600, color: 'var(--text-strong)' }}>Bilan par groupe d'entrée</div>
          <span style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>Chaque groupe évalué seul : contradictions uniquement.</span>
          <span style={{ flex: 1 }} />
          <Button variant="secondary" onClick={chargerBilan} disabled={bilan === 'loading'}>{bilan === 'loading' ? 'Calcul…' : 'Calculer'}</Button>
        </div>
        {bilan && bilan.error && <div style={{ marginTop: 10 }}><Banner tone="danger" title="Bilan indisponible">{bilan.error}</Banner></div>}
        {Array.isArray(bilan) && bilan.map(b => (
          <div key={b.group} style={{ marginTop: 12 }}>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 13, fontWeight: 600 }}>
              <button type="button" style={{ ...chip(false), fontFamily: 'var(--font-mono)' }} onClick={() => setGroups([b.group])}>{b.group}</button>
              <span style={{ marginLeft: 8, fontFamily: 'var(--font-sans)', fontWeight: 400, color: 'var(--text-muted)' }}>{b.items.length + b.rights.length ? (b.items.length + b.rights.length) + ' contradiction(s)' : 'aucune contradiction'}</span>
            </div>
            {b.items.map(i => (
              <div key={i.kind + ':' + i.id} style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 6, marginLeft: 12, fontSize: 13 }}>
                <Badge tone={(VR_VERDICTS[i.verdict] || {}).tone || 'neutral'}>{(VR_VERDICTS[i.verdict] || {}).label || i.verdict}</Badge>
                <span>{i.displayLabel || i.label}</span>
                <span style={{ color: 'var(--text-faint)' }}>{VR_DECISIONS[i.access.decision] || i.access.decision}{i.served ? (i.masked ? ', masquée' : ', affichée') : ', non servie'}</span>
              </div>
            ))}
            {b.rights.map(r => (
              <div key={'droit:' + r.id} style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 6, marginLeft: 12, fontSize: 13 }}>
                <Badge tone={(VR_RIGHT_VERDICTS[r.verdict] || {}).tone || 'neutral'}>{(VR_RIGHT_VERDICTS[r.verdict] || {}).label || r.verdict}</Badge>
                <span>Droit <span style={{ fontFamily: 'var(--font-mono)' }}>{r.id}</span></span>
                <span style={{ color: 'var(--text-faint)' }}>{VR_DECISIONS[r.access.decision] || r.access.decision}, {r.consumers.length ? r.consumers.length + ' consommateur(s)' : 'aucun consommateur'}</span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

/* Aperçu de l'accueil : les tuiles affichées, dans l'ordre et avec le libellé de
   la vue. Une tuile sans droit est marquée ; `avant` (facultatif) marque les
   tuiles nouvelles par rapport aux groupes réels. */
function VrAccueil({ items, avant }) {
  const { Badge } = window.PortalAdminDesignSystem_d1545d;
  const shown = items.filter(i => i.displayed);
  const deja = avant ? new Set(avant.filter(i => i.displayed).map(i => i.id)) : null;
  const tuile = { display: 'flex', flexDirection: 'column', gap: 8, padding: 14, borderRadius: 'var(--radius-md, 10px)', background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', minHeight: 92 };
  if (!shown.length) return <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>Aucune tuile affichée.</div>;
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(170px, 1fr))', gap: 10 }}>
      {shown.map(i => {
        const bloque = VR_BLOQUE.indexOf(i.access.decision) !== -1;
        const nouveau = deja && !deja.has(i.id);
        return (
          <div key={i.kind + ':' + i.id} style={{ ...tuile, borderColor: bloque ? 'var(--danger, #c0392b)' : nouveau ? 'var(--accent)' : 'var(--border-subtle)' }}>
            <VrIcon n={i.icon || 'link'} style={{ color: 'var(--accent)' }} />
            <div style={{ fontWeight: 600, color: 'var(--text-strong)', fontSize: 13.5 }}>{i.displayLabel || i.label}</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
              {bloque && <Badge tone="danger">Sans droit</Badge>}
              {nouveau && <Badge tone="accent">Nouvelle</Badge>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/* Ce qui change entre les groupes réels et les groupes simulés : affichage et
   accès, tuile par tuile. */
function VrEcarts({ avant, apres }) {
  const { Badge } = window.PortalAdminDesignSystem_d1545d;
  const { th, td, card } = vrStyles;
  const parId = {};
  avant.items.forEach(i => { parId[i.kind + ':' + i.id] = { avant: i }; });
  apres.items.forEach(i => { (parId[i.kind + ':' + i.id] = parId[i.kind + ':' + i.id] || {}).apres = i; });
  const aff = (i) => !i ? 'Absente' : i.displayed ? 'Affichée' : i.served ? 'Masquée' : 'Non servie';
  const acc = (i) => !i ? '—' : (VR_DECISIONS[i.access.decision] || i.access.decision);
  const lignes = Object.keys(parId).map(k => parId[k])
    .filter(x => aff(x.avant) !== aff(x.apres) || acc(x.avant) !== acc(x.apres));
  const audienceChange = avant.audience !== apres.audience;
  const entreeChange = avant.portalEntry.allowed !== apres.portalEntry.allowed;
  return (
    <div style={{ ...card, padding: 0, overflow: 'hidden' }}>
      {(audienceChange || entreeChange) && (
        <div style={{ padding: '10px 14px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, display: 'flex', gap: 14, flexWrap: 'wrap' }}>
          {audienceChange && <span>Vue reçue : <strong>{avant.audience || 'aucune'}</strong> devient <strong>{apres.audience || 'aucune'}</strong></span>}
          {entreeChange && <span>Entrée du portail : <strong>{avant.portalEntry.allowed ? 'admise' : 'refusée'}</strong> devient <strong>{apres.portalEntry.allowed ? 'admise' : 'refusée'}</strong></span>}
        </div>
      )}
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead><tr>
          <th style={th}>Tuile</th><th style={th}>Affichage actuel</th><th style={th}>Affichage simulé</th><th style={th}>Accès actuel</th><th style={th}>Accès simulé</th>
        </tr></thead>
        <tbody>
          {lignes.map(x => {
            const i = x.apres || x.avant;
            const tonA = (it) => it && it.displayed ? 'success' : 'neutral';
            const tonD = (it) => it && VR_BLOQUE.indexOf(it.access.decision) !== -1 ? 'danger' : it && it.access.decision === 'granted' ? 'success' : 'neutral';
            return (
              <tr key={i.kind + ':' + i.id}>
                <td style={td}><div style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{i.displayLabel || i.label}</div><div style={vrStyles.small}>{VR_KINDS[i.kind] || i.kind}</div></td>
                <td style={td}><Badge tone={tonA(x.avant)}>{aff(x.avant)}</Badge></td>
                <td style={td}><Badge tone={tonA(x.apres)}>{aff(x.apres)}</Badge></td>
                <td style={td}><Badge tone={tonD(x.avant)}>{acc(x.avant)}</Badge></td>
                <td style={td}><Badge tone={tonD(x.apres)}>{acc(x.apres)}</Badge></td>
              </tr>
            );
          })}
          {!lignes.length && <tr><td style={{ ...td, color: 'var(--text-muted)' }} colSpan={5}>Aucun changement d'affichage ni d'accès.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

function VisionUtilisateur() {
  const { Button, Banner, Badge } = window.PortalAdminDesignSystem_d1545d;
  const { card, titre, aide, inp } = vrStyles;
  const [login, setLogin] = React.useState('');
  const [sugg, setSugg] = React.useState([]);
  const [user, setUser] = React.useState(null);
  const [sim, setSim] = React.useState([]);
  const [avant, setAvant] = React.useState(null);
  const [apres, setApres] = React.useState(null);
  const [err, setErr] = React.useState(null);
  const [onlyIssues, setOnlyIssues] = React.useState(false);

  // Recherche à la frappe dans Keycloak (même source que les autres écrans).
  React.useEffect(() => {
    const q = login.trim();
    if (q.length < 2) { setSugg([]); return; }
    let vivant = true;
    const t = setTimeout(() => {
      window.PortalAPI.apiJson('/api/users?q=' + encodeURIComponent(q))
        .then(r => { if (vivant) setSugg(r.users || []); })
        .catch(() => { if (vivant) setSugg([]); });
    }, 200);
    return () => { vivant = false; clearTimeout(t); };
  }, [login]);

  const charger = () => {
    const l = login.trim();
    if (!l) return;
    setErr(null); setUser(null); setAvant(null); setApres(null);
    window.PortalAPI.apiJson('/api/users/' + encodeURIComponent(l) + '/groups')
      .then(u => {
        if (!u.exists) { setErr('Compte « ' + l + ' » absent de Keycloak.'); return; }
        setUser(u); setSim(u.groups || []);
      })
      .catch(e => setErr('Groupes Keycloak indisponibles (' + ((e && e.message) || 'erreur') + ').'));
  };

  const evaluer = (groups, set) => {
    if (!groups.length) { set(null); return () => {}; }
    let vivant = true;
    vrFetch(groups)
      .then(d => { if (vivant) set(d); })
      .catch(e => { if (vivant) { set(null); setErr('Vision réelle indisponible (' + ((e && e.message) || 'erreur') + ').'); } });
    return () => { vivant = false; };
  };
  const reels = user ? user.groups || [] : [];
  React.useEffect(() => evaluer(reels, setAvant), [reels.join(',')]);
  React.useEffect(() => evaluer(sim, setApres), [sim.join(',')]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const ajoutes = sim.filter(g => reels.indexOf(g) === -1);
  const retires = reels.filter(g => sim.indexOf(g) === -1);
  const modifie = ajoutes.length + retires.length > 0;
  const items = (apres && apres.items) || [];
  const shown = apres ? (onlyIssues ? vrIssues(apres) : apres) : null;

  return (
    <div>
      <div style={card}>
        <div style={titre}>Compte simulé</div>
        <div style={aide}>
          Les groupes sont lus dans Keycloak. Ajouter ou retirer des groupes simule le changement : rien n'est modifié dans l'annuaire.
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <input style={inp} value={login} list="vr-users" placeholder="Login (2 caractères minimum)…"
            onChange={e => setLogin(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') charger(); }} />
          <datalist id="vr-users">{sugg.map(u => <option key={u.username} value={u.username}>{u.name}</option>)}</datalist>
          <Button variant="primary" onClick={charger} disabled={!login.trim()}>Charger</Button>
        </div>
      </div>

      {err && <div style={{ marginBottom: 18 }}><Banner tone="danger" title="Simulation impossible">{err}</Banner></div>}

      {user && (
        <div style={card}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 6 }}>
            <div style={{ fontWeight: 600, color: 'var(--text-strong)' }}>Groupes de <span style={{ fontFamily: 'var(--font-mono)' }}>{user.login}</span></div>
            {!user.enabled && <Badge tone="danger">Compte désactivé</Badge>}
            <span style={{ flex: 1 }} />
            <Button variant="ghost" onClick={() => setSim(reels)} disabled={!modifie}>Revenir aux groupes réels</Button>
          </div>
          <window.GroupPicker value={sim} onChange={setSim} emptyText="Aucun groupe : entrée refusée." placeholder="Ajouter un groupe à simuler…" />
          {modifie && (
            <div style={{ marginTop: 10, fontSize: 13, display: 'flex', flexDirection: 'column', gap: 4 }}>
              {ajoutes.length > 0 && <div>Ajoutés : <strong>{ajoutes.join(', ')}</strong></div>}
              {retires.length > 0 && <div>Retirés : <strong>{retires.join(', ')}</strong></div>}
            </div>
          )}
        </div>
      )}

      {user && !sim.length && <div style={{ marginBottom: 18 }}><Banner tone="warning" title="Aucun groupe">Sans groupe, le compte est refusé à l'entrée du portail.</Banner></div>}

      {apres && (
        <React.Fragment>
          {modifie && avant && (
            <React.Fragment>
              <div style={{ ...titre, marginTop: 6 }}>Changements simulés</div>
              <VrEcarts avant={avant} apres={apres} />
            </React.Fragment>
          )}
          <div style={card}>
            <div style={titre}>{modifie ? "Accueil simulé" : "Accueil actuel"}</div>
            <div style={aide}>Tuiles affichées, dans l'ordre et avec les libellés de la vue reçue ({apres.audience || 'aucune'}).</div>
            <VrAccueil items={items} avant={modifie && avant ? avant.items : null} />
          </div>
          <VrEntete data={apres} onlyIssues={onlyIssues} setOnlyIssues={setOnlyIssues} />
          <VrTable items={shown.items} />
          <VrDroits rights={shown.rights} />
        </React.Fragment>
      )}
    </div>
  );
}

window.VisionReelle = VisionReelle;
window.VisionUtilisateur = VisionUtilisateur;
