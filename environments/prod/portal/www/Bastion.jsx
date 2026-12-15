/* Bastion éphémère — emplacements (containers dédiés). Données RÉELLES via le
   broker bastion (credentials-api routes/bastion.py -> broker sur la VM .86) :
   - admin (props.admin) : GET bastion/sessions (liste), GET bastion/targets
     (suggestions URL), POST bastion/assign (instancier), DELETE
     bastion/sessions/<container> (détruire). Slot occupé = container running.
   - utilisateur : GET bastion/mine (session accordée) -> POST bastion/launch (paramless). */

const bIcon = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;

// Sparkline SVG (aire + ligne), échelle dynamique. data = série de nombres.
function Sparkline({ data, color }) {
  if (!data || data.length < 2) {
    return <div style={{ height: 30, display: 'flex', alignItems: 'center', color: 'var(--text-faint)', fontSize: 11 }}>collecte des échantillons…</div>;
  }
  const w = 160, h = 30, mx = Math.max.apply(null, data.concat([1]));
  const x = i => (i / (data.length - 1) * w).toFixed(1);
  const y = v => (h - (v / mx) * h).toFixed(1);
  const line = data.map((v, i) => x(i) + ',' + y(v)).join(' ');
  const area = '0,' + h + ' ' + line + ' ' + w + ',' + h;
  return (
    <svg width="100%" height={h} viewBox={'0 0 ' + w + ' ' + h} preserveAspectRatio="none" style={{ display: 'block' }}>
      <polyline points={area} style={{ fill: color, fillOpacity: 0.13, stroke: 'none' }} />
      <polyline points={line} style={{ fill: 'none', stroke: color, strokeWidth: 1.5 }} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function Metric({ label, color, cur, a1, a10, samples, unit }) {
  return (
    <div style={bs.metric}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
        <span style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-faint)' }}>{label}</span>
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 15, fontWeight: 700, color: color }}>{cur != null && cur !== '' ? cur + unit : '—'}</span>
      </div>
      <Sparkline data={samples} color={color} />
      <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 4 }}>moy 1 min <strong style={{ color: 'var(--text-strong)' }}>{a1 != null ? a1 + unit : '—'}</strong> · 10 min <strong style={{ color: 'var(--text-strong)' }}>{a10 != null ? a10 + unit : '—'}</strong></div>
    </div>
  );
}

function ActiveSlot({ s, onDestroy }) {
  const { Button, StatusDot } = window.PortalAdminDesignSystem_d1545d;
  const running = (s.status || '').toLowerCase() === 'running';
  const cpuColor = (parseFloat(s.cpu) >= 80 ? 'var(--danger)' : parseFloat(s.cpu) >= 40 ? 'var(--warning)' : 'var(--accent)');
  const Row = ({ k, children }) => (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13, marginTop: 7 }}>
      <span style={{ color: 'var(--text-muted)' }}>{k} :</span>{children}
    </div>
  );
  return (
    <div style={bs.slotActive}>
      <div style={{ fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--text-strong)', fontSize: 14, marginBottom: 4 }}>{s.id}</div>
      <Row k="Utilisateur"><span style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{s.user || '—'}</span></Row>
      <Row k="Statut"><span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}><StatusDot status={running ? 'success' : 'warning'} ring /><span style={{ fontWeight: 600, color: running ? 'var(--success-text)' : 'var(--warning-text)' }}>{s.status}</span></span></Row>
      <Row k="Port"><span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: 'var(--text-strong)' }}>{s.port}</span></Row>
      <Row k="Hôte"><span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-muted)' }}>{s.host || '—'}</span></Row>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 12 }}>
        <Metric label="CPU" color={cpuColor} cur={s.cpu} a1={s.cpuAvg1m} a10={s.cpuAvg10m} samples={s.cpuSamples} unit=" %" />
        <Metric label="Mémoire" color="var(--accent)" cur={s.memPct} a1={s.memAvg1m} a10={s.memAvg10m} samples={s.memSamples} unit=" %" />
        {s.mem && <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: -4, fontFamily: 'var(--font-mono)' }}>{s.mem}</div>}
      </div>
      <Button variant="danger" size="sm" icon={bIcon({ n: 'trash-2' })} onClick={onDestroy} style={{ marginTop: 16 }}>Détruire</Button>
    </div>
  );
}

