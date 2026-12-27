/* Configuration système — données RÉELLES (lecture seule) :
   - /api/applications/portail-ui/config -> domaine, groupes seed, applications publiées
   - /api/policy -> matrice d'accès (groupes par service)
   Pas de mock. VMs sans agent -> métriques nulles (supervision Grafana). */
function ConfigConsole(props) {
  const { Badge, Button, Tabs, Banner } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  // Libellés partagés entre la barre d'onglets et les checkboxes de contrôle
  // (onglet "Groupes & apps") : une seule liste à tenir à jour.
  const TAB_LABELS = {
    session: 'Session & SSO', security: 'Matrice d\'accès', access: 'Groupes & apps',
    display: 'Affichage', content: 'Contenus', links: 'Liens', infra: 'Infrastructure',
    containers: 'Conteneurs déployés',
  };

  // Onglets selon le rôle. Un ADMIN a toute la console ; hors admin, les
  // onglets réglés pour chacun des rôles de l'appelant (par défaut côté
  // serveur : Affichage, Infrastructure, Groupes & apps en lecture seule),
  // et seulement si l'appelant détient la capacité de l'onglet (TAB_CAPS).
  //
  // Double barrière, comme partout ailleurs dans ce fichier : le filtre
  // `Tabs items` ci-dessous (evite un ecran qui echoue au clic Enregistrer) ET
  // chaque endpoint refuse deja cote serveur independamment de cet ecran
  // (`_require_admin()` sur /api/policy/session, `_is_admin()` sur PUT
  // .../texts, capacité fleet.view sur /api/vms) — jamais l'UI seule.
  const _data = (props && props.data) || {};
  const isAdmin = !!_data.isAdmin;
  // Capacité que demande chaque onglet ouvert hors admin : un onglet coché pour
  // les correspondants n'est montré qu'au titulaire de sa capacité (un rôle à
  // périmètre n'a pas fleet.view : l'onglet Infrastructure lui échouerait).
  const TAB_CAPS = { display: 'presentation.write', access: 'policy.read', security: 'policy.read',
                     infra: 'fleet.view', containers: 'fleet.view' };
  // Onglets ouverts hors admin : GET /api/policy/role-tabs/{role} pour chacun
  // des rôles de l'appelant, union des réponses. Rien tant que les réponses ne
  // sont pas arrivées (aucun défaut côté front : le serveur seul le connaît).
  // Ce n'est qu'un filtre d'affichage, chaque endpoint garde son propre gate.
  const roleIds = (_data.portalRoles || []).map(r => r.id).join(',');
  const [permissions, setPermissions] = React.useState(null);
  const [retry, setRetry] = React.useState(0);
  const [refreshView, setRefreshView] = React.useState(0);
  const roleTabs = permissions?.roles === roleIds ? permissions.tabs : null;
  React.useEffect(() => {
    if (isAdmin || !roleIds) return;
    let current = true;
    setPermissions(null);
    Promise.all(roleIds.split(',').map(id =>
      window.PortalAPI.apiJson('/api/policy/role-tabs/' + encodeURIComponent(id))))
      .then(results => {
        if (current) setPermissions({ roles: roleIds, tabs: results.flatMap(r => r.tabs) });
      })
      .catch(() => { if (current) setPermissions({ roles: roleIds, tabs: [], error: true }); });
    return () => { current = false; };
  }, [isAdmin, roleIds, retry]);
  // Un onglet coché ne lève jamais la restriction d’administration de ces formulaires.
  const adminOnly = ['session', 'links', 'content'];
  const tabAutorise = (id) => isAdmin || (roleTabs && !adminOnly.includes(id) && roleTabs.indexOf(id) !== -1
    && (!TAB_CAPS[id] || window.PortalRoles.can(_data, TAB_CAPS[id])));

  // Admin : édition des onglets d'un rôle choisi dans le catalogue de
  // l'inventaire (portail-ui/config.roleCatalogue).
  const catalogue = _data.roleCatalogue || [];
  const [edRole, setEdRole] = React.useState('');
  const [edTabs, setEdTabs] = React.useState(null);
  const [allTabs, setAllTabs] = React.useState(null);
  const [edMeta, setEdMeta] = React.useState(null);
  const [edSaving, setEdSaving] = React.useState(false);
  const [edNotice, setEdNotice] = React.useState(null);
  React.useEffect(() => {
    if (!edRole && catalogue.length) setEdRole(catalogue[0].id);
  }, [edRole, catalogue.length]);
  React.useEffect(() => {
    if (!isAdmin || !edRole) return;
    let current = true;
    setEdTabs(null); setEdMeta(null); setEdNotice(null);
    window.PortalAPI.apiJson('/api/policy/role-tabs/' + encodeURIComponent(edRole))
      .then(r => {
        if (!current) return;
        setEdTabs(Array.isArray(r.tabs) ? r.tabs : []);
        if (Array.isArray(r.allTabs)) setAllTabs(r.allTabs);
        setEdMeta({ by: r.updatedBy, at: r.updatedAt });
      })
      .catch(() => current && setEdNotice({ tone: 'danger', msg: 'Lecture des onglets impossible.' }));
  return () => { current = false; };
  }, [isAdmin, edRole, retry]);
  const saveEdTabs = (tabs) => {
    setEdSaving(true); setEdNotice(null);
    window.PortalAPI.api('/api/policy/role-tabs/' + encodeURIComponent(edRole), {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ tabs }),
    })
      .then(window.PortalRoles.read)
      .then(({ ok, status, body }) => {
        setEdSaving(false);
        if (ok) { setEdTabs(body.tabs || tabs); setEdNotice({ tone: 'success', msg: 'Enregistré.' }); }
        else setEdNotice({ tone: 'danger', msg: window.PortalRoles.errorText(body, status, "Échec de l'enregistrement.") });
      })
      .catch(() => { setEdSaving(false); setEdNotice({ tone: 'danger', msg: "Échec de l'enregistrement." }); });
  };
  const toggleEdTab = (id) => {
    const cur = edTabs || [];
    saveEdTabs(cur.indexOf(id) !== -1 ? cur.filter(t => t !== id) : [...cur, id]);
  };

  const selected = catalogue.find(r => r.id === edRole);
  const restriction = id => {
    if (adminOnly.includes(id)) return 'Gestion réservée aux administrateurs';
    if (TAB_CAPS[id] && !selected?.capabilities?.includes(TAB_CAPS[id])) {
      return 'Capacité absente de ce rôle · ' + TAB_CAPS[id];
    }
    return '';
  };
  const _cible = window.__configTarget || null;
  const [tab, setTab] = React.useState(
    (_cible && tabAutorise(_cible.tab)) ? _cible.tab : (isAdmin ? 'session' : 'display'));
  // Onglets des rôles arrivés après le montage : quitter un onglet non ouvert.
  React.useEffect(() => {
    if (isAdmin || tabAutorise(tab)) return;
    const premier = ['display', 'access', 'security', 'infra', 'containers', 'session', 'content', 'links'].find(tabAutorise);
    if (premier) setTab(premier);
  }, [isAdmin, roleTabs]);
  // Cible consommee : ne pas rouvrir sur Contenus au prochain montage.
  React.useEffect(() => { if (window.__configTarget) delete window.__configTarget; }, []);
  const [cfg, setCfg] = React.useState(null);
  const [manifest, setManifest] = React.useState(null);
  const [infra, setInfra] = React.useState(null);    // topologie + métriques (admin/infra)
  const [focus, setFocus] = React.useState(null);    // host de la VM focalisée dans le graphe
  const [cstats, setCstats] = React.useState({ host: null, loading: false, byName: {} }); // stats/conteneur du focus
  const [loading, setLoading] = React.useState(true);

  const needsFleet = (tab === 'infra' || tab === 'containers') && !!tabAutorise(tab);
  const needsPolicy = ['session', 'security', 'access'].includes(tab) && !!tabAutorise(tab);
  React.useEffect(() => {
    if (!needsPolicy && !needsFleet) { setLoading(false); return; }
    let current = true;
    setLoading(true);
    Promise.allSettled([
      needsPolicy ? window.PortalAPI.apiJson('/api/applications/portail-ui/config') : null,
      needsPolicy ? window.PortalAPI.apiJson('/api/policy') : null,
      needsFleet ? window.PortalAPI.apiJson('/api/vms') : null,
    ]).then(([c, m, inf]) => {
      if (!current) return;
      if (needsPolicy) {
        setCfg(c.status === 'fulfilled' ? c.value : null);
        setManifest(m.status === 'fulfilled' ? m.value : null);
      }
      if (needsFleet) setInfra(inf.status === 'fulfilled' ? inf.value : null);
      setLoading(false);
    });
    return () => { current = false; };
  }, [needsFleet, needsPolicy, retry]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [tab, loading]);

  // --- Dérivés réels ---
  const apps = cfg && cfg.applications
    ? (Array.isArray(cfg.applications) ? cfg.applications : Object.values(cfg.applications)) : [];
  const sessionRows = [
    ['Domaine', (cfg && cfg.domain) || (manifest && manifest.domain) || '—'],
    ['Groupe super-admin', (cfg && cfg.groups && cfg.groups.superAdmin) || '—'],
    ['Groupe utilisateur', (cfg && cfg.groups && cfg.groups.users) || '—'],
    ['Applications publiées', String(apps.length)],
    ['Manifeste généré le', (manifest && manifest.generatedAt) || '—'],
  ];
  const matrix = manifest && manifest.accessMatrix
    ? Object.keys(manifest.accessMatrix).sort().map(svc => ({ name: svc, ...manifest.accessMatrix[svc] })) : [];
  // Groupes ACL uniques (rôle déduit : un groupe vu en admin_groups = Admin).
  const aclGroups = (() => {
    const g = {};
    matrix.forEach(s => {
      (s.admin_groups || []).forEach(n => { g[n] = g[n] || { role: 'Admin', svcs: [] }; g[n].role = 'Admin'; g[n].svcs.push(s.name); });
      (s.user_groups || []).forEach(n => { g[n] = g[n] || { role: 'Utilisateur', svcs: [] }; g[n].svcs.push(s.name); });
    });
    return Object.keys(g).sort().map(n => ({ name: n, role: g[n].role, svcs: [...new Set(g[n].svcs)] }));
  })();

  const fmtDate = (iso) => { if (!iso) return '—'; try { return new Date(iso).toLocaleString('fr-FR'); } catch (e) { return iso; } };

  // --- Onglet Infrastructure (topologie inventaire + métriques live) ---
  // /api/vms (api-v2) renvoie {data:{agents:{<nom>:{endpoint,reachable,metrics,...}}}}.
  // On normalise en tableau vms[] (role/host/label/metrics/agent) pour la carte.
  const infraVms = (() => {
    const agents = (infra && infra.data && infra.data.agents) || (infra && infra.agents) || null;
    if (!agents) return (infra && infra.vms) || [];       // fallback ancienne forme
    return Object.keys(agents).map(name => {
      const a = agents[name] || {};
      const ep = a.endpoint || '';
      const mIp = ep.match(/\/\/([^:/]+)/);
      const isCore = name === 'portail-ansible' || ep.indexOf('//agent:') >= 0;
      return {
        name, label: name,
        endpoint: ep,
        // IP fournie par l'API (api-v2 : satellites depuis l'endpoint, cœur via CORE_IP).
        // Fallback : extraction locale si l'endpoint porte une IP.
        ip: a.ip || (mIp && /^\d+\.\d+\.\d+\.\d+$/.test(mIp[1]) ? mIp[1] : null),
        host: isCore ? 'core' : (mIp ? mIp[1] : name),
        role: isCore ? 'core' : 'satellite',
        reachable: !!a.reachable,
        status: a.status || null,
        metrics: a.reachable ? (a.metrics || null) : null,
        agent: { present: true, reachable: !!a.reachable },
      };
    });
  })();
  const infraGeneratedAt = (infra && infra.data && infra.data.generatedAt) || (infra && infra.generatedAt);

  // --- Conteneurs déployés : à plat, toutes VMs confondues -------------------
  // La conformité est calculée par api-v2 (champ `conformance`) contre
  // expectedImageTag : l'UI n'implémente AUCUNE règle métier, elle affiche.
  const expectedTag = (infra && infra.data && infra.data.expectedImageTag) || null;
  // On n'affiche QUE nos images : une image amont (haproxy, postgres, LinShare…)
  // n'a pas de version de release à comparer, la ligne n'apprendrait rien.
  // L'IP de la VM vient de l'endpoint que l'inventaire déclare pour son agent
  // L'IP vient de l'API (vm.ip : api-v2 la fournit pour tous, cœur inclus via CORE_IP).
  const containers = infraVms.flatMap(vm =>
    ((vm.metrics && vm.metrics.containerList) || [])
      .map(c => ({ ...c, vm: vm.label, host: vm.host, ip: vm.ip, role: vm.role }))
  ).filter(c => c.conformance !== 'external');
  const staleCount = containers.filter(c => c.conformance === 'drift' || c.conformance === 'local').length;
  // Fraîcheur : les conteneurs ne remontent QUE des VMs dont l'agent a répondu.
  // Un agent injoignable = pas de données fraîches pour cette VM -> on le signale.
  const unreachableVms = infraVms.filter(vm => !vm.reachable).map(vm => vm.label);
  // Ce qui intéresse l'exploitant : une version plus récente existe-t-elle au dépôt ?
  const CONFORMANCE = {
    bundle: { tone: 'success', label: 'à jour' },
    drift: { tone: 'warning', label: 'mise à jour disponible' },
    local: { tone: 'danger', label: 'build local' },
    unknown: { tone: 'neutral', label: 'inconnu' },
  };

  const gib = (b) => (b ? Math.round(b / 1e9 * 10) / 10 : null);
  // Barre de jauge (% avec seuils de couleur). pct null -> piste grise (n/d).
  const Bar = ({ label, pct, value }) => {
    const p = pct == null ? 0 : Math.max(0, Math.min(100, pct));
    const tone = pct == null ? 'var(--border-strong)' : (p >= 85 ? '#e5484d' : p >= 60 ? '#f5a623' : 'var(--accent-solid, #3b82f6)');
    return (
      <div style={cf.barRow}>
        <span style={cf.barLabel}>{label}</span>
        <div style={cf.barTrack}><div style={{ ...cf.barFill, width: p + '%', background: tone }} /></div>
        <span style={cf.barVal}>{value}</span>
      </div>
    );
  };

  // Mini-jauge compacte pour les nœuds du graphe.
  const MiniGauge = ({ label, pct }) => {
    const p = pct == null ? 0 : Math.max(0, Math.min(100, pct));
    const tone = pct == null ? 'var(--border-strong)' : (p >= 85 ? '#e5484d' : p >= 60 ? '#f5a623' : 'var(--accent-solid, #3b82f6)');
    return (
      <div style={cf.mgRow}>
        <span style={cf.mgLabel}>{label}</span>
        <div style={cf.mgTrack}><div style={{ height: '100%', borderRadius: 999, width: p + '%', background: tone }} /></div>
        <span style={cf.mgVal}>{pct == null ? '—' : Math.round(pct) + '%'}</span>
      </div>
    );
  };
  // Icône par type de VM (lucide).
  const infraIcon = (vm) => {
    if (vm.role === 'core') return 'server-cog';
    const l = ((vm.label || '') + ' ' + (vm.host || '')).toLowerCase();
    if (l.includes('guacamole') || l.includes('bastion')) return 'monitor-smartphone';
    if (l.includes('linshare') || l.includes('pingvin')) return 'folder-tree';
    if (l.includes('oidcwarden') || l.includes('coffre')) return 'key-round';
    if (l.includes('headscale') || l.includes('vpn')) return 'waypoints';
    if (l.includes('openbao') || l.includes('secret')) return 'lock';
    if (l.includes('sync')) return 'refresh-cw';
    return 'server';
  };
  // Couleur d'un nœud/lien selon la charge max (CPU|RAM). Gris pointillé si injoignable.
  const loadTone = (vm) => {
    const m = vm.metrics;
    if (!vm.agent || !vm.agent.reachable || !m) return { c: 'var(--border-strong)', dashed: true, mx: null };
    const mx = Math.max(m.cpuLoadPct || 0, m.memUsedPct || 0);
    return { c: mx >= 85 ? '#e5484d' : mx >= 60 ? '#f5a623' : 'var(--accent-solid, #3b82f6)', dashed: false, mx };
  };
  // Layout radial : cœur au centre, satellites sur une ellipse (graphe agrandi).
  const GW = 1180, GH = 640, GcX = GW / 2, GcY = GH / 2, NW = 196, NH = 100, CNW = 150;
  const coreVm = infraVms.find(v => v.role === 'core');
  const satVms = infraVms.filter(v => v.role !== 'core');
  const gpos = {};
  if (coreVm) gpos[coreVm.host] = { x: GcX, y: GcY };
  satVms.forEach((v, i) => {
    const ang = (-Math.PI / 2) + (i * 2 * Math.PI / Math.max(1, satVms.length));
    gpos[v.host] = { x: GcX + 460 * Math.cos(ang), y: GcY + 248 * Math.sin(ang) };
  });
  // Statut agent (mis en évidence) : actif / injoignable / absent.
  const agentStatus = (vm) => {
    if (!vm.agent || !vm.agent.present) return { dot: 'var(--text-faint)', tone: 'neutral', label: 'sans agent' };
    if (vm.agent.reachable) return { dot: '#30a46c', tone: 'success', label: 'agent actif' };
    return { dot: '#e5484d', tone: 'danger', label: 'agent injoignable' };
  };
  // Couleur d'un conteneur selon son état/santé.
  const cHealth = (c) => {
    const s = (c.status || '').toLowerCase(), h = (c.health || '').toLowerCase();
    if (h === 'unhealthy' || s === 'exited' || s === 'dead' || s === 'restarting') return '#e5484d';
    if (s === 'running') return h === 'starting' ? '#f5a623' : '#30a46c';
    return 'var(--text-faint)';
  };
  // Focus : on RECENTRE la VM (pas de zoom -> rien n'est rogné, pas besoin de
  // paner) et on RÉPARTIT ses conteneurs sur une ellipse ajustée à la surface
  // visible. Pour les VMs très peuplées, on alterne le rayon (2 couronnes) pour
  // éviter le chevauchement des étiquettes.
  const focusVm = focus ? infraVms.find(v => v.host === focus) : null;
  let gTransform = 'none';
  if (focusVm && gpos[focusVm.host]) {
    const fp = gpos[focusVm.host];
    gTransform = 'translate(' + (GcX - fp.x) + 'px,' + (GcY - fp.y) + 'px)';
  }
  const cNodes = [];
  if (focusVm && focusVm.metrics && (focusVm.metrics.containerList || []).length) {
    const fp = gpos[focusVm.host];
    const list = focusVm.metrics.containerList.slice(0, 16);
    // Rayons bornés pour tenir dans GW×GH (marge = demi-nœud + bord).
    const RX = GW / 2 - CNW / 2 - 24;   // ~482
    const RY = GH / 2 - 30 - 24;         // ~266
    const two = list.length > 8;         // 2 couronnes au-delà de 8 conteneurs
    list.forEach((c, i) => {
      const ang = (-Math.PI / 2) + (i * 2 * Math.PI / list.length);
      const k = two ? (i % 2 ? 0.66 : 1) : 1;   // alterne couronne interne/externe
      cNodes.push({ ...c, x: fp.x + RX * k * Math.cos(ang), y: fp.y + RY * k * Math.sin(ang) });
    });
  }
  const toggleFocus = (host) => setFocus(f => f === host ? null : host);
  const fmtB = (b) => { if (b == null) return null; if (b < 1e6) return Math.max(1, Math.round(b / 1e3)) + ' Ko'; if (b < 1e9) return Math.round(b / 1e6) + ' Mo'; return (b / 1e9).toFixed(1) + ' Go'; };
  // Au focus : scroll/highlight de la carte + récupération des stats par conteneur
  // (CPU/RAM/volume) de la VM — appel à la demande (coûteux côté agent).
  React.useEffect(() => {
    if (!focus || !isAdmin) { setCstats({ host: null, loading: false, byName: {} }); return; }
    const el = document.getElementById('vmcard-' + focus);
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    setCstats({ host: focus, loading: true, byName: {} });
    window.PortalAPI.apiJson('/api/vms/' + encodeURIComponent(focus))
      .then(r => {
        const by = {};
        (r.containers || []).forEach(c => { by[c.name] = c; });
        setCstats({ host: focus, loading: false, byName: by });
      })
      .catch(() => setCstats({ host: focus, loading: false, byName: {} }));
  }, [focus, isAdmin]);

  const actions = <Button variant="secondary" icon={<I n="refresh-cw" />} onClick={() => {
    if (props.canLeave && !props.canLeave()) return;
    if (tab === 'display' && tabAutorise(tab)) setRefreshView(n => n + 1);
    else setRetry(n => n + 1);
  }} disabled={edSaving}>Rafraîchir</Button>;

  const KV = ({ title, rows }) => (
    <section style={cf.section}>
      <div style={cf.sectionHead}>{title}</div>
      <div style={cf.kvGrid}>
        {rows.map(([k, v], i) => (
          <div key={k} style={{ ...cf.kv, background: i % 2 ? 'var(--surface-card)' : 'var(--surface-sunken)' }}>
            <span style={cf.k}>{k}</span><span style={cf.v}>{v}</span>
          </div>
        ))}
      </div>
    </section>
  );
  const Table = ({ title, head, rows, render, empty }) => (
    <section style={cf.section}>
      <div style={cf.sectionHead}>{title}</div>
      <div style={cf.card}>
        <table style={cf.table}>
          <thead><tr>{head.map(h => <th key={h} style={cf.th}>{h}</th>)}</tr></thead>
          <tbody>
            {rows.length ? rows.map((r, i) => <tr key={i}>{render(r)}</tr>)
              : <tr><td colSpan={head.length} style={{ ...cf.td, textAlign: 'center', color: 'var(--text-faint)' }}>{empty || 'Aucune donnée.'}</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Configuration système', actions })}
      <div style={{ padding: '0 32px', background: 'var(--surface-card)', borderBottom: '1px solid var(--border-subtle)' }}>
        <Tabs active={tab} onChange={id => { if (!props.canLeave || props.canLeave()) setTab(id); }} items={[
          { id: 'session', label: 'Session & SSO', icon: <I n="settings-2" /> },
          { id: 'security', label: 'Matrice d\'accès', icon: <I n="shield-check" />, count: matrix.length },
          { id: 'access', label: 'Groupes & apps', icon: <I n="users" /> },
          { id: 'display', label: 'Affichage', icon: <I n="eye" /> },
          { id: 'content', label: 'Contenus', icon: <I n="text-cursor-input" /> },
          { id: 'links', label: 'Liens', icon: <I n="link" /> },
          { id: 'infra', label: 'Infrastructure', icon: <I n="server" />, count: infraVms.length || undefined },
          // count = conteneurs qui ne sont pas sur la dernière version publiée.
          { id: 'containers', label: 'Conteneurs déployés', icon: <I n="box" />, count: staleCount || undefined },
          // Filtré par tabAutorise : hors admin, les onglets des rôles de
          // l'appelant (GET /api/policy/role-tabs/{role}, éditable ci-dessous). Chaque
          // endpoint refuse déjà côté serveur (cf. commentaire plus haut) — ce
          // filtre évite seulement un écran qui échoue au clic « Enregistrer ».
        ].filter(t => tabAutorise(t.id))} />
      </div>

      <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
        {!tabAutorise(tab) ? (
          <div role="status">{permissions?.error ? 'Lecture des onglets impossible. Cliquez sur Rafraîchir.'
            : roleIds && !roleTabs ? 'Chargement des onglets…' : 'Aucun onglet disponible pour ce rôle.'}</div>
        ) : <>
        {/* Deux onglets, un seul composant : `display` regle CE QUE LE PORTAIL
            MONTRE (menus de nav, tuiles de l'accueil), `content` edite les
            TEXTES et pages d'aide d'une vue. Meme document cote serveur, mais
            l'interface n'a pas a exposer son rangement — on classe par tache. */}
        {tab === 'display' && window.ContentConfig && <window.ContentConfig key="display" section="display" data={_data} leaveGuard={props.leaveGuard} refresh={refreshView} />}
        {tab === 'content' && window.ContentConfig && <window.ContentConfig key="content" section="content" />}
        {tab === 'links' && window.LinksConfig && <window.LinksConfig />}

        {loading && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement de la configuration…</div>}

        {!loading && tab === 'session' && (
          <React.Fragment>
            {!cfg && <Banner tone="warning" title="Configuration indisponible">L'endpoint /api/config n'a pas répondu (portal-api).</Banner>}
            <KV title="Domaine & SSO" rows={sessionRows} />
            <SessionPolicyEditor />
          </React.Fragment>
        )}


        {!loading && tab === 'security' && (
          <React.Fragment>
            {!manifest && <Banner tone="warning" title="Manifeste indisponible">/api/policy n'a pas répondu (déploiement incomplet ou accès refusé).</Banner>}
            <Table title="Matrice d'accès par service (sportal_access_matrix)" head={['Service', 'Authz HAProxy', 'Groupes utilisateur', 'Groupes admin']}
              rows={matrix} empty="Matrice vide."
              render={s => (
                <React.Fragment>
                  <td style={cf.td}><span style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{s.name}</span></td>
                  <td style={cf.td}><Badge tone={s.enforced ? 'accent' : 'warning'}>{s.enforced ? 'Groupes (enforced)' : 'OIDC — tout user valide'}</Badge></td>
                  <td style={cf.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--text-body)' }}>{(s.user_groups || []).join(', ') || '—'}</span></td>
                  <td style={cf.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--text-body)' }}>{(s.admin_groups || []).join(', ') || '—'}</span></td>
                </React.Fragment>
              )} />
          </React.Fragment>
        )}

        {!loading && tab === 'access' && (
          <React.Fragment>
            {/* Admin seul : quels onglets un titulaire de chaque rôle voit dans
                cette console. Ne gate RIEN de réel (chaque endpoint garde son
                propre contrôle) — un filtre d'affichage, donc éditable ici sans
                déploiement. */}
            {isAdmin && catalogue.length > 0 && (
              <div style={{ ...cf.card, marginBottom: 16 }}>
                <div style={{ padding: '10px 14px', borderBottom: '1px solid var(--border-subtle)', fontSize: 12.5, color: 'var(--text-muted)', display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10 }}>
                  <strong>Onglets visibles par rôle</strong>
                  <select disabled={edSaving} value={edRole} onChange={e => { setEdTabs(null); setEdRole(e.target.value); }} style={{ padding: 4, fontSize: 13, fontFamily: 'inherit' }}>
                    {catalogue.map(r => <option key={r.id} value={r.id}>{r.navSection || r.id}</option>)}
                  </select>
                  <span>Chaque case modifie immédiatement les onglets proposés. Les capacités des rôles se cumulent. Elles restent définies dans l’inventaire.</span>
                  {edMeta && edMeta.by && <span>Dernière modification par {edMeta.by}{edMeta.at ? ' le ' + fmtDate(edMeta.at) : ''}.</span>}
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16, padding: '12px 14px' }}>
                  {selected && <details style={{ width: '100%' }}>
                    <summary style={{ cursor: 'pointer' }}>{selected.navSection} · {selected.onlyGroups?.join(', ') || 'Hors populations réservées'} · {selected.capabilities.length} capacités</summary>
                    {selected.capabilities.join(' · ')}
                  </details>}
                  {edTabs === null ? (edNotice ? null : <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>Chargement…</span>)
                    : (allTabs || Object.keys(TAB_LABELS)).map(id => (
                    <label key={id} style={{ display: 'inline-flex', alignItems: 'center', gap: 7, fontSize: 13, color: 'var(--text-body)', cursor: edSaving ? 'default' : 'pointer', opacity: edSaving ? 0.6 : 1 }}>
                      <input type="checkbox" disabled={edSaving || !!restriction(id)} checked={edTabs.indexOf(id) !== -1} onChange={() => toggleEdTab(id)} />
                      <span>{TAB_LABELS[id] || id}
                        {restriction(id) && <small style={{ display: 'block', color: 'var(--text-muted)' }}>{restriction(id)}</small>}
                      </span>
                    </label>
                  ))}
                </div>
                {edNotice && (
                  <div style={{ padding: '0 14px 12px', fontSize: 12.5, color: edNotice.tone === 'danger' ? 'var(--text-danger, #c0392b)' : 'var(--text-muted)' }}>
                    {edNotice.msg}
                  </div>
                )}
              </div>
            )}
            <Table title="Groupes ACL (dérivés de la matrice d'accès)" head={['Groupe Keycloak', 'Rôle', 'Services']}
              rows={aclGroups} empty="Aucun groupe dans la matrice."
              render={g => (
                <React.Fragment>
                  <td style={cf.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 12.5, color: 'var(--text-strong)' }}>{g.name}</span></td>
                  <td style={cf.td}><Badge tone={g.role === 'Admin' ? 'accent' : 'neutral'}>{g.role}</Badge></td>
                  <td style={cf.td}><span style={{ color: 'var(--text-muted)', fontSize: 12.5 }}>{g.svcs.join(', ')}</span></td>
                </React.Fragment>
              )} />
            <Table title="Applications publiées (sous-domaines)" head={['Application', 'URL']}
              rows={apps} empty="Aucune application."
              render={a => (
                <React.Fragment>
                  <td style={cf.td}><span style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{a.name || a.id || '—'}</span></td>
                  <td style={cf.td}>{a.url ? <a href={a.url} target="_blank" rel="noopener noreferrer" style={cf.link}>{a.url}</a> : <span style={{ color: 'var(--text-faint)' }}>—</span>}</td>
                </React.Fragment>
              )} />
          </React.Fragment>
        )}

        {!loading && tab === 'infra' && (
          <React.Fragment>
            {!infra && <Banner tone="warning" title="Topologie indisponible">/api/vms n'a pas répondu (accès admin requis, ou api-v2 indisponible).</Banner>}
            {infra && infra.error && <Banner tone="warning" title="Carte non rendue">{infra.error}</Banner>}

            <div style={cf.sectionHead}>
              Carte du cœur &amp; des satellites
              {focusVm && <span style={cf.focusHint}> — focus sur <strong>{focusVm.label}</strong> ({(focusVm.metrics && (focusVm.metrics.containerList || []).length) || 0} conteneurs) · recliquez pour la vue d'ensemble</span>}
            </div>
            <div style={cf.graphWrap} onClick={() => focus && setFocus(null)}>
              <div style={{ position: 'relative', width: GW, height: GH, margin: '0 auto', overflow: 'hidden' }}>
                <div style={{ position: 'absolute', inset: 0, transform: gTransform, transformOrigin: '0 0', transition: 'transform .4s cubic-bezier(.22,.61,.36,1)' }}>
                  <svg width={GW} height={GH} style={{ position: 'absolute', inset: 0, overflow: 'visible' }}>
                    {/* liens cœur ↔ satellites (masqués quand une VM est focalisée) */}
                    {coreVm && satVms.map(v => {
                      const a = gpos[coreVm.host], b = gpos[v.host], t = loadTone(v);
                      return <line key={'e' + v.host} x1={a.x} y1={a.y} x2={b.x} y2={b.y}
                        stroke={t.dashed ? 'var(--border-default)' : t.c} strokeWidth="2"
                        strokeDasharray={t.dashed ? '5 6' : '0'} opacity={focus ? 0 : (t.dashed ? 0.55 : 0.8)}
                        style={{ transition: 'opacity .3s ease' }} />;
                    })}
                    {/* liens VM focalisée ↔ conteneurs */}
                    {focusVm && cNodes.map((c, i) => {
                      const fp = gpos[focusVm.host];
                      return <line key={'c' + i} x1={fp.x} y1={fp.y} x2={c.x} y2={c.y} stroke={cHealth(c)} strokeWidth="1.4" opacity="0.6" />;
                    })}
                  </svg>
                  {/* conteneurs de la VM focalisée — étiquette : nom + CPU/RAM/volume */}
                  {focusVm && cNodes.map((c, i) => {
                    const st = cstats.byName[c.name] || {};
                    const cpu = st.cpuPct, mem = st.memBytes, vol = st.volumeBytes;
                    return (
                      <div key={'cn' + i} title={(c.name || '') + ' · ' + (c.status || '') + (c.health ? ' (' + c.health + ')' : '')}
                        style={{ position: 'absolute', left: Math.round(c.x - CNW / 2), top: Math.round(c.y - 26), width: CNW, ...cf.cNode }}>
                        <div style={cf.cHead}>
                          <span style={{ width: 7, height: 7, borderRadius: 999, background: cHealth(c), flex: '0 0 auto' }} />
                          <span style={cf.cName}>{c.name || '—'}</span>
                        </div>
                        <div style={cf.cStats}>
                          {cstats.loading ? <span style={cf.cDim}>…</span> : (
                            <React.Fragment>
                              <span style={cf.cStat}><span style={cf.cStatK}>CPU</span>{cpu != null ? cpu + '%' : '—'}</span>
                              <span style={cf.cStat}><span style={cf.cStatK}>RAM</span>{fmtB(mem) || '—'}</span>
                              <span style={cf.cStat}><span style={cf.cStatK}>Vol</span>{fmtB(vol) || '—'}</span>
                            </React.Fragment>
                          )}
                        </div>
                      </div>
                    );
                  })}
                  {/* nœuds VM (voisines masquées quand une VM est focalisée) */}
                  {infraVms.map(vm => {
                    const p = gpos[vm.host]; if (!p) return null;
                    const t = loadTone(vm), m = vm.metrics, isCore = vm.role === 'core';
                    const ast = agentStatus(vm);
                    const hidden = focus && focus !== vm.host;
                    const isFocus = focus === vm.host;
                    return (
                      <div key={vm.host} onClick={(e) => { e.stopPropagation(); toggleFocus(vm.host); }}
                        title={'Cliquer pour ' + (isFocus ? 'dézoomer' : 'déployer les conteneurs')}
                        style={{
                          position: 'absolute', left: Math.round(p.x - NW / 2), top: Math.round(p.y - NH / 2), width: NW,
                          ...cf.gNode, cursor: 'pointer', borderColor: t.dashed ? 'var(--border-subtle)' : t.c,
                          borderWidth: isFocus ? 2.5 : (isCore ? 2 : 1.5), opacity: hidden ? 0 : 1,
                          pointerEvents: hidden ? 'none' : 'auto',
                          boxShadow: isFocus ? '0 0 0 4px color-mix(in srgb, ' + t.c + ' 22%, transparent), var(--shadow-md)' : 'var(--shadow-sm)',
                          transition: 'opacity .3s ease, box-shadow .2s ease, border-width .2s ease',
                        }}>
                        <div style={cf.gNodeHead}>
                          <span style={{ ...cf.gIcon, color: t.dashed ? 'var(--text-faint)' : t.c }}><I n={infraIcon(vm)} style={{ width: 16, height: 16 }} /></span>
                          <span style={{ minWidth: 0, flex: 1 }}>
                            <span style={cf.gName}>{vm.label}</span>
                            <span style={cf.gIp}>{vm.ip || '—'}</span>
                          </span>
                          <span title={ast.label} style={{ width: 9, height: 9, borderRadius: 999, background: ast.dot, flex: '0 0 auto', boxShadow: vm.agent && vm.agent.reachable ? '0 0 0 3px color-mix(in srgb, ' + ast.dot + ' 25%, transparent)' : 'none' }} />
                        </div>
                        {vm.agent.reachable && m ? (
                          <div style={cf.gGauges}>
                            <MiniGauge label="CPU" pct={m.cpuLoadPct} />
                            <MiniGauge label="RAM" pct={m.memUsedPct} />
                            <MiniGauge label="/data" pct={m.dataDisk ? m.dataDisk.usePct : null} />
                          </div>
                        ) : (
                          <div style={cf.gOff}><I n={vm.agent.present ? 'alert-triangle' : 'minus'} style={{ width: 12, height: 12 }} /> {ast.label}</div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
            <div style={{ ...cf.infraLegend, marginBottom: 24 }}>
              Cliquez une VM pour la recentrer et déployer ses conteneurs ; recliquez (ou cliquez le fond) pour revenir à la vue d'ensemble. Liens cœur ↔ satellites colorés par charge max (CPU/RAM) :{' '}
              <span style={{ color: 'var(--accent-solid, #3b82f6)' }}>● normal</span> · <span style={{ color: '#f5a623' }}>● &gt; 60 %</span> ·{' '}
              <span style={{ color: '#e5484d' }}>● &gt; 85 %</span>. Statut agent : <span style={{ color: '#30a46c' }}>● actif</span> ·{' '}
              <span style={{ color: '#e5484d' }}>● injoignable</span> · <span style={{ color: 'var(--text-faint)' }}>● absent</span>.
            </div>

            <div style={cf.sectionHead}>Détail par VM (services, métriques &amp; conteneurs)</div>
            <div style={cf.vmGrid}>
              {infraVms.map(vm => {
                const m = vm.metrics;
                const st = !vm.agent.present ? 'none' : (vm.agent.reachable ? 'ok' : 'down');
                const ast = agentStatus(vm);
                const isFocus = focus === vm.host;
                const clist = (m && m.containerList) || [];
                return (
                  <div key={vm.host} id={'vmcard-' + vm.host} onClick={() => toggleFocus(vm.host)}
                    style={{ ...cf.vmCard, ...(vm.role === 'core' ? cf.vmCardCore : {}), cursor: 'pointer',
                      ...(isFocus ? { borderColor: 'var(--accent-solid, #3b82f6)', borderWidth: 2, boxShadow: '0 0 0 4px color-mix(in srgb, var(--accent-solid, #3b82f6) 18%, transparent), var(--shadow-md)' } : {}) }}>
                    <div style={cf.vmHead}>
                      <span style={cf.vmLabel}>{vm.label}</span>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11.5, color: ast.dot }}>
                          <span style={{ width: 8, height: 8, borderRadius: 999, background: ast.dot }} />{ast.label}
                        </span>
                        <Badge tone={vm.role === 'core' ? 'accent' : 'neutral'}>{vm.role === 'core' ? 'Cœur' : 'Satellite'}</Badge>
                      </span>
                    </div>
                    <div style={cf.vmIdent}>
                      <span style={cf.vmHost}>{vm.host}</span>
                      <span style={cf.vmIp}><I n="network" style={{ width: 13, height: 13 }} /> {vm.ip || '—'}</span>
                    </div>
                    <div style={cf.chips}>{(vm.services || []).map(s => <span key={s} style={cf.chip}>{s}</span>)}</div>
                    <div style={cf.vmMetrics}>
                      {st === 'ok' && m ? (
                        <React.Fragment>
                          <Bar label="CPU" pct={m.cpuLoadPct} value={(m.cpuLoadPct != null ? m.cpuLoadPct + ' %' : '—') + (m.ncpu ? ' · ' + m.ncpu + ' vCPU' : '')} />
                          <Bar label="RAM" pct={m.memUsedPct} value={(m.memUsedPct != null ? m.memUsedPct + ' %' : '—') + (gib(m.memTotalBytes) ? ' · ' + gib(m.memTotalBytes) + ' Go' : '')} />
                          {m.dataDisk ? <Bar label="/data" pct={m.dataDisk.usePct} value={m.dataDisk.usePct + ' % · volumes persistants'} /> : <Bar label="/data" pct={null} value="n/d" />}
                          {m.maxDisk && (!m.dataDisk || m.maxDisk.mount !== '/data') ? <Bar label="Disque" pct={m.maxDisk.usePct} value={m.maxDisk.usePct + ' % · ' + m.maxDisk.mount} /> : null}
                          <div style={cf.vmMeta}>
                            {m.containersRunning != null ? m.containersRunning + '/' + m.containers + ' conteneurs · ' : ''}
                            charge {m.loadavg ? (m.loadavg['1m'] + ' / ' + m.loadavg['5m'] + ' / ' + m.loadavg['15m']) : '—'}
                            {m.uptime ? ' · ' + m.uptime : ''}
                          </div>
                          {clist.length ? (
                            <div style={cf.ctList}>
                              {clist.map((c, i) => (
                                <span key={i} title={(c.status || '') + (c.health ? ' (' + c.health + ')' : '')} style={cf.ctPill}>
                                  <span style={{ width: 6, height: 6, borderRadius: 999, background: cHealth(c), flex: '0 0 auto' }} />{c.name}
                                </span>
                              ))}
                            </div>
                          ) : null}
                        </React.Fragment>
                      ) : st === 'down' ? (
                        <div style={cf.vmWarn}><I n="alert-triangle" style={{ width: 14, height: 14 }} /> Agent injoignable</div>
                      ) : (
                        <div style={cf.vmMuted}><I n="line-chart" style={{ width: 14, height: 14 }} /> Pas d'agent sur cette VM — métriques via Grafana / Loki</div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
            <div style={cf.infraLegend}>
              Métriques live (CPU = charge 1 min / nb vCPU, RAM = utilisée, /data = partition des volumes persistants) collectées par
              l'agent host déployé sur chaque VM.
              {infraGeneratedAt ? ' · Topologie générée le ' + fmtDate(infraGeneratedAt) : ''}
            </div>
          </React.Fragment>
        )}

        {!loading && tab === 'containers' && (
          <React.Fragment>
            {!infra && <Banner tone="warning" title="Inventaire indisponible">/api/vms n'a pas répondu (accès admin requis, ou api-v2 indisponible).</Banner>}
            {infra && unreachableVms.length > 0 && <div style={{ marginBottom: 12 }}><Banner tone="warning" title="Données non fraîches">
              Agent injoignable sur : <strong>{unreachableVms.join(', ')}</strong> — les conteneurs de ces VMs ne remontent pas (dernier état inconnu).
            </Banner></div>}
            <Table title={'Conteneurs déployés' + (expectedTag ? ' — dernière version publiée : ' + expectedTag : '')}
              head={['VM', 'Conteneur', 'Version déployée', 'État']}
              rows={containers} empty="Aucun conteneur remonté par les agents."
              render={c => {
                const k = CONFORMANCE[c.conformance] || CONFORMANCE.unknown;
                return (
                  <React.Fragment>
                    <td style={cf.td}>
                      <div style={{ color: 'var(--text-body)', fontSize: 12, fontWeight: 600 }}>{c.vm}</div>
                      <div style={{ color: 'var(--text-muted)', fontSize: 11, fontFamily: 'var(--font-mono)' }}>
                        {c.ip || (c.role === 'core' ? 'cœur — réseau Docker' : '—')}
                      </div>
                    </td>
                    <td style={cf.td}><span style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{c.name}</span></td>
                    <td style={cf.td}><span title={c.imageId || ''} style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--text-body)' }}>{c.tag || '—'}</span></td>
                    <td style={cf.td}><Badge tone={k.tone}>{k.label}</Badge></td>
                  </React.Fragment>
                );
              }} />
            <div style={{ marginTop: 12, fontSize: 12, color: 'var(--text-muted)' }}>
              Images construites par notre CI uniquement. « Mise à jour disponible » = le dépôt publie
              une version plus récente ({expectedTag || '—'}) que celle qui tourne.
            </div>
          </React.Fragment>
        )}
        </>}
      </div>
    </div>
  );
}

/* Édition des seuils de session (verrou d'inactivité) — GET/PUT /api/policy/session.
   Deux réglages : durée d'inactivité avant verrou, et fenêtre de compte à rebours
   avant déconnexion forcée. Le front rend les faits ; bornes/état viennent de l'API.
   Erreurs (dont 403 admin requis) affichées, jamais un faux OK. */
function SessionPolicyEditor() {
  const { Button, Banner } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const [pol, setPol] = React.useState(null);
  const [inact, setInact] = React.useState('');
  const [count, setCount] = React.useState('');
  const [loading, setLoading] = React.useState(true);
  const [err, setErr] = React.useState(null);
  const [notice, setNotice] = React.useState(null);
  const [saving, setSaving] = React.useState(false);

  const fmtDur = (secs) => {
    if (secs == null || !isFinite(secs)) return '—';
    const s = Math.max(0, Math.round(secs));
    if (s < 60) return s + ' s';
    const m = Math.floor(s / 60), r = s % 60;
    if (m < 60) return r ? (m + ' min ' + r + ' s') : (m + ' min');
    const h = Math.floor(m / 60);
    return h + ' h ' + (m % 60) + ' min';
  };
  const fmtDate = (s) => { if (!s) return '—'; try { return new Date(s).toLocaleString('fr-FR'); } catch (e) { return s; } };

  const load = React.useCallback(() => {
    setLoading(true); setErr(null);
    window.PortalAPI.api('/api/policy/session')
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        if (ok) { setPol(b); setInact(String(b.inactivity_lock_secs)); setCount(String(b.lock_countdown_secs)); }
        else { setPol(null); setErr({ code: status, msg: (b && b.error) || ('HTTP ' + status) }); }
        setLoading(false);
      })
      .catch(() => { setPol(null); setErr({ code: 0, msg: 'Réseau indisponible.' }); setLoading(false); });
  }, []);
  React.useEffect(() => { load(); }, [load]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [pol, loading, err, notice]);

  const bounds = (pol && pol.bounds) || { inactivity: [60, 3600], countdown: [15, 600] };
  const iNum = parseInt(inact, 10), cNum = parseInt(count, 10);
  const iOk = Number.isInteger(iNum) && iNum >= bounds.inactivity[0] && iNum <= bounds.inactivity[1];
  const cOk = Number.isInteger(cNum) && cNum >= bounds.countdown[0] && cNum <= bounds.countdown[1];
  const dirty = pol && ((iOk && iNum !== pol.inactivity_lock_secs) || (cOk && cNum !== pol.lock_countdown_secs));

  const save = () => {
    if (!iOk || !cOk) return;
    setSaving(true); setNotice(null);
    window.PortalAPI.api('/api/policy/session', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ inactivity_lock_secs: iNum, lock_countdown_secs: cNum }),
    }).then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        setSaving(false);
        if (ok) { setNotice({ tone: 'success', msg: 'Seuils enregistrés : verrou après ' + fmtDur(b.inactivity_lock_secs) + " d'inactivité, décompte " + fmtDur(b.lock_countdown_secs) + '.' }); load(); }
        else if (status === 403) setNotice({ tone: 'danger', msg: 'Accès refusé : réglage réservé aux administrateurs.' });
        else setNotice({ tone: 'danger', msg: (b && b.error) || ('Échec (HTTP ' + status + ').') });
      })
      .catch(() => { setSaving(false); setNotice({ tone: 'danger', msg: 'Enregistrement impossible (réseau).' }); });
  };

  return (
    <section style={cf.section}>
      <div style={cf.sectionHead}>Seuils de session (verrou d'inactivité)</div>
      <div style={{ fontSize: 13, color: 'var(--text-muted)', marginBottom: 14, maxWidth: 820 }}>
        Le portail impose un verrou d'inactivité plus strict que Keycloak : passé la durée
        d'inactivité, l'écran se verrouille avec un compte à rebours, puis toutes les sessions
        de l'utilisateur sont fermées. Réglez ici les deux seuils ; Keycloak reste l'autorité
        pour l'expiration absolue.
      </div>
      {notice && <div style={{ marginBottom: 14 }} onClick={() => setNotice(null)}><Banner tone={notice.tone} title={notice.tone === 'danger' ? 'Erreur' : 'OK'}>{notice.msg}</Banner></div>}
      {err && <Banner tone={err.code === 403 ? 'warning' : 'danger'} title={err.code === 403 ? 'Accès refusé' : 'Erreur'}>{err.code === 403 ? 'Réglage réservé aux administrateurs.' : err.msg}</Banner>}
      {loading && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement…</div>}
      {!loading && !err && pol && (
        <div style={cf.card}>
          <div style={{ padding: 18, display: 'flex', gap: 26, flexWrap: 'wrap', alignItems: 'flex-end' }}>
            <div>
              <div style={{ fontSize: 12.5, color: 'var(--text-muted)', marginBottom: 6 }}>Durée d'inactivité avant verrou</div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <input type="number" min={bounds.inactivity[0]} max={bounds.inactivity[1]} value={inact} onChange={e => setInact(e.target.value)}
                  style={{ ...cf.input, width: 120, borderColor: (inact !== '' && !iOk) ? 'var(--danger,#e5484d)' : 'var(--border-default)' }} />
                <span style={{ fontSize: 12, color: 'var(--text-faint)' }}>s ({fmtDur(iNum)})</span>
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--text-faint)', marginTop: 4 }}>{bounds.inactivity[0]}–{bounds.inactivity[1]} s</div>
            </div>
            <div>
              <div style={{ fontSize: 12.5, color: 'var(--text-muted)', marginBottom: 6 }}>Fenêtre de compte à rebours avant déconnexion forcée</div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <input type="number" min={bounds.countdown[0]} max={bounds.countdown[1]} value={count} onChange={e => setCount(e.target.value)}
                  style={{ ...cf.input, width: 120, borderColor: (count !== '' && !cOk) ? 'var(--danger,#e5484d)' : 'var(--border-default)' }} />
                <span style={{ fontSize: 12, color: 'var(--text-faint)' }}>s ({fmtDur(cNum)})</span>
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--text-faint)', marginTop: 4 }}>{bounds.countdown[0]}–{bounds.countdown[1]} s</div>
            </div>
            <Button variant="primary" size="sm" icon={<I n="save" />} onClick={save} disabled={!dirty || saving || !iOk || !cOk}>
              {saving ? 'Enregistrement…' : (dirty ? 'Enregistrer' : 'À jour')}
            </Button>
          </div>
          <div style={{ padding: '0 18px 16px', fontSize: 12, color: 'var(--text-faint)' }}>
            Déconnexion effective après <strong>{fmtDur((iOk ? iNum : pol.inactivity_lock_secs) + (cOk ? cNum : pol.lock_countdown_secs))}</strong> d'inactivité totale.
            {pol.provenance ? ' — provenance : ' + pol.provenance : ''}
            {pol.updatedAt ? ' · modifié le ' + fmtDate(pol.updatedAt) + (pol.updatedBy ? ' par ' + pol.updatedBy : '') : ''}
          </div>
        </div>
      )}
    </section>
  );
}

const cf = {
  section: { marginBottom: 28 },
  input: { padding: '6px 9px', borderRadius: 6, border: '1px solid var(--border-default)', background: 'var(--surface-app)', color: 'var(--text-strong)', fontSize: 14, boxSizing: 'border-box' },
  sectionHead: { fontSize: 16, fontWeight: 600, color: 'var(--text-strong)', marginBottom: 12 },
  kvGrid: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', background: 'var(--surface-card)', boxShadow: 'var(--shadow-sm)' },
  kv: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, padding: '11px 16px' },
  k: { fontSize: 13, color: 'var(--text-muted)' },
  v: { fontSize: 13, fontWeight: 600, color: 'var(--text-strong)', fontFamily: 'var(--font-mono)', textAlign: 'right', wordBreak: 'break-all' },
  card: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', boxShadow: 'var(--shadow-sm)' },
  table: { width: '100%', borderCollapse: 'collapse' },
  th: { textAlign: 'left', padding: '10px 14px', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)' },
  td: { padding: '11px 14px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, verticalAlign: 'middle' },
  link: { color: 'var(--text-link)', textDecoration: 'none', fontFamily: 'var(--font-mono)', fontSize: 12.5 },
  statRow: { display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 16, marginBottom: 28 },
  statCard: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '18px 20px', boxShadow: 'var(--shadow-sm)' },
  statLabel: { fontSize: 12.5, color: 'var(--text-muted)', marginBottom: 8 },
  statVal: { fontSize: 32, fontWeight: 700, color: 'var(--text-strong)', lineHeight: 1, fontVariantNumeric: 'tabular-nums' },
  statSub: { fontSize: 12, color: 'var(--text-faint)', marginTop: 8 },
  // --- Infrastructure : cartes VM + jauges ---
  vmGrid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(420px, 1fr))', gap: 16, marginBottom: 20 },
  vmCard: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '16px 18px', boxShadow: 'var(--shadow-sm)', display: 'flex', flexDirection: 'column', gap: 10 },
  vmCardCore: { borderColor: 'var(--accent-solid, #3b82f6)', borderWidth: 1.5 },
  vmHead: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  vmLabel: { fontSize: 15, fontWeight: 700, color: 'var(--text-strong)' },
  vmIdent: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginTop: -2 },
  vmHost: { fontSize: 12.5, fontFamily: 'var(--font-mono)', color: 'var(--text-muted)' },
  vmIp: { display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12.5, fontFamily: 'var(--font-mono)', color: 'var(--text-body)' },
  chips: { display: 'flex', flexWrap: 'wrap', gap: 6 },
  chip: { fontSize: 11.5, padding: '2px 8px', borderRadius: 999, background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', color: 'var(--text-muted)' },
  vmMetrics: { marginTop: 4, paddingTop: 10, borderTop: '1px solid var(--border-subtle)', display: 'flex', flexDirection: 'column', gap: 7 },
  vmMeta: { fontSize: 11.5, color: 'var(--text-faint)', marginTop: 2 },
  vmWarn: { display: 'flex', alignItems: 'center', gap: 6, fontSize: 12.5, color: '#f5a623' },
  vmMuted: { display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--text-faint)' },
  barRow: { display: 'flex', alignItems: 'center', gap: 10 },
  barLabel: { fontSize: 11.5, fontWeight: 600, color: 'var(--text-muted)', width: 48, flexShrink: 0 },
  barTrack: { flex: 1, height: 7, borderRadius: 999, background: 'var(--surface-sunken)', overflow: 'hidden' },
  barFill: { height: '100%', borderRadius: 999, transition: 'width .3s ease' },
  barVal: { fontSize: 11.5, color: 'var(--text-body)', fontVariantNumeric: 'tabular-nums', minWidth: 96, textAlign: 'right', flexShrink: 0 },
  infraLegend: { fontSize: 12, color: 'var(--text-faint)', lineHeight: 1.5, marginTop: 4 },
  // --- Graphe topologie (façon ACL) ---
  graphWrap: { overflowX: 'auto', padding: '8px 0 4px', background: 'radial-gradient(var(--border-subtle) 1px, transparent 1px) 0 0 / 24px 24px', borderRadius: 'var(--radius-lg)', border: '1px solid var(--border-subtle)', marginBottom: 12 },
  gNode: { boxSizing: 'border-box', display: 'flex', flexDirection: 'column', gap: 7, padding: '9px 11px', background: 'var(--surface-card)', border: '1.5px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', boxShadow: 'var(--shadow-sm)' },
  gNodeHead: { display: 'flex', alignItems: 'center', gap: 8 },
  gIcon: { width: 30, height: 30, flex: '0 0 auto', borderRadius: 8, background: 'var(--surface-sunken)', display: 'flex', alignItems: 'center', justifyContent: 'center' },
  gName: { display: 'block', fontWeight: 700, fontSize: 12.5, color: 'var(--text-strong)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
  gIp: { display: 'block', fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text-muted)' },
  gGauges: { display: 'flex', flexDirection: 'column', gap: 4 },
  gOff: { display: 'flex', alignItems: 'center', gap: 5, fontSize: 11.5, color: 'var(--text-faint)' },
  mgRow: { display: 'flex', alignItems: 'center', gap: 6 },
  mgLabel: { fontSize: 10.5, fontWeight: 600, color: 'var(--text-muted)', width: 26, flexShrink: 0 },
  mgTrack: { flex: 1, height: 5, borderRadius: 999, background: 'var(--surface-sunken)', overflow: 'hidden' },
  mgVal: { fontSize: 10.5, color: 'var(--text-body)', fontVariantNumeric: 'tabular-nums', width: 34, textAlign: 'right', flexShrink: 0 },
  focusHint: { fontSize: 12.5, fontWeight: 400, color: 'var(--text-muted)' },
  cNode: { boxSizing: 'border-box', display: 'flex', flexDirection: 'column', gap: 4, padding: '6px 9px', background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-md)', boxShadow: 'var(--shadow-sm)' },
  cHead: { display: 'flex', alignItems: 'center', gap: 6 },
  cName: { fontSize: 11, fontWeight: 600, fontFamily: 'var(--font-mono)', color: 'var(--text-strong)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' },
  cStats: { display: 'flex', gap: 8, justifyContent: 'space-between' },
  cStat: { display: 'inline-flex', alignItems: 'baseline', gap: 3, fontSize: 10, color: 'var(--text-body)', fontVariantNumeric: 'tabular-nums' },
  cStatK: { fontSize: 8.5, fontWeight: 700, color: 'var(--text-faint)', textTransform: 'uppercase', letterSpacing: '0.03em' },
  cDim: { fontSize: 10.5, color: 'var(--text-faint)' },
  ctList: { display: 'flex', flexWrap: 'wrap', gap: 5, marginTop: 8, paddingTop: 8, borderTop: '1px dashed var(--border-subtle)' },
  ctPill: { display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11, fontFamily: 'var(--font-mono)', padding: '2px 7px', borderRadius: 999, background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', color: 'var(--text-muted)' },
};

window.ConfigConsole = ConfigConsole;
