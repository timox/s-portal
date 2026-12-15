/* Surveillance — vue ADMIN (lecture seule). cf. agent-specifications/SURVEILLANCE-PAGE-SPEC.md
   Rend les FAITS renvoyes par les object-URL /api/* : observe (agents) + declare (inventaire).
   Le front NE TRANCHE PAS, n'agrege pas, ne corrige pas : il rend ce que l'API renvoie.
   - Rafraichissement = POLLING (intervalle reglable). PAS de SSE ici.
   - Chaque tuile est AUTONOME : une section en erreur (agent_unreachable, 501
     not_implemented, ...) affiche son erreur SANS casser les autres, JAMAIS un faux OK.
   - Aucune action mutante (surveillance = lecture). Le pilotage HAProxy releve d'une
     page admin separee.
   Endpoints reellement disponibles cables tels quels (object-URL) :
     /api/vms                                    -> A (sante flotte) + C (conteneurs) + D (ressources hote)
     /api/sessions                               -> E (KPI sessions Guacamole + Keycloak)
     /api/applications/haproxy/api/runtime       -> B (HAProxy runtime)
   Logs agreges : rebranche sur GET /api/logs (objet Log, store syslog du coeur).
   Sonde runtime hote (zones aveugles) a definir. Tuiles neutralisees (voir plus bas).
   Endpoints [CODER]/[AJOUTER] (spec) : la tuile TENTE l'appel et affiche le vrai statut
   (404/501/502/unreachable) — c'est la carte vivante de ce qui reste a implementer. */
// Dashboards Grafana en iframe. Liste = inventaire (GET /api/policy/grafana-dashboards).
// L'affichage depend de Grafana (allow_embedding) et de la session ; sinon l'iframe reste
// vide : le lien « Ouvrir dans Grafana » reste disponible.
function GrafanaTile() {
  const [list, setList] = React.useState(null);
  const [err, setErr] = React.useState(null);
  const [sel, setSel] = React.useState('');
  React.useEffect(() => {
    window.PortalAPI.apiJson('/api/policy/grafana-dashboards')
      .then(r => { const d = (r && r.dashboards) || []; setList(d); if (d.length) setSel(d[0].id); })
      .catch(e => { setList([]); setErr('Liste indisponible : ' + (e && e.message ? e.message : e)); });
  }, []);
  if (list === null) return <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement…</div>;
  if (err) return <div style={{ color: 'var(--danger,#e5484d)', fontSize: 14 }}>{err}</div>;
  if (!list.length) return <div style={{ color: 'var(--text-faint)', fontSize: 14 }}>Aucun dashboard déclaré (pomeguac_grafana_dashboards).</div>;
  const cur = list.find(d => d.id === sel) || list[0];
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, height: 'calc(100vh - 260px)', minHeight: 420 }}>
      <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
        {list.length > 1 && <select value={cur.id} onChange={e => setSel(e.target.value)} style={{ padding: 6 }}>
          {list.map(d => <option key={d.id} value={d.id}>{d.title}</option>)}
        </select>}
        <a href={cur.url} target="_blank" rel="noopener noreferrer" style={{ fontSize: 13 }}>Ouvrir dans Grafana</a>
      </div>
      <iframe key={cur.id} title={cur.title} src={cur.url} style={{ flex: 1, width: '100%', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', background: 'var(--surface-card)' }} />
    </div>
  );
}

