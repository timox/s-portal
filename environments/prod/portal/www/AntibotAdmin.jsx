/* Anti-bot — vue ADMIN (Administration › Anti-bot).
   Tout passe par l'API unifiée, object-URL de l'application :
     /api/applications/antibot/api/<sub>  ->  api-v2 (gate admin)  ->  agent du cœur
     (APP_PROXY antibot=http://antibot:5000/api)  ->  service anti-bot.
   api-v2 pose l'en-tête X-API-Key lu dans OpenBao ; le navigateur ne porte aucun
   secret. Réponses = celles du service, VERBATIM (pas d'enveloppe).
   Répartition : ici l'exploitation quotidienne (règles, plugins, alertes, purge,
   reload, statistiques). Redémarrage, changement de backend de stockage,
   version d'image = Ansible : la commande est AFFICHÉE, jamais exécutée d'ici.
   Journaux : vue « Logs containers » (conteneur antibot), pas de doublon ici. */
function AntibotAdmin() {
  const { Button, Tabs, Banner, Badge, StatusDot, Input, Select, IconButton } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;

  const BASE = '/api/applications/antibot/api/';
  const api = (sub, opts) => window.PortalAPI.apiJson(BASE + sub, opts);
  const apiJsonBody = (sub, method, body) => api(sub, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const POLL_MS = 30000;

  const [tab, setTab] = React.useState('overview');
  const [health, setHealth] = React.useState(null);
  const [stats, setStats] = React.useState(null);
  const [config, setConfig] = React.useState(null);
  const [plugins, setPlugins] = React.useState(null);
  const [integrations, setIntegrations] = React.useState(null);
  const [alerts, setAlerts] = React.useState(null);
  const [recent, setRecent] = React.useState(null);
  const [err, setErr] = React.useState({});
  const [notice, setNotice] = React.useState(null);
  const [busy, setBusy] = React.useState('');

  const fail = (k) => (e) => setErr(x => ({ ...x, [k]: errText(e) }));
  const ok = (k) => setErr(x => { const n = { ...x }; delete n[k]; return n; });
  const errText = (e) => {
    if (e === 401) return 'Session expirée.';
    if (e === 403) return 'Accès réservé aux administrateurs.';
    if (e === 502 || e === 503) return 'Service anti-bot injoignable (relais api-v2 / agent).';
    if (e === 404) return 'Application inconnue du relais (APP_PROXY / registre api-v2 non câblés).';
    return String((e && e.message) || e);
  };
  const flash = (tone, msg) => { setNotice({ tone, msg }); setTimeout(() => setNotice(null), 4000); };

  const loadHealth = () => api('health').then(d => { setHealth(d); ok('health'); }).catch(e => { setHealth(null); fail('health')(e); });
  const loadStats = () => api('stats').then(d => { setStats(d); ok('stats'); }).catch(fail('stats'));
  const loadConfig = () => api('admin/config').then(d => { setConfig(d); ok('config'); }).catch(fail('config'));
  const loadPlugins = () => api('admin/plugins').then(d => { setPlugins(d.plugins || []); ok('plugins'); }).catch(fail('plugins'));
  const loadIntegrations = () => api('admin/integrations').then(d => { setIntegrations(d.integrations || []); ok('integrations'); }).catch(fail('integrations'));
  const loadAlerts = () => Promise.all([
    api('admin/alerts').then(d => { setAlerts(d); ok('alerts'); }),
    api('admin/alerts/recent?limit=50').then(d => { setRecent(d.alerts || []); ok('recent'); }),
  ]).catch(fail('alerts'));
  const loadAll = () => { loadHealth(); loadStats(); loadConfig(); loadPlugins(); loadIntegrations(); loadAlerts(); };

  React.useEffect(() => { loadAll(); }, []);
  React.useEffect(() => {
    const t = setInterval(() => { loadHealth(); loadStats(); if (tab === 'alerts') loadAlerts(); }, POLL_MS);
    return () => clearInterval(t);
  }, [tab]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const online = !!health && health.status === 'ok';

  // --- Actions d'exploitation (vue) -----------------------------------------
  const run = (key, label, promise, after) => {
    setBusy(key);
    return promise
      .then(r => { flash('success', label + ' : fait.'); after && after(r); })
      .catch(e => flash('error', label + ' : ' + errText(e)))
      .then(() => setBusy(''));
  };
  const reloadConfig = () => run('reload', 'Rechargement de la configuration', api('admin/config/reload', { method: 'POST' }), () => { loadConfig(); loadPlugins(); loadAlerts(); });
  const purge = () => run('purge', 'Purge du stockage', api('admin/maintenance/purge', { method: 'POST' }));
  const resetStats = () => {
    if (!window.confirm('Remettre à zéro tous les compteurs (tests, tokens) ? Cette action est irréversible.')) return;
    run('reset', 'Remise à zéro des statistiques', api('stats/reset', { method: 'POST' }), loadStats);
  };
  const exportJson = () => {
    const blob = new Blob([JSON.stringify({ exportedAt: new Date().toISOString(), health, stats, config, plugins, integrations, alerts }, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'antibot-' + new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-') + '.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  // --- Règles ---------------------------------------------------------------
  const saveRules = (rules, label) => run('rules', label, apiJsonBody('admin/config', 'POST', { rules }), r => setConfig(c => ({ ...c, rules: (r && r.config && r.config.rules) || rules })));
  const toggleEnabled = () => run('enabled', config && config.enabled ? 'Désactivation du service' : 'Activation du service',
    apiJsonBody('admin/config', 'POST', { enabled: !(config && config.enabled) }), r => setConfig(c => ({ ...c, enabled: r.config.enabled })));
  const toggleMode = () => {
    const next = config && config.mode === 'monitor' ? 'enforce' : 'monitor';
    return run('mode', next === 'monitor' ? 'Passage en surveillance' : 'Passage en application',
      apiJsonBody('admin/config', 'POST', { mode: next }), r => setConfig(c => ({ ...c, mode: r.config.mode })));
  };
  const emptyRule = { id: '', name: '', sourceIp: '', authenticated: 'any', action: 'require-test' };
  const [draft, setDraft] = React.useState(emptyRule);
  const addRule = () => {
    const id = draft.id.trim(), name = draft.name.trim(), cidr = draft.sourceIp.trim();
    if (!/^[a-z0-9-]{2,40}$/.test(id)) return flash('error', 'Identifiant : minuscules, chiffres, tirets (2 à 40).');
    if (!cidr) return flash('error', 'Plage source requise (CIDR, virgules, « ! » pour exclure).');
    const rules = ((config && config.rules) || []);
    if (rules.some(r => r.id === id)) return flash('error', 'Une règle porte déjà cet identifiant.');
    const rule = { id, name: name || id, condition: { sourceIp: cidr }, action: draft.action };
    if (draft.authenticated !== 'any') rule.condition.authenticated = draft.authenticated === 'true';
    if (draft.action === 'require-test') {
      const first = (plugins || []).find(p => p.enabled) || (plugins || [])[0];
      rule.plugins = first ? [{ id: first.id, difficulty: first.difficulty || 'easy', required: true, weight: 1.0 }] : [];
    }
    saveRules([...rules, rule], 'Ajout de la règle ' + id).then(() => setDraft(emptyRule));
  };
  const deleteRule = (id) => {
    if (!window.confirm('Supprimer la règle « ' + id + ' » ?')) return;
    saveRules(((config && config.rules) || []).filter(r => r.id !== id), 'Suppression de la règle ' + id);
  };
  const moveRule = (id, dir) => {
    const rules = ((config && config.rules) || []).slice();
    const i = rules.findIndex(r => r.id === id), j = i + dir;
    if (i < 0 || j < 0 || j >= rules.length) return;
    [rules[i], rules[j]] = [rules[j], rules[i]];
    saveRules(rules, 'Réordonnancement des règles');
  };

  // --- Plugins de test ------------------------------------------------------
  const togglePlugin = (p) => run('plugin-' + p.id, (p.enabled ? 'Désactivation' : 'Activation') + ' du plugin ' + p.name,
    p.enabled ? api('admin/plugins/' + encodeURIComponent(p.id), { method: 'DELETE' }) : api('admin/plugins/' + encodeURIComponent(p.id) + '/enable', { method: 'POST' }),
    () => { loadPlugins(); loadConfig(); });

  // --- Alertes --------------------------------------------------------------
  const [thr, setThr] = React.useState(null);
  const [rcpt, setRcpt] = React.useState('');
  React.useEffect(() => { if (alerts) { setThr(alerts.thresholds || {}); setRcpt((alerts.recipients || []).join('\n')); } }, [alerts]);
  const saveAlerts = () => run('alerts', 'Enregistrement des alertes',
    apiJsonBody('admin/alerts', 'PUT', { thresholds: thr, recipients: rcpt.split(/\n|,/).map(s => s.trim()).filter(Boolean) }), loadAlerts);

  // --- Rendu ----------------------------------------------------------------
  const actions = (
    <>
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13, color: 'var(--text-muted)' }}>
        <StatusDot status={online ? 'success' : 'danger'} ring />{online ? 'En ligne' : 'Hors ligne'}
        {health && <span>· stockage {health.storage} · {health.plugins} plugin(s)</span>}
      </span>
      <Button variant="secondary" size="sm" icon={<I n="refresh-cw" />} onClick={loadAll}>Rafraîchir</Button>
      <Button variant="secondary" size="sm" icon={<I n="download" />} onClick={exportJson} disabled={!stats}>Exporter</Button>
    </>
  );

  const tabs = [
    { id: 'overview', label: 'Vue d\'ensemble', icon: <I n="gauge" /> },
    { id: 'rules', label: 'Règles', icon: <I n="list-filter" />, count: config ? (config.rules || []).length : undefined },
    { id: 'plugins', label: 'Plugins de test', icon: <I n="puzzle" />, count: plugins ? plugins.filter(p => p.enabled).length : undefined },
    { id: 'integrations', label: 'Intégrations', icon: <I n="plug-zap" /> },
    { id: 'alerts', label: 'Alertes', icon: <I n="bell-ring" />, count: recent ? recent.length : undefined },
  ];

  const s = stats && stats.summary;
  const kpis = s ? [
    ['Tests', s.totalTests, 'file-check'],
    ['Réussis', s.successCount, 'check-circle-2'],
    ['Échoués', s.failedCount, 'x-circle'],
    ['Taux de réussite', s.successRate, 'percent'],
    ['Tokens valides', s.validTokens, 'key-round'],
    ['Alertes récentes', recent ? recent.length : '—', 'bell-ring'],
  ] : [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Anti-bot', subtitle: 'Tests psychotechniques imposés aux accès externes — exploitation quotidienne', actions })}
      <div style={{ padding: '12px 24px 0' }}>
        <Tabs active={tab} onChange={setTab} items={tabs} />
      </div>
      <div style={{ flex: 1, overflowY: 'auto', padding: 24 }}>
        {notice && <div style={{ marginBottom: 16 }}><Banner tone={notice.tone}>{notice.msg}</Banner></div>}
        {err.health && <div style={{ marginBottom: 16 }}><Banner tone="error" title="Service anti-bot">{err.health}</Banner></div>}

        {tab === 'overview' && (
          <>
            <div style={ab.grid}>
              {kpis.map(([label, value, icon]) => (
                <div key={label} style={ab.kpi}>
                  <div style={ab.kpiLabel}><I n={icon} /> {label}</div>
                  <div style={ab.kpiValue}>{value == null ? '—' : value}</div>
                </div>
              ))}
              {!s && !err.stats && <div style={ab.muted}>Chargement…</div>}
              {err.stats && <Banner tone="warning" title="Statistiques indisponibles">{err.stats}</Banner>}
            </div>

            <div style={ab.two}>
              <div style={ab.tile}>
                <div style={ab.tileTitle}>Configuration</div>
                {config ? (
                  <table style={ab.table}><tbody>
                    <tr><td style={ab.k}>Service</td><td><Badge tone={config.enabled ? 'success' : 'danger'}>{config.enabled ? 'Actif' : 'Désactivé'}</Badge></td></tr>
                    <tr><td style={ab.k}>Mode</td><td><Badge tone={config.mode === 'monitor' ? 'warning' : 'success'}>{config.mode === 'monitor' ? 'Surveillance (aucun test imposé)' : 'Application'}</Badge></td></tr>
                    <tr><td style={ab.k}>Règles</td><td>{(config.rules || []).length}</td></tr>
                    <tr><td style={ab.k}>Validité d'un token</td><td>{Math.round((config.sessionDuration || 0) / 3600)} h</td></tr>
                    <tr><td style={ab.k}>Token lié à l'IP</td><td>{config.validateIpMatch ? 'oui' : 'non'}</td></tr>
                    <tr><td style={ab.k}>Stockage</td><td>{health ? health.storage : '—'}</td></tr>
                    <tr><td style={ab.k}>Disponibilité</td><td>{health ? Math.floor(health.uptime / 3600) + ' h ' + Math.floor((health.uptime % 3600) / 60) + ' min' : '—'}</td></tr>
                  </tbody></table>
                ) : <div style={ab.muted}>{err.config || 'Chargement…'}</div>}
              </div>

              <div style={ab.tile}>
                <div style={ab.tileTitle}>Actions</div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <Button variant="secondary" size="sm" icon={<I n="rotate-ccw" />} onClick={reloadConfig} disabled={!online || busy === 'reload'}>Recharger la configuration</Button>
                  <Button variant="secondary" size="sm" icon={<I n="eraser" />} onClick={purge} disabled={!online || busy === 'purge'}>Purger les entrées expirées</Button>
                  <Button variant="secondary" size="sm" icon={<I n="trash-2" />} onClick={resetStats} disabled={!online || busy === 'reset'}>Remettre à zéro les statistiques</Button>
                  <Button variant={config && config.enabled ? 'danger' : 'primary'} size="sm" icon={<I n="power" />} onClick={toggleEnabled} disabled={!online || !config || busy === 'enabled'}>
                    {config && config.enabled ? 'Désactiver les tests' : 'Activer les tests'}
                  </Button>
                  <Button variant="secondary" size="sm" icon={<I n="eye" />} onClick={toggleMode} disabled={!online || !config || !config.enabled || busy === 'mode'}>
                    {config && config.mode === 'monitor' ? 'Repasser en application' : 'Passer en surveillance'}
                  </Button>
                </div>
                <div style={{ ...ab.muted, marginTop: 12 }}>Journaux : Administration › Logs containers, conteneur <code>antibot</code>.</div>
              </div>
            </div>

            <div style={ab.tile}>
              <div style={ab.tileTitle}>Opérations Ansible (hors de cette vue)</div>
              <div style={ab.muted}>Le déploiement et le cycle de vie des conteneurs relèvent d'Ansible. Commandes à lancer depuis le contrôleur :</div>
              <pre style={ab.pre}>{[
                '# redémarrer / arrêter / logs / recréer',
                'ansible-playbook ansible/manage.yml --tags "restart,antibot"',
                'ansible-playbook ansible/manage.yml --tags "stop,antibot"',
                'ansible-playbook ansible/manage.yml --tags "logs,antibot"',
                'ansible-playbook ansible/manage.yml --tags "clean,antibot"',
                '# changer de backend de stockage, de version d\'image, de plages internes : inventaire puis',
                'ansible-playbook ansible/deploy-antibot.yml',
              ].join('\n')}</pre>
            </div>
          </>
        )}

        {tab === 'rules' && (
          <>
            {err.config && <Banner tone="error" title="Règles indisponibles">{err.config}</Banner>}
            <div style={ab.tile}>
              <div style={ab.tileTitle}>Règles (évaluées dans l'ordre, première correspondance gagne)</div>
              {config && (config.rules || []).length === 0 && <div style={ab.muted}>Aucune règle : tout accès non exempté est soumis au test par défaut.</div>}
              {config && (config.rules || []).length > 0 && (
                <table style={ab.table}>
                  <thead><tr><th style={ab.th}>#</th><th style={ab.th}>Identifiant</th><th style={ab.th}>Nom</th><th style={ab.th}>Sources (CIDR)</th><th style={ab.th}>Authentifié</th><th style={ab.th}>Action</th><th style={ab.th}>Plugins</th><th style={ab.th}></th></tr></thead>
                  <tbody>
                    {config.rules.map((r, i) => (
                      <tr key={r.id || i}>
                        <td style={ab.td}>{i + 1}</td>
                        <td style={ab.td}><code>{r.id}</code></td>
                        <td style={ab.td}>{r.name}</td>
                        <td style={ab.td}><code>{(r.condition && r.condition.sourceIp) || '*'}</code></td>
                        <td style={ab.td}>{r.condition && r.condition.authenticated !== undefined ? (r.condition.authenticated ? 'oui' : 'non') : 'indifférent'}</td>
                        <td style={ab.td}><Badge tone={r.action === 'bypass' ? 'neutral' : 'accent'}>{r.action === 'bypass' ? 'Exempter' : 'Exiger un test'}</Badge></td>
                        <td style={ab.td}>{(r.plugins || []).map(p => p.id + ' (' + p.difficulty + ')').join(', ') || '—'}</td>
                        <td style={{ ...ab.td, whiteSpace: 'nowrap' }}>
                          <IconButton size="sm" label="Monter" onClick={() => moveRule(r.id, -1)} disabled={i === 0}><I n="arrow-up" /></IconButton>
                          <IconButton size="sm" label="Descendre" onClick={() => moveRule(r.id, 1)} disabled={i === config.rules.length - 1}><I n="arrow-down" /></IconButton>
                          <IconButton size="sm" label="Supprimer" variant="danger" onClick={() => deleteRule(r.id)}><I n="trash" /></IconButton>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            <div style={ab.tile}>
              <div style={ab.tileTitle}>Ajouter une règle</div>
              <div style={ab.form}>
                <Input value={draft.id} onChange={e => setDraft({ ...draft, id: e.target.value })} placeholder="identifiant (ex. partenaires-vpn)" />
                <Input value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} placeholder="libellé" />
                <Input value={draft.sourceIp} onChange={e => setDraft({ ...draft, sourceIp: e.target.value })} placeholder="sources : 10.0.0.0/8,!10.5.0.0/16" />
                <Select value={draft.authenticated} onChange={e => setDraft({ ...draft, authenticated: e.target.value })} options={[{ value: 'any', label: 'Authentifié : indifférent' }, { value: 'true', label: 'Authentifié : oui' }, { value: 'false', label: 'Authentifié : non' }]} />
                <Select value={draft.action} onChange={e => setDraft({ ...draft, action: e.target.value })} options={[{ value: 'require-test', label: 'Exiger un test' }, { value: 'bypass', label: 'Exempter' }]} />
                <Button variant="primary" size="sm" icon={<I n="plus" />} onClick={addRule} disabled={!online || busy === 'rules'}>Ajouter</Button>
              </div>
              <div style={ab.muted}>Les plages internes exemptées par défaut viennent de l'inventaire (<code>pomeguac_antibot_internal_cidr</code>) ; une règle « Exiger un test » reçoit le premier plugin actif, ajustable ensuite dans l'onglet Plugins.</div>
            </div>
          </>
        )}

        {tab === 'plugins' && (
          <div style={ab.tile}>
            <div style={ab.tileTitle}>Plugins de test chargés par le service</div>
            {err.plugins && <Banner tone="error" title="Plugins indisponibles">{err.plugins}</Banner>}
            {plugins && plugins.length === 0 && <div style={ab.muted}>Aucun plugin chargé.</div>}
            {plugins && plugins.length > 0 && (
              <table style={ab.table}>
                <thead><tr><th style={ab.th}>Plugin</th><th style={ab.th}>Description</th><th style={ab.th}>Difficulté</th><th style={ab.th}>Délai</th><th style={ab.th}>État</th><th style={ab.th}></th></tr></thead>
                <tbody>
                  {plugins.map(p => (
                    <tr key={p.id}>
                      <td style={ab.td}><strong>{p.name}</strong><div style={ab.muted}><code>{p.id}</code></div></td>
                      <td style={ab.td}>{p.description}</td>
                      <td style={ab.td}>{p.difficulty || '—'}</td>
                      <td style={ab.td}>{p.timeout ? p.timeout + ' s' : '—'}</td>
                      <td style={ab.td}><Badge tone={p.enabled ? 'success' : 'neutral'}>{p.enabled ? 'Actif dans une règle' : 'Inactif'}</Badge></td>
                      <td style={ab.td}><Button variant={p.enabled ? 'ghost' : 'secondary'} size="sm" onClick={() => togglePlugin(p)} disabled={!online || busy === 'plugin-' + p.id}>{p.enabled ? 'Désactiver' : 'Activer'}</Button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div style={ab.muted}>« Actif » = présent dans au moins une règle « Exiger un test ». L'activation l'ajoute à toutes ces règles ; la désactivation l'en retire.</div>
          </div>
        )}

        {tab === 'integrations' && (
          <div style={ab.tile}>
            <div style={ab.tileTitle}>Intégrations externes (enrichissement des alertes)</div>
            {err.integrations && <Banner tone="error" title="Intégrations indisponibles">{err.integrations}</Banner>}
            {integrations && (
              <table style={ab.table}>
                <thead><tr><th style={ab.th}>Intégration</th><th style={ab.th}>Rôle</th><th style={ab.th}>État</th><th style={ab.th}>Dernières métriques</th></tr></thead>
                <tbody>
                  {integrations.map(it => (
                    <tr key={it.name}>
                      <td style={ab.td}><strong>{INTEGRATION_LABELS[it.name] || it.name}</strong></td>
                      <td style={ab.td}>{INTEGRATION_ROLES[it.name] || '—'}</td>
                      <td style={ab.td}><Badge tone={it.configured ? 'success' : 'neutral'}>{it.configured ? 'Configurée' : 'Non configurée'}</Badge></td>
                      <td style={ab.td}>{it.metrics ? <pre style={ab.preSmall}>{JSON.stringify(it.metrics, null, 1)}</pre> : <span style={ab.muted}>—</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div style={ab.muted}>Les intégrations se configurent dans l'inventaire (variables d'environnement du service) puis <code>deploy-antibot.yml</code> ; elles n'ont pas d'interrupteur ici. Le WAF Kemp (moteur OWASP) reste en amont du portail quel que soit l'état de cette liste.</div>
          </div>
        )}

        {tab === 'alerts' && (
          <>
            <div style={ab.two}>
              <div style={ab.tile}>
                <div style={ab.tileTitle}>Seuils de détection</div>
                {err.alerts && <Banner tone="error" title="Alertes indisponibles">{err.alerts}</Banner>}
                {thr && (
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 140px', gap: 8, alignItems: 'center' }}>
                    {[
                      ['failedAttempts', 'Échecs consécutifs par IP avant alerte'],
                      ['failureWindowSeconds', 'Fenêtre d\'observation des échecs (s)'],
                      ['requestsPerMinute', 'Requêtes de test par minute et par IP'],
                      ['alertCooldownSeconds', 'Silence entre deux alertes identiques (s)'],
                    ].map(([k, label]) => (
                      <React.Fragment key={k}>
                        <span style={{ fontSize: 13 }}>{label}</span>
                        <Input type="number" min="1" value={thr[k] == null ? '' : thr[k]} onChange={e => setThr({ ...thr, [k]: e.target.value })} />
                      </React.Fragment>
                    ))}
                  </div>
                )}
              </div>
              <div style={ab.tile}>
                <div style={ab.tileTitle}>Destinataires des alertes (un par ligne)</div>
                <textarea value={rcpt} onChange={e => setRcpt(e.target.value)} rows={6} style={ab.textarea} placeholder="secu@exemple.org" />
                <div style={ab.muted}>Liste vide = aucun envoi ; les alertes restent visibles ci-dessous. Le serveur SMTP est celui du portail (inventaire).</div>
                <div style={{ marginTop: 10 }}><Button variant="primary" size="sm" icon={<I n="save" />} onClick={saveAlerts} disabled={!online || !thr || busy === 'alerts'}>Enregistrer</Button></div>
              </div>
            </div>
            <div style={ab.tile}>
              <div style={ab.tileTitle}>Dernières alertes émises</div>
              {recent && recent.length === 0 && <div style={ab.muted}>Aucune alerte depuis le démarrage du service.</div>}
              {recent && recent.length > 0 && (
                <table style={ab.table}>
                  <thead><tr><th style={ab.th}>Horodatage</th><th style={ab.th}>Type</th><th style={ab.th}>IP source</th><th style={ab.th}>Détail</th></tr></thead>
                  <tbody>
                    {recent.map((a, i) => (
                      <tr key={i}>
                        <td style={ab.td}>{new Date(a.timestamp).toLocaleString()}</td>
                        <td style={ab.td}><Badge tone="danger">{ALERT_LABELS[a.type] || a.type}</Badge></td>
                        <td style={ab.td}><code>{a.sourceIp}</code></td>
                        <td style={ab.td}>{a.data ? Object.entries(a.data).map(([k, v]) => k + '=' + v).join(' · ') : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

const INTEGRATION_LABELS = { fortinet: 'FortiGate', kemp: 'Kemp LoadMaster (WAF OWASP amont)', grafana: 'Grafana' };
const INTEGRATION_ROLES = { fortinet: 'Journal pare-feu de l\'IP source', kemp: 'Détection DDoS des services virtuels', grafana: 'Métriques de charge corrélées' };
const ALERT_LABELS = { excessive_failures: 'Échecs répétés', rate_limit_exceeded: 'Cadence excessive' };

const ab = {
  grid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: 12, marginBottom: 16 },
  kpi: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '14px 16px', boxShadow: 'var(--shadow-sm)' },
  kpiLabel: { display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--text-muted)' },
  kpiValue: { fontSize: 24, fontWeight: 600, color: 'var(--text-strong)', marginTop: 4 },
  two: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 16 },
  tile: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: '18px 20px', marginBottom: 16, boxShadow: 'var(--shadow-sm)' },
  tileTitle: { fontSize: 14, fontWeight: 600, color: 'var(--text-strong)', marginBottom: 12 },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: 13 },
  th: { textAlign: 'left', padding: '6px 8px', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-muted)', fontWeight: 600, fontSize: 12 },
  td: { padding: '8px', borderBottom: '1px solid var(--border-subtle)', verticalAlign: 'top' },
  k: { padding: '6px 8px 6px 0', color: 'var(--text-muted)', width: 180 },
  muted: { fontSize: 12, color: 'var(--text-muted)', marginTop: 8 },
  form: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 8, alignItems: 'center', marginBottom: 8 },
  pre: { background: '#0B1220', color: '#CBD5E1', padding: '12px 14px', borderRadius: 'var(--radius-md)', fontFamily: 'var(--font-mono)', fontSize: 12, lineHeight: 1.6, overflowX: 'auto', marginTop: 10 },
  preSmall: { margin: 0, fontFamily: 'var(--font-mono)', fontSize: 11, whiteSpace: 'pre-wrap', maxHeight: 140, overflowY: 'auto' },
  textarea: { width: '100%', boxSizing: 'border-box', fontFamily: 'var(--font-mono)', fontSize: 13, padding: 8, border: '1px solid var(--border-default)', borderRadius: 'var(--radius-md)', background: 'var(--surface-card)', color: 'var(--text-strong)' },
};

window.AntibotAdmin = AntibotAdmin;