function FreeSlot({ targets, onLaunch }) {
  const { Button, Input } = window.PortalAdminDesignSystem_d1545d;
  const [login, setLogin] = React.useState('');
  const [url, setUrl] = React.useState('');
  const [name, setName] = React.useState('');
  const [variant, setVariant] = React.useState('chromium');
  const [allowed, setAllowed] = React.useState('');
  const [userSugg, setUserSugg] = React.useState([]);
  const tnames = Object.keys(targets || {});
  // Domaines saisis (un par ligne ou séparés par virgule) -> tableau nettoyé.
  const allowedList = allowed.split(/[\n,]/).map(s => s.trim()).filter(Boolean);
  // Autocomplétion login : recherche-à-la-frappe (>= 2 car.) déléguée à Keycloak
  // (/api/users?q=, même source que la vue Packs). Debounce 200 ms.
  React.useEffect(() => {
    const q = (login || '').trim();
    if (q.length < 2) { setUserSugg([]); return; }
    let cancelled = false;
    const t = setTimeout(() => {
      window.PortalAPI.apiJson('/api/users?q=' + encodeURIComponent(q))
        .then(r => { if (!cancelled) setUserSugg((r.users || []).map(u => u.username || u).filter(Boolean)); })
        .catch(() => { if (!cancelled) setUserSugg([]); });
    }, 200);
    return () => { cancelled = true; clearTimeout(t); };
  }, [login]);
  return (
    <div style={bs.slotFree}>
      <div style={{ fontWeight: 600, color: 'var(--text-faint)', fontSize: 14, marginBottom: 14 }}>Emplacement libre</div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <Input placeholder="Utilisateur (login)" value={login} onChange={e => setLogin(e.target.value)} mono list="bastion-users" />
        <datalist id="bastion-users">{userSugg.map(u => <option key={u} value={u} />)}</datalist>
        <Input placeholder="URL (http://…)" value={url} onChange={e => setUrl(e.target.value)} mono />
        {tnames.length > 0 && (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
            {tnames.map(n => (
              <button key={n} type="button" onClick={() => setUrl(targets[n])} title={targets[n]}
                style={bs.chip}>{n}</button>
            ))}
          </div>
        )}
        <Input placeholder="Nom (optionnel)" value={name} onChange={e => setName(e.target.value)} />
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>Version du bastion</div>
          <div style={{ display: 'flex', gap: 6 }}>
            {/* Firefox masqué (image conservée côté backend, non proposée). Défaut = chromium. */}
            {[['chromium', 'Chromium (GPU-less)']].map(([v, lbl]) => (
              <button key={v} type="button" onClick={() => setVariant(v)}
                style={{ ...bs.chip, flex: 1, textAlign: 'center', fontWeight: variant === v ? 700 : 400,
                  borderColor: variant === v ? 'var(--accent)' : undefined,
                  color: variant === v ? 'var(--accent)' : undefined }}>{lbl}</button>
            ))}
          </div>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>
            Domaines autorisés (un par ligne — vide = navigation libre). Domaine nu =
            lui + tous ses sous-domaines. Pas de <code>*.</code> ni de schéma.
          </div>
          <textarea value={allowed} onChange={e => setAllowed(e.target.value)} rows={3}
            placeholder={'example.lan\nexample.com\nintranet.example.lan'}
            style={{ fontFamily: 'var(--font-mono, monospace)', fontSize: 13, padding: 8,
              borderRadius: 8, border: '1px solid var(--border-default)', background: 'var(--surface-card)',
              color: 'var(--text-strong)', resize: 'vertical' }} />
        </div>
        <Button variant="primary" size="sm" icon={bIcon({ n: 'play' })} onClick={() => onLaunch({ login, url, name, variant, allowedDomains: allowedList })} style={{ width: '100%', marginTop: 4 }}>Lancer l'instanciation</Button>
      </div>
    </div>
  );
}

