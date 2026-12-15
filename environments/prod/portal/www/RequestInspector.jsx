/* Inspecteur de requête — cible la CIRCULATION des en-têtes, cookies et
   identité utilisateur à travers le pipeline (HAProxy → oauth2-proxy →
   Keycloak → autorisation → backend). Simulation animée + verdict. */

const OP = {
  add:     { color: 'var(--success-text)', bg: 'var(--success-wash)', bd: 'var(--green-100)', icon: 'plus', sign: 'Ajouté' },
  set:     { color: 'var(--success-text)', bg: 'var(--success-wash)', bd: 'var(--green-100)', icon: 'plus', sign: 'Défini' },
  strip:   { color: 'var(--danger-text)', bg: 'var(--danger-wash)', bd: 'var(--red-100)', icon: 'minus', sign: 'Retiré' },
  check:   { color: 'var(--accent)', bg: 'var(--accent-wash)', bd: 'var(--blue-100)', icon: 'shield-check', sign: 'Vérifié' },
  forward: { color: 'var(--text-muted)', bg: 'var(--surface-sunken)', bd: 'var(--border-subtle)', icon: 'arrow-right', sign: 'Transmis' },
};
const CHANNELS = [
  { id: 'user', label: 'Utilisateur', icon: 'user-round' },
  { id: 'cookies', label: 'Cookies', icon: 'cookie' },
  { id: 'headers', label: 'En-têtes HTTP', icon: 'list' },
];