function SurveillancePage() {
  const { Tabs } = window.PortalAdminDesignSystem_d1545d;
  const [tab, setTab] = React.useState('flotte');
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;

  // Polling : un seul tick au niveau page, chaque tuile re-fetch quand il change.
  const INTERVALS = [{ s: 0, label: 'Pause' }, { s: 5, label: '5 s' }, { s: 10, label: '10 s' }, { s: 15, label: '15 s' }];
  const [intervalS, setIntervalS] = React.useState(10);
  const [tick, setTick] = React.useState(0);
  React.useEffect(() => {
    if (!intervalS) return undefined;
    const h = setInterval(() => setTick(t => t + 1), intervalS * 1000);
    return () => clearInterval(h);
  }, [intervalS]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const header = (
    <div style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
      <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>Rafraichissement</span>
      <div style={{ display: 'inline-flex', gap: 6 }}>
        {INTERVALS.map(it => {
          const on = intervalS === it.s;
          return (
            <button key={it.s} onClick={() => setIntervalS(it.s)} style={{
              padding: '5px 11px', borderRadius: 999, fontSize: 12.5, cursor: 'pointer',
              border: '1px solid ' + (on ? 'var(--accent,#3b82f6)' : 'var(--border-default)'),
              background: on ? 'var(--accent-soft,rgba(59,130,246,0.12))' : 'var(--surface-card)',
              color: on ? 'var(--accent,#3b82f6)' : 'var(--text-muted)', fontWeight: on ? 600 : 400,
            }}>{it.label}</button>
          );
        })}
      </div>
      <button onClick={() => setTick(t => t + 1)} title="Recharger maintenant" style={{
        display: 'inline-flex', alignItems: 'center', gap: 6, padding: '5px 11px', borderRadius: 8,
        border: '1px solid var(--border-default)', background: 'var(--surface-card)',
        color: 'var(--text-body)', fontSize: 12.5, cursor: 'pointer',
      }}><I n="refresh-cw" style={{ width: 14, height: 14 }} />Recharger</button>
    </div>
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Surveillance', actions: header })}
      <div style={{ padding: '0 32px' }}>
        <Tabs active={tab} onChange={setTab} items={[
          { id: 'flotte', label: 'Flotte', icon: <I n="server" /> },
          { id: 'sessions', label: 'Sessions', icon: <I n="activity" /> },
          { id: 'haproxy', label: 'HAProxy', icon: <I n="network" /> },
          { id: 'charge', label: 'Charge', icon: <I n="gauge" /> },
          { id: 'auth', label: 'Auth', icon: <I n="key-round" /> },
          { id: 'grafana', label: 'Grafana', icon: <I n="bar-chart-3" /> },
        ]} />
      </div>
      <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
        <div style={{ fontSize: 13, color: 'var(--text-muted)', maxWidth: 820, marginBottom: 20 }}>
          Etat <strong>observe</strong> (agents) et <strong>declare</strong> (inventaire) de la flotte.
          Lecture seule, polling{intervalS ? ' (' + intervalS + ' s)' : ' en pause'}. Chaque section est
          autonome : une erreur (<code style={sv.code}>agent injoignable</code>, <code style={sv.code}>501</code>)
          s'affiche telle quelle, jamais masquee par un faux « OK ».
        </div>

        {tab === 'flotte' && <FleetTile tick={tick} />}
        {tab === 'sessions' && <React.Fragment><SessionsTile tick={tick} /><TraceTile tick={tick} /></React.Fragment>}
        {tab === 'haproxy' && <HaproxyTile tick={tick} />}
        {tab === 'charge' && <BlindSpotsTile tick={tick} />}
        {tab === 'auth' && <React.Fragment><OauthActivityTile tick={tick} /><AuthTile /></React.Fragment>}
        {tab === 'grafana' && <GrafanaTile />}
      </div>
    </div>
  );
}

/* --------------------------------------------------------------------------
 * Helper de fetch d'une tuile : capture {ok, status, body} pour afficher
 * l'erreur sans fallback. Re-fetch a chaque changement de `tick`.
 * ------------------------------------------------------------------------ */
function useApi(path, tick) {
  const [st, setSt] = React.useState({ loading: true, data: null, err: null });
  React.useEffect(() => {
    let alive = true;
    // Ne pas remettre loading=true sur les refresh (evite le clignotement) : on
    // garde l'ancienne donnee affichee jusqu'a la nouvelle reponse.
    window.PortalAPI.api(path)
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        if (!alive) return;
        if (ok) setSt({ loading: false, data: b, err: null });
        else setSt({ loading: false, data: null, err: { code: status, msg: (b && b.error) || ('HTTP ' + status) } });
      })
      .catch(() => { if (alive) setSt({ loading: false, data: null, err: { code: 0, msg: 'Reseau indisponible' } }); });
    return () => { alive = false; };
  }, [path, tick]);
  return st;
}

function Tile({ icon, title, tag, desc, children }) {
  const tg = TAGS[tag] || TAGS.OK;
  return (
    <section style={sv.tile}>
      <div style={sv.tileHead}>
        <span style={sv.tileTitle}>
          <span style={{ display: 'inline-flex', ...{} }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + icon + '"></i>' }} />
          {title}
        </span>
        <span style={{ ...sv.tag, color: tg.c, borderColor: tg.b, background: tg.bg }}>{tg.label}</span>
      </div>
      {desc && <div style={sv.tileDesc}>{desc}</div>}
      <div>{children}</div>
    </section>
  );
}

// Bandeau d'erreur factuel d'une tuile (jamais un faux OK).
function TileError({ err }) {
  const { Banner } = window.PortalAdminDesignSystem_d1545d;
  const title = err.code === 0 ? 'Reseau indisponible'
    : err.code === 403 ? 'Acces refuse'
    : err.code === 404 ? 'Endpoint absent (404)'
    : err.code === 501 ? 'Non implemente (501)'
    : err.code === 502 ? 'Backend injoignable (502)'
    : err.code === 503 ? 'Service indisponible (503)'
    : 'Erreur ' + err.code;
  return <Banner tone="danger" title={title}>{err.msg}</Banner>;
}