function Bastion(props) {
  const { Button, Banner, Input } = window.PortalAdminDesignSystem_d1545d;
  const admin = !!(props && props.admin);
  const correspondant = !!(props && props.correspondant);
  // Admin ou capacité bastion.manage : seuls autorisés à saisir URL de départ et
  // liste blanche au lancement (enforcement serveur, ceci n'est que l'affichage).
  const pdata = (props && props.data) || {};
  const privilegie = window.PortalRoles.can(pdata, 'bastion.manage');
  const [selfUrl, setSelfUrl] = React.useState('');
  const [selfDomains, setSelfDomains] = React.useState('');

  const [sessions, setSessions] = React.useState([]);
  const [maxSlots, setMaxSlots] = React.useState(null);
  const [targets, setTargets] = React.useState({});
  const [mine, setMine] = React.useState(null);
  const [self, setSelf] = React.useState(null);   // self-service : {enabled, mine, mine_alive, total}
  const [selfBusy, setSelfBusy] = React.useState(false);
  const [loading, setLoading] = React.useState(true);
  const [err, setErr] = React.useState(null);
  // Signets (URL cibles ad-hoc) créés dynamiquement par l'admin.
  const [sigName, setSigName] = React.useState('');
  const [sigUrl, setSigUrl] = React.useState('');
  // Mémoire du nœud bastion-guac (.90, où s'exécutent les navigateurs confinés) :
  // /api/vms agrège les agents (cf ConfigConsole.jsx, onglet Infrastructure).
  // Indicateur admin seulement — distinct de "Charge bastions" (moyenne des
  // conteneurs actifs), utile pour juger de la marge avant d'en instancier un de plus.
  const [nodeMem, setNodeMem] = React.useState(null);   // {usedPct, totalBytes} | null

  const load = React.useCallback(() => {
    setLoading(true); setErr(null);
    if (admin) {
      Promise.all([
        window.PortalAPI.apiJson('/api/applications/bastion/sessions'),
        window.PortalAPI.apiJson('/api/applications/bastion/targets').catch(() => ({})),
        window.PortalAPI.apiJson('/api/vms').catch(() => null),
      ]).then(([s, t, vms]) => {
        const sessArr = Array.isArray(s) ? s : (s && Array.isArray(s.sessions) ? s.sessions : []);
        const m = (s && typeof s.max === 'number') ? s.max : null;
        setSessions(sessArr); setMaxSlots(m); setTargets(t || {}); setLoading(false);
        const agents = (vms && vms.data && vms.data.agents) || (vms && vms.agents) || null;
        const node = agents && agents['bastion-guac'];
        const mem = node && node.metrics;
        setNodeMem(mem && mem.memUsedPct != null ? { usedPct: mem.memUsedPct, totalBytes: mem.memTotalBytes } : null);
      })
        .catch(e => { setErr(e); setLoading(false); });
    } else if (correspondant) {
      window.PortalAPI.apiJson('/api/applications/bastion/self-sessions')
        .then(s => { setSessions(Array.isArray(s) ? s : []); setLoading(false); })
        .catch(e => { setErr(e); setLoading(false); });
    } else {
      Promise.all([
        window.PortalAPI.apiJson('/api/applications/bastion/mine'),
        window.PortalAPI.apiJson('/api/applications/bastion/self-stats').catch(() => ({ enabled: false })),
      ]).then(([m, s]) => { setMine(m); setSelf(s || { enabled: false }); setLoading(false); })
        .catch(e => { setErr(e); setLoading(false); });
    }
  }, [admin, correspondant]);
  React.useEffect(() => { load(); }, [load]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const destroy = (cname) => {
    if (!confirm('Détruire la session « ' + cname + ' » ?')) return;
    window.PortalAPI.api('/api/applications/bastion/sessions/' + cname, { method: 'DELETE' })
      .then(window.PortalRoles.read)
      .then(({ ok, status, body }) => { if (ok) load(); else alert(window.PortalRoles.errorText(body, status, 'Échec de la suppression.')); })
      .catch(() => alert('Échec de la suppression'));
  };
  const instantiate = (form) => {
    if (!form.login || !form.url) { alert('Utilisateur et URL requis'); return; }
    window.PortalAPI.api('/api/applications/bastion/assign', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user: form.login, url: form.url, name: form.name, variant: form.variant || 'chromium', allowedDomains: form.allowedDomains || [] }),
    }).then(r => r.ok ? load() : r.json().then(d => alert(d.error || 'Instanciation impossible')).catch(() => alert('Instanciation impossible')))
      .catch(() => alert('Instanciation impossible'));
  };
  // Onglet ouvert TOUT DE SUITE, dans le geste du clic (sinon le popup-blocker
  // le bloque silencieusement — window.open() differe hors du geste utilisateur
  // n'est fiable dans AUCUN navigateur). Pas de noopener : avec noopener,
  // window.open() renvoie TOUJOURS null (aucune reference vers une fenetre sans
  // opener), donc l'onglet ouvert ici ne pourrait jamais etre navigue vers
  // l'URL reelle une fois la reponse arrivee — meme piege que AppsHome.jsx
  // (cf. commit 1c8e45bc), corrige ici a l'identique. Nom de cible STABLE
  // 'navigateur_confine' : un seul navigateur confine par utilisateur (assigne
  // OU self-service, jamais les deux a la fois) — cliquer depuis cet ecran ou
  // depuis la tuile du portail cible le MEME onglet.
  const launchMine = () => {
    if (!mine || !mine.assigned) return;
    const onglet = window.open('', 'navigateur_confine');
    // Route paramless : le launch resout l'affectation de l'appelant dans le store
    // credentials-api (plus de connection_id, plus de base Guac). Anti-IDOR cote API.
    window.PortalAPI.api('/api/applications/bastion/launch', { method: 'POST' })
      .then(r => r.json())
      .then(d => {
        if (d.url) { if (onglet) onglet.location = d.url; else window.open(d.url, 'navigateur_confine'); }
        else { if (onglet) onglet.close(); alert(d.error || 'Lancement impossible'); }
      })
      .catch(() => { if (onglet) onglet.close(); alert('Lancement impossible'); });
  };
  // SELF-SERVICE : je crée/relance MON navigateur (idempotent, un par user). Même
  // logique que launchMine (ouvre l'URL renvoyée), mais la route crée le conteneur
  // à la demande si besoin. « full » -> capacité atteinte (message clair).
  const selfLaunch = () => {
    setSelfBusy(true);
    const onglet = window.open('', 'navigateur_confine');
    const domaines = selfDomains.split(/[\n,]/).map(x => x.trim()).filter(Boolean);
    const body = {};
    if (privilegie && selfUrl.trim()) body.url = selfUrl.trim();
    if (privilegie && domaines.length) body.allowedDomains = domaines;
    window.PortalAPI.api('/api/applications/bastion/self-launch', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    })
      .then(r => r.json().catch(() => ({})).then(d => ({ ok: r.ok, d })))
      .then(({ ok, d }) => {
        setSelfBusy(false);
        if (ok && d.url) {
          if (onglet) onglet.location = d.url; else window.open(d.url, 'navigateur_confine');
          load();
        } else {
          if (onglet) onglet.close();
          if (d && d.full) alert('Capacité maximale atteinte, réessayez dans un instant.');
          else alert((d && d.error) || 'Lancement impossible');
        }
      })
      .catch(() => { setSelfBusy(false); if (onglet) onglet.close(); alert('Lancement impossible'); });
  };
  const selfClose = () => {
    if (!confirm('Fermer le navigateur confiné ?')) return;
    setSelfBusy(true);
    window.PortalAPI.api('/api/applications/bastion/self-close', { method: 'POST' })
      .then(() => { setSelfBusy(false); load(); })
      .catch(() => { setSelfBusy(false); alert('Fermeture impossible'); });
  };
  // Signets dynamiques : l'agent .86 possède targets.json. La réponse renvoie la
  // map de signets à jour -> setTargets directement (pas de reload complet).
  const addSignet = () => {
    if (!sigName || !sigUrl) { alert('Nom et URL du signet requis'); return; }
    window.PortalAPI.api('/api/applications/bastion/targets',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: sigName, url: sigUrl }) })
      .then(r => r.json())
      .then(d => { if (d && d.error) alert(d.error); else { setTargets(d || {}); setSigName(''); setSigUrl(''); } })
      .catch(() => alert('Création du signet impossible'));
  };
  const delSignet = (name) => {
    if (!confirm('Supprimer le signet « ' + name + ' » ?')) return;
    window.PortalAPI.api('/api/applications/bastion/targets/' + encodeURIComponent(name), { method: 'DELETE' })
      .then(r => r.json())
      .then(d => { if (d && d.error) alert(d.error); else setTargets(d || {}); })
      .catch(() => alert('Suppression impossible'));
  };

  const errBanner = err != null && !loading ? (
    <Banner tone="danger" title="Navigateur indisponible">
      {err === 503 ? "Le broker bastion n’est pas configuré côté serveur."
        : err === 403 ? "Accès réservé aux administrateurs."
        : "Lecture impossible (HTTP " + String(err) + ")."}
    </Banner>
  ) : null;

  /* ---- Vue correspondant : navigateurs confines self-service, en lecture +
     destruction. Jamais les affectations admin-provisionnees (ecran admin
     separe) -- l'API elle-meme filtre et refuse cote serveur, ceci n'est que
     l'affichage correspondant. ---- */
  if (correspondant) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
        {window.PageHeader({
          title: 'Navigateurs confinés',
          actions: (
            <React.Fragment>
              <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>Sessions actives : <strong style={{ color: 'var(--text-strong)' }}>{sessions.length}</strong></span>
              <Button variant="primary" size="sm" icon={bIcon({ n: 'rotate-cw' })} onClick={load}>Rafraîchir</Button>
            </React.Fragment>
          ),
        })}
        <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
          <p style={bs.intro}>Navigateurs confinés self-service actuellement ouverts (un par utilisateur). Fermeture possible depuis ici.</p>
          {errBanner}
          {loading && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement des sessions…</div>}
          {!loading && !err && sessions.length === 0 && (
            <div style={bs.empty}>{bIcon({ n: 'monitor-off' })} <span>Aucun navigateur confiné ouvert actuellement.</span></div>
          )}
          {!loading && !err && sessions.length > 0 && (
            <div style={bs.grid}>
              {sessions.map(sess => <ActiveSlot key={sess.container} s={{ ...sess, id: sess.container }} onDestroy={() => destroy(sess.container)} />)}
            </div>
          )}
        </div>
      </div>
    );
  }

  /* ---- Vue admin : emplacements ---- */
  if (admin) {
    const used = sessions.length;
    const freeCount = (maxSlots == null) ? 0 : Math.max(0, maxSlots - used);
    // Charge cumulée des bastions sur l'hôte (équilibrage). CPU = somme des % ;
    // mémoire = somme des % conteneur.
    const totCpu = sessions.reduce((a, s) => a + (parseFloat(s.cpu) || 0), 0);
    const totMem = sessions.reduce((a, s) => a + (parseFloat(s.memPct) || 0), 0);
    const hasStats = sessions.some(s => s.cpu != null && s.cpu !== '');
    return (
      <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
        {window.PageHeader({
          title: 'Navigateur confiné',
          actions: (
            <React.Fragment>
              <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>Sessions : <strong style={{ color: 'var(--text-strong)' }}>{used}/{maxSlots == null ? '…' : maxSlots}</strong></span>
              {hasStats && <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>Charge bastions : <strong style={{ color: 'var(--text-strong)' }}>CPU {totCpu.toFixed(0)} %</strong> · <strong style={{ color: 'var(--text-strong)' }}>Mém {totMem.toFixed(0)} %</strong></span>}
              {nodeMem && (() => {
                const remainPct = Math.max(0, 100 - nodeMem.usedPct);
                const remainGo = nodeMem.totalBytes ? (nodeMem.totalBytes * (remainPct / 100) / 1073741824).toFixed(1) : null;
                const low = remainPct < 15;
                return (
                  <span style={{ fontSize: 13, color: low ? 'var(--danger-text, #e5484d)' : 'var(--text-muted)' }} title="Mémoire disponible sur le nœud bastion-guac (.90), où s'exécutent les navigateurs confinés">
                    Mémoire nœud restante : <strong>{remainPct.toFixed(0)} %</strong>{remainGo ? ' (' + remainGo + ' Go)' : ''}
                  </span>
                );
              })()}
              <Button variant="primary" size="sm" icon={bIcon({ n: 'rotate-cw' })} onClick={load}>Rafraîchir</Button>
            </React.Fragment>
          ),
        })}
        <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
          <p style={bs.intro}>Emplacements de navigateurs sécurisés. Chaque emplacement actif est un navigateur dédié accordé à un utilisateur. Les emplacements libres permettent d'en instancier un nouveau. Réservé aux admins.</p>

          {/* Signets : URL cibles ad-hoc, créées DYNAMIQUEMENT (pas d'inventaire :
              non connues a priori). Réutilisables comme suggestions à l'instanciation. */}
          <div style={bs.signets}>
            <div style={{ fontWeight: 600, color: 'var(--text-strong)', fontSize: 14, marginBottom: 10 }}>Signets (URL cibles)</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 12 }}>
              {Object.keys(targets).length === 0 && <span style={{ color: 'var(--text-faint)', fontSize: 13 }}>Aucun signet — créez-en un ci-dessous.</span>}
              {Object.keys(targets).map(n => (
                <span key={n} style={bs.signetChip}>
                  <strong style={{ color: 'var(--text-strong)' }}>{n}</strong>
                  <span style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)', fontSize: 11 }}>{targets[n]}</span>
                  <span onClick={() => delSignet(n)} title="Supprimer" style={{ cursor: 'pointer', fontWeight: 700, opacity: 0.6 }}>×</span>
                </span>
              ))}
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <div style={{ width: 180 }}><Input placeholder="Nom (ex. GLPI)" value={sigName} onChange={e => setSigName(e.target.value)} /></div>
              <div style={{ flex: 1 }}><Input mono placeholder="https://… (URL cible)" value={sigUrl} onChange={e => setSigUrl(e.target.value)} /></div>
              <Button variant="secondary" size="sm" icon={bIcon({ n: 'plus' })} onClick={addSignet}>Ajouter</Button>
            </div>
          </div>

          {errBanner}
          {loading && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement des sessions…</div>}
          {!loading && !err && (
            <div style={bs.grid}>
              {sessions.map(sess => <ActiveSlot key={sess.container} s={{ ...sess, id: sess.container }} onDestroy={() => destroy(sess.container)} />)}
              {Array.from({ length: freeCount }).map((_, i) => <FreeSlot key={'free' + i} targets={targets} onLaunch={instantiate} />)}
            </div>
          )}
        </div>
      </div>
    );
  }

  /* ---- Vue utilisateur : ma session ---- */
  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({
        title: 'Navigateur confiné',
        actions: <Button variant="secondary" size="sm" icon={bIcon({ n: 'rotate-cw' })} onClick={load}>Rafraîchir</Button>,
      })}
      <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
        {errBanner}
        {loading && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement…</div>}
        {!loading && !err && (
          mine && mine.assigned ? (
            <div style={bs.grid}>
              <div style={bs.sessionCard}>
                <div style={{ fontWeight: 700, color: 'var(--text-strong)', fontSize: 14 }}>{mine.name}</div>
                <Button variant="primary" size="sm" icon={bIcon({ n: 'external-link' })} style={{ marginTop: 14 }} onClick={launchMine}>Lancer la session</Button>
              </div>
            </div>
          ) : (self && self.enabled) ? (
            /* SELF-SERVICE : la personne crée/ouvre SON navigateur (un seul par user). */
            <div style={bs.grid}>
              <div style={bs.sessionCard}>
                <div style={{ fontWeight: 700, color: 'var(--text-strong)', fontSize: 14 }}>Navigateur confiné</div>
                <p style={{ fontSize: 12.5, color: 'var(--text-muted)', margin: '8px 0 0', lineHeight: 1.5 }}>
                  {self.mine_alive
                    ? 'Le navigateur est ouvert. Réouverture dans un onglet ou fermeture possibles.'
                    : 'Ouvre un navigateur isolé sur le site interne. Il se ferme automatiquement après inactivité.'}
                </p>
                {privilegie && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 14 }}>
                    <Input placeholder="URL de départ (http://…)" value={selfUrl} onChange={e => setSelfUrl(e.target.value)} mono />
                    <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>
                      Domaines autorisés (un par ligne). Limités à <code>*.example.com</code> et <code>*.example.lan</code>.
                      Vide = liste par défaut. Une liste saisie remplace le navigateur déjà ouvert.
                    </div>
                    <textarea value={selfDomains} onChange={e => setSelfDomains(e.target.value)} rows={3}
                      placeholder={'*.example.com\n*.example.lan'}
                      style={{ fontFamily: 'var(--font-mono, monospace)', fontSize: 13, padding: 8,
                        borderRadius: 8, border: '1px solid var(--border-default)', background: 'var(--surface-card)',
                        color: 'var(--text-strong)', resize: 'vertical' }} />
                  </div>
                )}
                <div style={{ display: 'flex', gap: 8, marginTop: 14 }}>
                  <Button variant="primary" size="sm" icon={bIcon({ n: 'external-link' })} onClick={selfLaunch} disabled={selfBusy}>
                    {selfBusy ? 'Ouverture…' : (self.mine_alive ? 'Ouvrir mon navigateur' : 'Créer mon navigateur')}
                  </Button>
                  {self.mine_alive && (
                    <Button variant="secondary" size="sm" icon={bIcon({ n: 'x' })} onClick={selfClose} disabled={selfBusy}>Fermer</Button>
                  )}
                </div>
              </div>
            </div>
          ) : (
            <div style={bs.empty}>{bIcon({ n: 'monitor-off' })} <span>Aucune session accordée pour le moment.</span></div>
          )
        )}
      </div>
    </div>
  );
}

const bs = {
  intro: { fontSize: 13.5, color: 'var(--text-muted)', maxWidth: 1100, margin: '0 0 22px', lineHeight: 1.55 },
  grid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 16, alignItems: 'start', maxWidth: 1340 },
  slotActive: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: 18, boxShadow: 'var(--shadow-sm)' },
  slotFree: { background: 'var(--surface-card)', border: '1px dashed var(--border-strong)', borderRadius: 'var(--radius-lg)', padding: 18 },
  sessionCard: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: 18, boxShadow: 'var(--shadow-sm)' },
  empty: { display: 'flex', alignItems: 'center', gap: 10, padding: '20px 18px', background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', color: 'var(--text-muted)', fontSize: 14, maxWidth: 600 },
  chip: { fontSize: 12, fontFamily: 'var(--font-mono)', padding: '3px 9px', borderRadius: 999, cursor: 'pointer', background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', color: 'var(--text-body)' },
  signets: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: 16, boxShadow: 'var(--shadow-sm)', marginBottom: 18, maxWidth: 1100 },
  signetChip: { display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 12.5, padding: '4px 10px', borderRadius: 999, background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)' },
  metric: { background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', padding: '10px 12px' },
};

window.Bastion = Bastion;