function genHops(service, user, nodes, rules) {
  const node = (id) => nodes.find(n => n.id === id) || {};
  const groupsStr = user.groups.join(', ') || 'aucun';
  const hops = [];

  const denyRule = (rules || []).find(r => r.type === 'deny' && r.title.toLowerCase().includes(service.name.toLowerCase()));
  const reqGroups = service.authzGroups || null;        // OR-list de groupes autorisés
  const required = reqGroups ? service.authz : null;    // libellé affiché
  const groupEnforced = !!reqGroups && (!denyRule || denyRule.enabled);
  const edgePolicies = (rules || []).filter(r => r.enabled && (r.type === 'ratelimit' || (r.type === 'redirect' && /https/i.test(r.title)))).map(r => r.title).slice(0, 3);

  const authzHop = (allowed) => ({
    nodeId: 'haproxy', title: 'HAProxy — autorisation',
    sub: denyRule ? `Règle : ${denyRule.title}` : (required ? `Exige ${required}` : 'Exige : authentifié'),
    verdict: allowed ? 'allow' : 'deny',
    channels: {
      user: [{ op: 'check', t: required ? `groupes : ${groupsStr}` : 'authentifié : oui' }],
      cookies: [{ op: 'forward', t: '_oauth2_proxy (inchangé)' }],
      headers: [{ op: 'check', t: reqGroups ? `X-Auth-Request-Groups ∈ {${reqGroups.join(', ')}} ? ${allowed ? 'oui' : 'non'}` : 'identité présente ✓' }],
    },
    note: allowed ? (denyRule && !denyRule.enabled ? `Autorisé — la règle « ${denyRule.title} » est désactivée.` : 'Autorisation accordée.') : `Refusé 403 — aucun groupe autorisé (${reqGroups ? reqGroups.join(' / ') : ''}).`,
  });

  // 1. Client
  hops.push({
    nodeId: 'client', title: 'Client', sub: 'Requête sortante',
    channels: {
      user: [user.authed ? { op: 'forward', t: `session : ${user.name}` } : { op: 'add', t: 'anonyme (aucune session)' }],
      cookies: [user.authed ? { op: 'forward', t: '_oauth2_proxy=eyJ…' } : { op: 'strip', t: 'aucun cookie de session' }],
      headers: [{ op: 'set', t: `Host: ${service.host}` }, { op: 'set', t: 'User-Agent: Mozilla/5.0' }, { op: 'set', t: 'GET / HTTP/2' }],
    },
  });

  // 1.5 Passerelle Kemp — TLS L7 ; apporte les en-têtes X-Forwarded-* (vraie IP client)
  if (service.viaKemp) {
    hops.push({
      nodeId: 'kemp', title: 'Kemp LoadMaster', sub: 'TLS L7 — manuel, non bloquant',
      verdict: 'kemp',
      channels: {
        user: [{ op: 'forward', t: 'identité inchangée' }],
        cookies: [{ op: 'forward', t: 'cookies transmis' }],
        headers: [
          { op: 'add', t: 'X-Forwarded-For: 10.0.0.42' },
          { op: 'add', t: 'X-Forwarded-Proto: https' },
          { op: 'add', t: 'X-Forwarded-Port: 443' },
        ],
      },
      note: 'Kemp TLS-termine et renseigne X-Forwarded-* (vraie IP client). Contrôle manuel et non bloquant : la requête n’est jamais refusée ici.',
    });
  }

  // 2. HAProxy edge
  hops.push({
    nodeId: 'haproxy', title: 'HAProxy — edge', sub: 'HTTPS forcé · rate-limit · X-Forwarded',
    policy: edgePolicies,
    channels: {
      user: [{ op: 'forward', t: user.authed ? `session : ${user.name}` : 'anonyme' }],
      cookies: [{ op: 'forward', t: '_oauth2_proxy → oauth2-proxy' }],
      headers: service.viaKemp
        ? [{ op: 'strip', t: 'X-Forwarded-User / -Email / -Groups (anti-spoof)' }, { op: 'forward', t: 'X-Forwarded-For / -Proto (fourni par Kemp)' }, { op: 'check', t: 'source de confiance : Kemp' }]
        : [{ op: 'strip', t: 'X-Forwarded-User / -Email / -Groups (anti-spoof)' }, { op: 'add', t: 'X-Forwarded-For / -Proto / -Port' }],
    },
  });

  if (service.bypass) {
    if (groupEnforced) {
      const allowed = user.groups.some(g => reqGroups.includes(g));
      hops.push(authzHop(allowed));
      if (!allowed) return { hops, outcome: { kind: 'deny', code: '403 — Interdit', detail: `${user.name} : aucun groupe autorisé (${reqGroups.join(' / ')}).` } };
    }
    hops.push({
      nodeId: service.backend, title: `${node(service.backend).label} — OIDC natif`, sub: 'Authentification gérée par l’application',
      verdict: 'served',
      channels: {
        user: [{ op: 'forward', t: 'identité non injectée par HAProxy' }],
        cookies: [{ op: 'forward', t: 'cookie applicatif (géré par le service)' }],
        headers: [{ op: 'forward', t: 'X-Forwarded-* transmis' }, { op: 'strip', t: 'aucun en-tête X-Auth-Request-*' }],
      },
      note: 'Bypass HAProxy : le service réalise sa propre redirection OIDC vers Keycloak.',
    });
    return { hops, outcome: { kind: 'bypass', code: 'Atteint le service', detail: 'Autorisation déléguée à l’application (OIDC natif).' } };
  }

  // oauth2-proxy
  hops.push({
    nodeId: 'oauth2', title: 'oauth2-proxy', sub: '/oauth2/auth · validation de session',
    verdict: user.authed ? 'pass' : 'redirect',
    channels: {
      user: [{ op: 'check', t: user.authed ? `session validée : ${user.name}` : 'session absente ou expirée' }],
      cookies: [{ op: 'check', t: '_oauth2_proxy déchiffré & vérifié' }],
      headers: user.authed ? [
        { op: 'add', t: `X-Auth-Request-User: ${user.name}` },
        { op: 'add', t: `X-Auth-Request-Email: ${user.email}` },
        { op: 'add', t: `X-Auth-Request-Groups: ${groupsStr}` },
        { op: 'add', t: 'Authorization: Bearer eyJhbGciOi…' },
      ] : [{ op: 'add', t: 'Location: /oauth2/sign_in?rd=…' }],
    },
    note: user.authed ? 'Session valide → en-têtes d’identité injectés dans la requête.' : 'Pas de session → redirection 302 vers Keycloak.',
  });

  if (!user.authed) {
    hops.push({
      nodeId: 'keycloak', title: 'Keycloak', sub: 'Mire de connexion SSO',
      channels: {
        user: [{ op: 'add', t: 'demande d’authentification' }],
        cookies: [{ op: 'add', t: 'KEYCLOAK_SESSION (à créer)' }],
        headers: [{ op: 'forward', t: 'redirige vers le formulaire OIDC' }],
      },
    });
    return { hops, outcome: { kind: 'redirect', code: '302 — Login SSO', detail: 'Requête non authentifiée redirigée vers Keycloak.' } };
  }

  hops.push({
    nodeId: 'keycloak', title: 'Keycloak', sub: 'Fournisseur OIDC · claims groupes',
    channels: {
      user: [{ op: 'add', t: `groups claim : ${groupsStr}` }],
      cookies: [{ op: 'forward', t: 'KEYCLOAK_SESSION (SSO actif)' }],
      headers: [{ op: 'forward', t: 'jeton signé renvoyé à oauth2-proxy' }],
    },
  });

  const allowed = groupEnforced ? user.groups.some(g => reqGroups.includes(g)) : user.authed;
  hops.push(authzHop(allowed));
  if (!allowed) {
    return { hops, outcome: { kind: 'deny', code: '403 — Interdit', detail: `${user.name} : aucun groupe autorisé (${reqGroups.join(' / ')}).` } };
  }

  hops.push({
    nodeId: service.backend, title: node(service.backend).label, sub: node(service.backend).sub,
    verdict: 'served',
    channels: {
      user: [{ op: 'forward', t: `identité transmise : ${user.name}` }],
      cookies: [{ op: 'strip', t: '_oauth2_proxy retiré (non transmis au backend)' }],
      headers: [{ op: 'forward', t: 'X-Auth-Request-User / -Email / -Groups' }, { op: 'forward', t: 'Authorization: Bearer' }],
    },
  });
  return { hops, outcome: { kind: 'allow', code: '200 — Servi', detail: `Requête servie par ${node(service.backend).label}.` } };
}