function Loading() {
  return <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>Chargement…</div>;
}

/* ===== A + C + D : Flotte, hotes & conteneurs (credential/admin/infra) ===== */
function FleetTile({ tick }) {
  const { Banner, Badge } = window.PortalAdminDesignSystem_d1545d;
  const { data, err, loading } = useApi('/api/vms', tick);
  // /api/vms (api-v2) : enveloppe {data:{agents:{<nom>:{endpoint,reachable,metrics}}}}.
  const agents = (data && data.data && data.data.agents) || null;
  const vms = agents ? Object.keys(agents).map(name => {
    const a = agents[name] || {};
    const ep = a.endpoint || '';
    const mIp = ep.match(/\/\/([^:/]+)/);
    const isCore = name === 'portail-ansible' || ep.indexOf('//agent:') >= 0;
    return {
      host: name, ip: isCore ? null : (mIp ? mIp[1] : null),
      role: isCore ? 'core' : 'satellite',
      metrics: a.reachable ? (a.metrics || null) : null,
      agent: { present: true, reachable: !!a.reachable },
    };
  }) : ((data && data.vms) || []);
  const generatedAt = (data && data.data && data.data.generatedAt) || (data && data.generatedAt);
  const bar = (pct) => {
    const p = Math.max(0, Math.min(100, Number(pct)));
    const col = p >= 90 ? 'var(--danger,#e5484d)' : p >= 75 ? 'var(--warning,#e6a23c)' : 'var(--success,#30a46c)';
    return <div style={sv.barWrap}><div style={{ ...sv.barFill, width: p + '%', background: col }} /></div>;
  };
  return (
    <Tile icon="server" title="Flotte, hotes & conteneurs" tag="OK"
      desc="Topologie coeur + satellites (inventaire) enrichie des metriques live des agents joignables. VM sans agent -> supervision Grafana/Loki (metriques absentes).">
      {loading && !data && <Loading />}
      {err && <TileError err={err} />}
      {data && data.error && <Banner tone="warning" title="Carte d'infrastructure">{data.error}</Banner>}
      {data && vms.length > 0 && (
        <table style={sv.table}>
          <thead><tr>
            <th style={sv.th}>VM</th><th style={sv.th}>Role</th><th style={sv.th}>Agent</th>
            <th style={sv.th}>CPU (load 1m)</th><th style={sv.th}>Memoire</th>
            <th style={sv.th}>Disque max</th><th style={sv.th}>Conteneurs</th>
          </tr></thead>
          <tbody>
            {vms.map((vm, i) => {
              const m = vm.metrics;
              const ag = vm.agent || {};
              const agTone = !ag.present ? 'neutral' : ag.reachable ? 'success' : 'danger';
              const agLabel = !ag.present ? 'aucun' : ag.reachable ? 'joignable' : 'injoignable';
              return (
                <tr key={(vm.host || '') + i}>
                  <td style={sv.td}>
                    <div style={{ fontWeight: 500 }}>{vm.host || (m && m.hostname) || '?'}</div>
                    {vm.ip && <div style={sv.faint}>{vm.ip}</div>}
                  </td>
                  <td style={sv.td}>{vm.role || '—'}</td>
                  <td style={sv.td}><Badge tone={agTone}>{agLabel}</Badge></td>
                  <td style={sv.td}>{m && m.cpuLoadPct != null ? <div>{bar(m.cpuLoadPct)}<span style={sv.faint}>{m.cpuLoadPct}% · {m.ncpu || '?'} cpu</span></div> : <span style={sv.faint}>—</span>}</td>
                  <td style={sv.td}>{m && m.memUsedPct != null ? <div>{bar(m.memUsedPct)}<span style={sv.faint}>{m.memUsedPct}%</span></div> : <span style={sv.faint}>—</span>}</td>
                  <td style={sv.td}>{m && m.maxDisk ? <div>{bar(m.maxDisk.usePct)}<span style={sv.faint}>{m.maxDisk.usePct}% · {m.maxDisk.mount}</span></div> : <span style={sv.faint}>—</span>}</td>
                  <td style={sv.td}>{m && m.containersRunning != null ? <span>{m.containersRunning}{m.containers != null ? ' / ' + m.containers : ''}</span> : <span style={sv.faint}>—</span>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {generatedAt && <div style={{ ...sv.faint, marginTop: 8 }}>Carte inventaire rendue : {generatedAt}</div>}
    </Tile>
  );
}

/* ===== E : Sessions — DEUX couches SÉPARÉES (jamais fusionnées) =====
   `sso` (KeycloakLogin) et `tunnels` (Session native Guacamole) sont rendues
   dans deux tables distinctes. Aucune corrélation, aucun agrégat : chaque couche
   affiche sa propre provenance, telle que l'API la renvoie. */
function svFmtWhen(s) {
  if (!s) return '—';
  try { return new Date(s).toLocaleString('fr-FR'); } catch (e) { return String(s); }
}
function svFmtSecs(n) {
  return (n == null || !isFinite(n)) ? '—' : Math.max(0, Math.round(n)) + ' s';
}
function svProvenance(p) {
  if (!p) return null;
  if (typeof p === 'string') return p;
  try { return JSON.stringify(p); } catch (e) { return null; }
}

function SessionsTile({ tick }) {
  const { Banner, Badge } = window.PortalAdminDesignSystem_d1545d;
  const { data, err, loading } = useApi('/api/sessions', tick);
  const body = data || {};
  const sso = (body.data && body.data.sso) || [];
  const tunnels = (body.data && body.data.tunnels) || [];
  const provenance = body.provenance || {};
  // sourceErrors : tolérant sur l'emplacement (racine du corps ou sous data).
  const rawErrors = body.sourceErrors || (body.data && body.data.sourceErrors) || null;
  const errList = Array.isArray(rawErrors) ? rawErrors
    : (rawErrors && typeof rawErrors === 'object')
      ? Object.keys(rawErrors).map(k => k + ' : ' + (typeof rawErrors[k] === 'string' ? rawErrors[k] : JSON.stringify(rawErrors[k])))
      : (rawErrors ? [String(rawErrors)] : []);
  const clientLabel = (c) => (typeof c === 'string' ? c : (c && (c.clientId || c.name)) || '?');
  // La couche tunnels est-elle INDISPONIBLE (vs vraiment 0) ? -> ne pas mentir.
  const tunnelsUnavail = errList.some(e => /activesessions|tunnel/i.test(e));
  return (
    <Tile icon="activity" title="Sessions" tag="OK"
      desc="Deux couches distinctes, jamais corrélées : les sessions SSO Keycloak (identité) et les tunnels natifs Guacamole (transport RDP/SSH/VNC). Un tunnel qui survit à l'expiration du SSO reste visible dans sa couche, sans être rattaché à une session SSO.">
      {loading && !data && <Loading />}
      {err && <TileError err={err} />}
      {errList.length > 0 && <Banner tone="warning" title="Sources injoignables">{errList.join(' · ')} — une couche peut être incomplète.</Banner>}
      {data && (
        <React.Fragment>
          <div style={{ ...sv.subTitle, marginTop: 6 }}>Sessions SSO (Keycloak)</div>
          {svProvenance(provenance.sso) && <div style={{ ...sv.faint, marginBottom: 6 }}>Provenance : {svProvenance(provenance.sso)}</div>}
          {sso.length === 0 ? (
            <div style={{ ...sv.faint, padding: '4px 0' }}>Aucune session SSO active.</div>
          ) : (
            <table style={sv.table}>
              <thead><tr>
                <th style={sv.th}>Utilisateur</th>
                <th style={sv.th}>IP</th>
                <th style={sv.th}>Session</th>
                <th style={sv.th}>Clients</th>
                <th style={sv.th}>Inactivité</th>
                <th style={sv.th}>Restant</th>
                <th style={sv.th}>Verrou</th>
              </tr></thead>
              <tbody>
                {sso.map((s, i) => (
                  <tr key={s.sessionId || i}>
                    <td style={sv.td}><strong>{s.username || '—'}</strong></td>
                    <td style={sv.td}><span style={{ ...sv.faint, fontFamily: 'var(--font-mono)' }}>{s.ip || '—'}</span></td>
                    <td style={sv.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}>{s.sessionId ? String(s.sessionId).slice(0, 8) : '—'}</span></td>
                    <td style={sv.td}>{(s.clients || []).length
                      ? s.clients.map((c, j) => <Badge key={j} tone="neutral">{clientLabel(c)}</Badge>)
                      : <span style={sv.faint}>—</span>}</td>
                    <td style={sv.td}>{svFmtSecs(s.inactivitySecs)}</td>
                    <td style={sv.td}>{svFmtSecs(s.remainingSecs)}</td>
                    <td style={sv.td}><Badge tone={s.locked ? 'accent' : 'neutral'}>{s.locked ? 'verrouillé' : 'non'}</Badge></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          <div style={{ ...sv.subTitle, marginTop: 22 }}>Tunnels (sessions natives Guacamole)</div>
          {svProvenance(provenance.tunnels) && <div style={{ ...sv.faint, marginBottom: 6 }}>Provenance : {svProvenance(provenance.tunnels)}</div>}
          {tunnels.length === 0 ? (
            <div style={{ ...sv.faint, padding: '4px 0' }}>{tunnelsUnavail ? 'Indisponible — couche tunnels non constatée (compte de service Guacamole).' : 'Aucun tunnel actif.'}</div>
          ) : (
            <table style={sv.table}>
              <thead><tr>
                <th style={sv.th}>Utilisateur</th>
                <th style={sv.th}>Connexion</th>
                <th style={sv.th}>Protocole</th>
                <th style={sv.th}>Source</th>
                <th style={sv.th}>Hôte distant</th>
                <th style={sv.th}>Démarrée</th>
                <th style={sv.th}>Active</th>
              </tr></thead>
              <tbody>
                {tunnels.map((t, i) => (
                  <tr key={(t.connection || '') + i}>
                    <td style={sv.td}><strong>{t.username || '—'}</strong></td>
                    <td style={sv.td}>{t.connection || '—'}</td>
                    <td style={sv.td}>{t.protocol || '—'}</td>
                    <td style={sv.td}>{t.source || '—'}</td>
                    <td style={sv.td}><span style={{ ...sv.faint, fontFamily: 'var(--font-mono)' }}>{t.remote_host || '—'}</span></td>
                    <td style={sv.td}><span style={{ ...sv.faint, fontFamily: 'var(--font-mono)' }}>{svFmtWhen(t.start)}</span></td>
                    <td style={sv.td}><Badge tone={t.active ? 'success' : 'neutral'}>{t.active ? 'active' : 'inactive'}</Badge></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </React.Fragment>
      )}
    </Tile>
  );
}

/* ===== E' : Trace de session — évènements lus comme des LIGNES DE LOG =====
   GET /api/logs?category=session : évènements de cycle de vie (ouverture, verrou,
   déconnexions) issus du store syslog du cœur. Identité et IP fixées par le
   serveur, jamais par le client. Ce n'est ni un objet ni un agrégat. */
const SV_TRACE_TONE = {
  login: 'success',
  session_open: 'neutral', activity: 'neutral', reconnect_initiated: 'neutral',
  idle_warning: 'warning', max_lifespan_warning: 'warning', lock: 'warning', unlock: 'warning', policy_changed: 'warning',
  logout_initiated: 'danger', forced_logout: 'danger', forced_logout_server: 'danger',
  session_lost: 'danger',
};
function svTraceColor(event) {
  const fam = SV_TRACE_TONE[event] || 'neutral';
  if (fam === 'danger') return 'var(--danger,#e5484d)';
  if (fam === 'warning') return 'var(--warning,#d97706)';
  if (fam === 'success') return 'var(--success,#30a46c)';
  return 'var(--text-muted)';
}
// Résumé lisible du detail (raison d'un forced_logout, âge d'un login, etc.),
// affiché à côté de l'évènement quand il apporte de l'info.
function svTraceDetail(e) {
  const d = e && e.detail;
  if (!d || typeof d !== 'object') return '';
  const parts = [];
  const apps = d.clients || d.apps;           // login: clients ; forced_logout_server: apps
  if (Array.isArray(apps) && apps.length) parts.push(apps.join(', '));
  if (d.reason) parts.push(SV_REASON_LABELS[d.reason] || d.reason);
  if (d.ageSecs != null) parts.push('session de ' + d.ageSecs + ' s');
  if (d.maxRemainingSecs != null) parts.push(d.maxRemainingSecs + ' s avant la borne absolue');
  if (d.tunnels_closed != null) parts.push(d.tunnels_closed + ' session(s) distante(s) fermée(s)');
  if (d.tunnel != null) parts.push('session distante ' + String(d.tunnel).slice(0, 8));
  if (d.status != null) parts.push('erreur HTTP ' + d.status);
  if (d.realms != null && !(Array.isArray(apps) && apps.length)) parts.push(d.realms + ' application(s)');
  return parts.join(' · ');
}
// Libellés lisibles (pas de jargon technique) pour l'évènement et son motif.
const SV_TRACE_LABELS = {
  login: 'Connexion',
  session_open: 'Onglet ouvert',
  activity: 'Activité',
  idle_warning: "Avertissement d'inactivité affiché",
  max_lifespan_warning: 'Avertissement — durée maximale de session proche',
  reconnect_initiated: 'Reconnexion demandée',
  unlock: 'Reprise (verrou levé)',
  forced_logout: 'Déconnexion',
  forced_logout_server: 'Accès coupés (session + sessions distantes)',
  logout_initiated: 'Départ vers la déconnexion',
  logout_completed: 'Déconnexion terminée',
};
const SV_REASON_LABELS = {
  idle_timeout: 'inactivité',
  session_ended: 'fermée depuis un autre onglet ou ailleurs',
  max_lifespan: 'durée maximale de session atteinte',
  session_lost: 'session perdue',
  user_logout: 'déconnexion volontaire',
  user_reconnect: 'reconnexion demandée (durée maximale proche)',
  unspecified: 'motif inconnu',
};
function svTraceLabel(event) {
  return SV_TRACE_LABELS[event] || event || '—';
}

function TraceTile({ tick }) {
  // Timeline PAR UTILISATEUR : filtre server-side deja supporte par api-v2
  // (GET /api/logs?category=session&username=). Reutilise pour verifier la
  // mecanique d'une session precise (ex: cascade multi-onglets idle_timeout ->
  // session_ended) sans devoir eplucher 200 lignes tous utilisateurs melanges.
  const [userFilter, setUserFilter] = React.useState('');
  const [userInput, setUserInput] = React.useState('');
  React.useEffect(() => {
    const h = setTimeout(() => setUserFilter(userInput.trim()), 300);
    return () => clearTimeout(h);
  }, [userInput]);
  const path = '/api/logs?category=session&limit=200'
    + (userFilter ? '&username=' + encodeURIComponent(userFilter) : '');
  const { data, err, loading } = useApi(path, tick);
  const entries = (data && data.data && data.data.entries) || [];
  return (
    <Tile icon="scroll-text" title="Trace de session" tag="OK"
      desc="Évènements de cycle de vie des sessions (ouverture, activité, verrou, déconnexions) lus comme des lignes de log (category=session) depuis le store syslog du cœur. L'identité et l'IP sont fixées par le serveur, jamais par le client.">
      <div style={{ marginBottom: 10 }}>
        <input value={userInput} onChange={e => setUserInput(e.target.value)}
          placeholder="Filtrer par utilisateur (login)…"
          style={{ padding: '6px 10px', borderRadius: 6, border: '1px solid var(--border-default)',
                   background: 'var(--surface-app)', color: 'var(--text-strong)', fontSize: 13, width: 260 }} />
      </div>
      {loading && !data && <Loading />}
      {err && <TileError err={err} />}
      {data && (
        entries.length === 0 ? (
          <div style={{ ...sv.faint, padding: '4px 0' }}>Aucun évènement de session tracé.</div>
        ) : (
          <table style={sv.table}>
            <thead><tr>
              <th style={sv.th}>Heure</th>
              <th style={sv.th}>Évènement</th>
              <th style={sv.th}>Utilisateur</th>
              <th style={sv.th}>Provenance</th>
              <th style={sv.th}>IP</th>
              <th style={sv.th}>Session</th>
            </tr></thead>
            <tbody>
              {entries.map((e, i) => (
                <tr key={i}>
                  <td style={sv.td}><span style={{ ...sv.faint, fontFamily: 'var(--font-mono)', whiteSpace: 'nowrap' }}>{svFmtWhen(e.timestamp)}</span></td>
                  <td style={sv.td}>
                    <span style={{ fontWeight: 600, color: svTraceColor(e.event) }}>{svTraceLabel(e.event)}</span>
                    {svTraceDetail(e) && <span style={{ ...sv.faint, marginLeft: 6, fontSize: 11 }}>· {svTraceDetail(e)}</span>}
                  </td>
                  <td style={sv.td}>{e.username || '—'}</td>
                  <td style={sv.td}><span style={sv.faint}>{e.provenance || '—'}</span></td>
                  <td style={sv.td}><span style={{ ...sv.faint, fontFamily: 'var(--font-mono)' }}>{e.ip || '—'}</span></td>
                  <td style={sv.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}>{e.sessionId ? String(e.sessionId).slice(0, 8) : '—'}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        )
      )}
    </Tile>
  );
}

/* ===== B : HAProxy runtime (agent natif coeur, socket Runtime) ===== */
function HaproxyTile({ tick }) {
  const { Badge } = window.PortalAdminDesignSystem_d1545d;
  const { data, err, loading } = useApi('/api/applications/haproxy/api/runtime', tick);
  const d = (data && data.data) || {};
  const info = d.info || {};
  const backends = d.backends || [];
  // Agregation par backend : somme des sessions courantes (scur) + pire statut serveur.
  const sumScur = (be) => (be.servers || []).reduce((a, s) => a + (parseInt(s.scur, 10) || 0), 0);
  const sumQcur = (be) => (be.servers || []).reduce((a, s) => a + (parseInt(s.qcur, 10) || 0), 0);
  const downCount = (be) => (be.servers || []).filter(s => /down/i.test(s.status || '')).length;
  // N'afficher que les backends actifs ou degrades (eviter 25 lignes a 0).
  const shown = backends.filter(be => sumScur(be) > 0 || sumQcur(be) > 0 || /down/i.test(be.status || '') || downCount(be) > 0);
  return (
    <Tile icon="network" title="HAProxy runtime" tag="OK"
      desc="Coeur du scenario charge : sessions courantes (scur) et file (qcur) par backend, statut UP/DOWN. Socket Runtime de l'agent natif (spec §B). Les stick-tables rate-limit (§B) ne sont pas encore exposees.">
      {loading && !data && <Loading />}
      {err && <TileError err={err} />}
      {data && (
        <React.Fragment>
          {info.version && <div style={{ ...sv.faint, marginBottom: 10 }}>HAProxy {info.version} · uptime {info.uptime} · {info.nbthread} threads · pid {info.pid}</div>}
          <table style={sv.table}>
            <thead><tr>
              <th style={sv.th}>Backend</th><th style={sv.th}>Statut</th>
              <th style={sv.th}>Sessions (scur)</th><th style={sv.th}>File (qcur)</th><th style={sv.th}>Serveurs DOWN</th>
            </tr></thead>
            <tbody>
              {(shown.length ? shown : backends.slice(0, 0)).map((be, i) => {
                const down = downCount(be);
                const beDown = /down/i.test(be.status || '');
                return (
                  <tr key={(be.name || '') + i}>
                    <td style={sv.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 12 }}>{be.name}</span></td>
                    <td style={sv.td}><Badge tone={beDown ? 'danger' : 'success'}>{be.status || '?'}</Badge></td>
                    <td style={sv.td}>{sumScur(be)}</td>
                    <td style={sv.td}>{sumQcur(be) ? <span style={{ color: 'var(--warning,#e6a23c)', fontWeight: 600 }}>{sumQcur(be)}</span> : 0}</td>
                    <td style={sv.td}>{down ? <span style={{ color: 'var(--danger,#e5484d)', fontWeight: 600 }}>{down} / {(be.servers || []).length}</span> : <span style={sv.faint}>0 / {(be.servers || []).length}</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div style={{ ...sv.faint, marginTop: 8 }}>{backends.length} backend(s) au total · {shown.length} actif(s)/degrade(s) affiche(s) (les backends a 0 session et tous UP sont masques).</div>
        </React.Fragment>
      )}
    </Tile>
  );
}

/* Tuile Logs agrégés RETIRÉE : redondante avec la page "Logs" (LogsViewer),
   qui offre le détail (hôtes -> fichiers -> tail) sur le même objet /api/logs. */

/* ===== F : Zones aveugles charge — [AJOUTER] =====
   La sonde live `host/runtime` NEUTRALISEE : pas de cible dans le contrat objet
   (endpoint host-runtime a definir, cf. /api/vms/{host}/agent/*). On garde le
   catalogue descriptif des metriques a ajouter, sans appel reseau. */
function BlindSpotsTile({ tick }) {
  const { Banner } = window.PortalAdminDesignSystem_d1545d;
  const { data, err, loading } = useApi('/api/vms/guacamole/agent/guacd/runtime', tick);
  const d = (data && data.data) || {};
  const g = d.guacd, j = d.jvm, ct = d.conntrack, ep = d.ephemeralPorts;
  const gauge = (label, cur, max, fmt) => {
    const pct = (max && cur != null) ? Math.max(0, Math.min(100, cur / max * 100)) : null;
    const col = pct == null ? 'var(--border-strong)' : pct >= 85 ? '#e5484d' : pct >= 60 ? '#f5a623' : 'var(--success,#30a46c)';
    return (
      <div style={{ margin: '7px 0' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: 'var(--text-muted)' }}>
          <span>{label}</span><span>{cur == null ? '—' : (fmt ? fmt(cur) : cur)}{max ? ' / ' + (fmt ? fmt(max) : max) : ''}{pct != null ? ' · ' + Math.round(pct) + '%' : ''}</span>
        </div>
        <div style={{ height: 6, borderRadius: 999, background: 'var(--surface-sunken)', marginTop: 3 }}><div style={{ height: '100%', borderRadius: 999, width: (pct || 0) + '%', background: col }} /></div>
      </div>
    );
  };
  const gib = (b) => (b != null ? (b / 1e9).toFixed(1) + ' Go' : '—');
  return (
    <Tile icon="search" title="Zones aveugles (charge)" tag={err ? 'ERR' : 'OK'}
      desc="Plafonds réels sous charge de la VM guacamole (sonde runtime hôte via l'agent) : guacd, JVM (heap/GC via jstat), PostgreSQL.">
      {loading && !data && <Loading />}
      {err && <TileError err={err} />}
      {data && (<React.Fragment>
        <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-muted)', margin: '2px 0' }}>guacd</div>
        {gauge('Descripteurs (fd / nofile)', g && g.fdOpen, g && g.fdMax)}
        <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>Process enfants (≈ connexions actives) : {g ? g.children : '—'}</div>
        {gauge('nf_conntrack', ct && ct.count, ct && ct.max)}
        {gauge('Ports éphémères', ep && ep.inUse, ep && ep.total)}
        <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-muted)', margin: '10px 0 2px' }}>guacamole-web (JVM)</div>
        {gauge('Heap (utilisé / capacité)', j && j.heapUsedBytes, j && j.heapCapacityBytes, gib)}
        <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>Threads : <strong>{j ? j.threads : '—'}</strong> · RSS : <strong>{gib(j && j.rssBytes)}</strong></div>
        <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>GC : young <strong>{j && j.youngGc != null ? j.youngGc : '—'}</strong> ({j && j.youngGcTimeS != null ? j.youngGcTimeS + ' s' : '—'}) · full <strong>{j && j.fullGc != null ? j.fullGc : '—'}</strong> ({j && j.fullGcTimeS != null ? j.fullGcTimeS + ' s' : '—'})</div>
        {(() => { const pg = d.postgres; return (
          <React.Fragment>
            <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-muted)', margin: '10px 0 2px' }}>PostgreSQL (guacamole)</div>
            {gauge('Connexions / max', pg && pg.connections, pg && pg.max)}
            <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>Actives : <strong>{pg ? pg.active : '—'}</strong> · en attente de lock : <strong>{pg ? pg.waitingLocks : '—'}</strong></div>
          </React.Fragment>
        ); })()}
      </React.Fragment>)}
    </Tile>
  );
}

/* ===== H : Auth Keycloak rafale — [EXT] (hors API agent) ===== */
function AuthTile() {
  return (
    <Tile icon="key-round" title="Auth Keycloak (rafale)" tag="EXT"
      desc="Une rafale de code-flows OIDC stresse Keycloak (externe). Latence token/auth surveillee cote Grafana/Keycloak, hors de cette page. Indicateur indirect possible : temps de redirection OIDC derivable des logs HAProxy.">
      <div style={sv.faint}>Hors du namespace <code style={sv.code}>/api/agent</code> — voir Grafana.</div>
    </Tile>
  );
}

const TAGS = {
  OK: { label: 'disponible', c: 'var(--success,#30a46c)', b: 'rgba(48,163,108,0.4)', bg: 'rgba(48,163,108,0.10)' },
  CODER: { label: 'a coder', c: 'var(--warning,#e6a23c)', b: 'rgba(230,162,60,0.4)', bg: 'rgba(230,162,60,0.10)' },
  AJOUTER: { label: 'a ajouter', c: 'var(--accent,#3b82f6)', b: 'rgba(59,130,246,0.4)', bg: 'rgba(59,130,246,0.10)' },
  EXT: { label: 'externe', c: 'var(--text-muted)', b: 'var(--border-default)', bg: 'var(--surface-sunken)' },
};

const sv = {
  code: { fontFamily: 'var(--font-mono)', fontSize: 11.5, background: 'var(--surface-sunken)', padding: '1px 5px', borderRadius: 4 },
  tile: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '18px 20px', marginBottom: 16, boxShadow: 'var(--shadow-sm)' },
  tileHead: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 4 },
  tileTitle: { display: 'inline-flex', alignItems: 'center', gap: 9, fontSize: 15, fontWeight: 600, color: 'var(--text-strong)' },
  tag: { fontSize: 11, fontWeight: 600, padding: '2px 9px', borderRadius: 999, border: '1px solid' },
  tileDesc: { fontSize: 12.5, color: 'var(--text-muted)', marginBottom: 12, maxWidth: 820, lineHeight: 1.5 },
  subTitle: { fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', marginBottom: 8 },
  table: { width: '100%', borderCollapse: 'collapse', marginTop: 4 },
  th: { textAlign: 'left', padding: '7px 10px', fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)' },
  td: { padding: '7px 10px', borderBottom: '1px solid var(--border-subtle)', fontSize: 12.5, verticalAlign: 'middle' },
  faint: { fontSize: 11.5, color: 'var(--text-faint)' },
  bigN: { fontSize: 24, fontWeight: 700, color: 'var(--text-strong)', lineHeight: 1 },
  barWrap: { width: 90, height: 6, borderRadius: 3, background: 'var(--surface-sunken)', overflow: 'hidden', marginBottom: 3 },
  barFill: { height: '100%', borderRadius: 3 },
  json: { fontFamily: 'var(--font-mono)', fontSize: 11, background: 'var(--surface-sunken)', padding: 10, borderRadius: 8, overflowX: 'auto', maxHeight: 280, color: 'var(--text-body)' },
  ul: { margin: '4px 0', paddingLeft: 18, fontSize: 12.5, color: 'var(--text-body)', lineHeight: 1.7 },
};

window.SurveillancePage = SurveillancePage;