function RequestInspector(props) {
  const { Badge, Button, Select } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const arch = props.arch;
  const { nodes, services } = arch;
  const users = props.users;
  const rules = props.rules;

  const [serviceId, setServiceId] = React.useState('vault');
  const [userId, setUserId] = React.useState('user1');
  const [focus, setFocus] = React.useState('all');
  const [step, setStep] = React.useState(-1); // -1 = statique (tout visible)
  const timer = React.useRef(null);

  const service = services.find(s => s.id === serviceId) || services[0];
  const user = users.find(u => u.id === userId) || users[0];
  const { hops, outcome } = React.useMemo(() => genHops(service, user, nodes, rules), [serviceId, userId, rules]);

  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });
  React.useEffect(() => () => clearInterval(timer.current), []);
  // reset animation when inputs change
  React.useEffect(() => { clearInterval(timer.current); setStep(-1); }, [serviceId, userId]);

  const simulate = () => {
    clearInterval(timer.current);
    setStep(0);
    let i = 0;
    timer.current = setInterval(() => {
      i += 1;
      if (i >= hops.length) { clearInterval(timer.current); setStep(hops.length); return; }
      setStep(i);
    }, 750);
  };
  const reset = () => { clearInterval(timer.current); setStep(-1); };

  const simEnded = step >= hops.length;
  const outMeta = {
    allow: { tone: 'success', icon: 'check-circle' }, served: { tone: 'success', icon: 'check-circle' },
    deny: { tone: 'danger', icon: 'ban' }, redirect: { tone: 'warning', icon: 'corner-up-right' },
    bypass: { tone: 'warning', icon: 'shield-off' },
  }[outcome.kind];

  const channelsShown = focus === 'all' ? CHANNELS : CHANNELS.filter(c => c.id === focus);

  return (
    <div>
      {/* Controls */}
      <div style={ri.controls}>
        <div style={{ display: 'flex', alignItems: 'flex-end', gap: 16, flexWrap: 'wrap' }}>
          <label style={ri.ctrl}>
            <span style={ri.ctrlLabel}>Service ciblé</span>
            <div style={{ width: 230 }}>
              <Select value={serviceId} onChange={e => setServiceId(e.target.value)}
                options={services.map(s => ({ value: s.id, label: `${s.name} — ${s.host}` }))} />
            </div>
          </label>
          <label style={ri.ctrl}>
            <span style={ri.ctrlLabel}>Utilisateur</span>
            <div style={{ width: 180 }}>
              <Select value={userId} onChange={e => setUserId(e.target.value)}
                options={users.map(u => ({ value: u.id, label: u.name }))} />
            </div>
          </label>
          <div style={{ display: 'flex', gap: 8 }}>
            <Button variant="primary" icon={<I n="play" />} onClick={simulate}>Simuler la requête</Button>
            <Button variant="secondary" icon={<I n="rotate-ccw" />} onClick={reset}>Réinitialiser</Button>
          </div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 14, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>Groupes :</span>
          {user.authed ? user.groups.map(g => <Badge key={g} tone="neutral" mono>{g}</Badge>) : <Badge tone="warning">non authentifié</Badge>}
          <span style={{ width: 1, height: 18, background: 'var(--border-default)', margin: '0 4px' }} />
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>Cibler la circulation :</span>
          <div style={ri.seg}>
            {[{ id: 'all', label: 'Tout' }, ...CHANNELS].map(c => (
              <button key={c.id} onClick={() => setFocus(c.id)} style={{ ...ri.segBtn, ...(focus === c.id ? ri.segOn : null) }}>
                {c.icon && <I n={c.icon} />}{c.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Flow strip */}
      <div style={ri.strip}>
        {hops.map((h, i) => {
          const active = step === -1 || simEnded ? false : i === step;
          const done = step === -1 || simEnded ? true : i < step;
          const vMeta = h.verdict === 'deny' ? 'danger' : h.verdict === 'redirect' ? 'warning' : h.verdict === 'kemp' ? 'warning' : null;
          return (
            <React.Fragment key={i}>
              {i > 0 && <span style={{ ...ri.conn, background: done ? 'var(--accent)' : 'var(--border-default)' }} />}
              <div style={{
                ...ri.pill,
                borderColor: active ? 'var(--accent)' : vMeta ? `var(--${vMeta})` : 'var(--border-default)',
                background: active ? 'var(--accent)' : 'var(--surface-card)',
                color: active ? '#fff' : 'var(--text-body)',
                boxShadow: active ? 'var(--shadow-md)' : 'none',
                opacity: step === -1 || simEnded || i <= step ? 1 : 0.45,
              }}>
                <I n={nodes.find(n => n.id === h.nodeId)?.icon || 'box'} />
                <span style={{ fontWeight: 600, fontSize: 12.5, whiteSpace: 'nowrap' }}>{h.title}</span>
              </div>
            </React.Fragment>
          );
        })}
        <span style={{ ...ri.conn, background: simEnded || step === -1 ? (outMeta.tone === 'danger' ? 'var(--danger)' : outMeta.tone === 'warning' ? 'var(--warning)' : 'var(--success)') : 'var(--border-default)' }} />
        <div style={{ ...ri.outcome, background: `var(--${outMeta.tone}-wash)`, borderColor: `var(--${outMeta.tone}-text)`, color: `var(--${outMeta.tone}-text)`, opacity: simEnded || step === -1 ? 1 : 0.45 }}>
          <I n={outMeta.icon} /><span style={{ fontWeight: 700, fontSize: 12.5 }}>{outcome.code}</span>
        </div>
      </div>
      <p style={{ margin: '0 0 20px', fontSize: 13, color: 'var(--text-muted)' }}>{outcome.detail}</p>

      {/* Hop cards — circulation par canal */}
      <div style={ri.cards}>
        {hops.map((h, i) => {
          const dim = !(step === -1 || simEnded) && i > step;
          const active = !(step === -1 || simEnded) && i === step;
          const vBadge = h.verdict && { pass: ['success', 'session OK'], allow: ['success', 'autorisé'], deny: ['danger', 'refusé 403'], redirect: ['warning', 'redirigé 302'], served: ['success', 'servi'], kemp: ['warning', 'non bloquant'] }[h.verdict];
          return (
            <div key={i} style={{ ...ri.card, opacity: dim ? 0.4 : 1, borderColor: active ? 'var(--accent)' : 'var(--border-subtle)', boxShadow: active ? 'var(--shadow-md)' : 'var(--shadow-sm)' }}>
              <div style={ri.cardHead}>
                <span style={ri.hopNo}>{i + 1}</span>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div style={{ fontWeight: 600, fontSize: 13.5, color: 'var(--text-strong)' }}>{h.title}</div>
                  <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>{h.sub}</div>
                </div>
                {vBadge && <Badge tone={vBadge[0]} pill>{vBadge[1]}</Badge>}
              </div>
              {h.policy && (
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', padding: '0 14px 4px' }}>
                  {h.policy.map(p => <Badge key={p} tone="accent">{p}</Badge>)}
                </div>
              )}
              <div style={ri.cardBody}>
                {channelsShown.map(ch => (
                  <div key={ch.id} style={{ marginBottom: 10 }}>
                    <div style={ri.chanLabel}><I n={ch.icon} />{ch.label}</div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                      {h.channels[ch.id].map((entry, j) => {
                        const m = OP[entry.op];
                        return (
                          <div key={j} style={{ ...ri.entry, background: m.bg, borderColor: m.bd }}>
                            <span style={{ ...ri.opIcon, color: m.color }}><I n={m.icon} /></span>
                            <code style={ri.entryText}>{entry.t}</code>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
              {h.note && <div style={ri.note}>{h.note}</div>}
            </div>
          );
        })}
      </div>
    </div>
  );
}

const ri = {
  controls: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: 18, boxShadow: 'var(--shadow-sm)', marginBottom: 20 },
  ctrl: { display: 'flex', flexDirection: 'column', gap: 6 },
  ctrlLabel: { fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-faint)' },
  seg: { display: 'inline-flex', border: '1px solid var(--border-default)', borderRadius: 'var(--radius-md)', overflow: 'hidden', background: 'var(--surface-card)' },
  segBtn: { display: 'inline-flex', alignItems: 'center', gap: 6, padding: '5px 11px', height: 30, border: 0, borderRight: '1px solid var(--border-subtle)', background: 'transparent', color: 'var(--text-muted)', cursor: 'pointer', fontFamily: 'var(--font-sans)', fontSize: 12.5, fontWeight: 500 },
  segOn: { background: 'var(--accent-wash)', color: 'var(--accent)', fontWeight: 600 },
  strip: { display: 'flex', alignItems: 'center', gap: 0, flexWrap: 'wrap', rowGap: 10, padding: '16px', background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', marginBottom: 12 },
  pill: { display: 'inline-flex', alignItems: 'center', gap: 7, padding: '7px 12px', border: '1.5px solid', borderRadius: 999, transition: 'all .2s ease' },
  conn: { width: 22, height: 2, flex: '0 0 auto', transition: 'background .2s ease' },
  outcome: { display: 'inline-flex', alignItems: 'center', gap: 7, padding: '7px 12px', border: '1.5px solid', borderRadius: 999 },
  cards: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 14 },
  card: { display: 'flex', flexDirection: 'column', background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', transition: 'opacity .2s ease, box-shadow .2s ease, border-color .2s ease' },
  cardHead: { display: 'flex', alignItems: 'center', gap: 10, padding: '12px 14px', borderBottom: '1px solid var(--border-subtle)' },
  hopNo: { width: 22, height: 22, flex: '0 0 auto', borderRadius: 999, background: 'var(--gray-800)', color: '#fff', fontSize: 12, fontWeight: 700, display: 'flex', alignItems: 'center', justifyContent: 'center' },
  cardBody: { padding: '12px 14px' },
  chanLabel: { display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-faint)', marginBottom: 6 },
  entry: { display: 'flex', alignItems: 'flex-start', gap: 8, padding: '6px 8px', border: '1px solid', borderRadius: 'var(--radius-sm)' },
  opIcon: { display: 'inline-flex', flex: '0 0 auto', marginTop: 1 },
  entryText: { fontFamily: 'var(--font-mono)', fontSize: 11.5, color: 'var(--text-body)', lineHeight: 1.45, wordBreak: 'break-word' },
  note: { padding: '10px 14px', borderTop: '1px solid var(--border-subtle)', background: 'var(--surface-sunken)', fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.45 },
};

window.RequestInspector = RequestInspector;
