/* Contenus — édition ADMIN des textes du portail + pages d'aide PAR VUE (onglet Configuration).
 * Objet " Page " (sous-objet de portail). Deux volets :
 *   - Textes : surcharge des libellés déclarés dans content-keys.js (window.t).
 *     Vide = retour au défaut codé. Persisté dans sportal_settings 'content:<viewId>'.
 *   - Pages d'aide : CRUD de pages Markdown (rendues + sanitizées côté serveur),
 *     visibles dans la section " Aide " selon des groupes (vide = tous).
 * API : /api/applications/portail/content/{viewId}/* (GET/PUT/POST/PUT/DELETE).
 */
function ContentConfig(props) {
  // L'affichage est porte par le GROUPE : on edite la vue d'une AUDIENCE
  // (une par groupe : admin, rôles, utilisateurs). L'audience est TOUJOURS
  // explicite — jamais « la mienne », qui cassait la sauvegarde et n'aidait pas
  // a savoir quelle vue on modifie.
  const [audience, setAudience] = React.useState('');
  // Audiences consultables : viewAudiences de portail-ui/config, déjà filtrées par
  // le serveur (celles de l'appelant et celles visibles de ses rôles, sans
  // hiérarchie). La restriction est aussi appliquée côté serveur à l'écriture —
  // ceci n'est que l'interface. Libellés : « Administrateurs », navSection d'un
  // rôle, sinon le nom du groupe — rien d'écrit en dur.
  const _data = (props && props.data) || {};
  const audiences = _data.viewAudiences || [];
  const _defaut = window.PortalRoles.ownAudience(_data);
  // Audience TOUJOURS explicite : la sienne par défaut (jamais vide, ce qui
  // cassait la sauvegarde). Plus d'option « la mienne » ambiguë.
  React.useEffect(() => { if (_defaut) setAudience(a => a || _defaut); }, [_defaut]);
  const libelleVue = (a) => window.PortalRoles.audienceLabel(_data, a);
  // Sans audience choisie, on n'appelle PAS le serveur (il refuserait l'ecriture) :
  // le chargement attend que la premiere audience soit fixee.
  const _q = audience ? ('?group=' + encodeURIComponent(audience)) : '';
  // `section` decide de ce que cet ecran montre. Deux entrees dans la
  // Configuration, un seul composant, parce que le stockage est commun
  // (document content:<vue>) — mais l'interface classe par TACHE, pas par
  // rangement :
  //   'display' : ce que le portail MONTRE (menus, tuiles) POUR UNE AUDIENCE —
  //               le selecteur « Vue editee » choisit laquelle.
  //   'content' : les TEXTES et pages d'aide d'une vue donnee. La, le
  //               selecteur a un sens : un texte appartient a une page.
  const section = (props && props.section) || 'content';
  const estAffichage = section === 'display';
  const { Button, Badge, Banner } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const KEYS = window.PORTAL_CONTENT_KEYS || [];

  // Vues du portail utilisateur
  const VIEWS = [
    { id: 'applications', label: 'Applications' },
    { id: 'connexions-distantes', label: 'Connexions distantes' },
    { id: 'mes-identifiants', label: 'Mes identifiants' },
    { id: 'mes-fichiers', label: 'Mes fichiers (drive)' },
    { id: 'profil-keycloak', label: 'Profil Keycloak' },
    { id: 'bastion-ephemere', label: 'Navigateur confiné' },
    { id: 'aide', label: 'Aide (Pages globales)' },
    { id: 'changelog', label: 'Nouveautés (correspondants)' },
  ];

  // Vue initiale : celle demandee par le bouton « Modifier » d'une page
  // (window.__configTarget, consommee une fois), sinon Applications.
  const [viewId, setViewId] = React.useState(
    (window.__configTarget && window.__configTarget.view) || 'applications');
  const [tab, setTab] = React.useState(estAffichage ? 'affichage' : 'textes');
  const [notice, setNotice] = React.useState(null);

  // ---- Masquage (par vue) ----
  // Ce que la page AFFICHE est une propriete du portail, pas du catalogue :
  // /api/catalogue est une projection en lecture seule des `Application`, il ne
  // porte aucun etat. Masquer ne ferme aucun acces — l'URL reste joignable, la
  // barriere est HAProxy et Keycloak. Pour retirer une application pour de bon,
  // c'est l'inventaire qu'on corrige.
  // Entrees de navigation masquables (jamais l'Administration : elle est deja
  // reservee aux admins cote securite).
  const MENUS = [
    { id: 'connections', label: 'Connexions distantes' },
    { id: 'credentials', label: 'Mes identifiants' },
    { id: 'mesfichiers', label: 'Mes fichiers (drive)' },
    { id: 'userinfo', label: 'Profil Keycloak' },
    { id: 'bastion', label: 'Navigateur confiné' },
  ];
  const [pres, setPres] = React.useState({ hidden: [], labels: {}, order: [], descriptions: {} });
  const [catalogue, setCatalogue] = React.useState([]);
  const [hSaving, setHSaving] = React.useState(false);
  const [snapshot, setSnapshot] = React.useState(null);
  const [failed, setFailed] = React.useState(false);
  const ready = !!snapshot && snapshot.group === audience;
  const dirty = ready && snapshot.value !== pres;
  const leave = window.useDraftGuard(props.leaveGuard, dirty, hSaving);
  const editable = ready && snapshot.canEdit;
  const presentation = r => ({
    hidden: r.hidden || [], labels: r.labels || {}, order: r.order || [], descriptions: r.descriptions || {},
  });
  const admin = _data.isAdmin;
  React.useEffect(() => {
    if (!estAffichage || !audience) return;
    let current = true;
    setSnapshot(null); setFailed(false); setNotice(null);
    Promise.all([
      window.PortalAPI.apiJson(`/api/applications/portail/content/${viewId}/presentation${_q}`),
      window.PortalAPI.apiJson('/api/catalogue' + (admin ? _q : '')),
    ]).then(([r, c]) => {
      if (!current) return;
      if (r.group !== audience || !Array.isArray(c.links)) throw new Error('Vue incohérente');
      const value = presentation(r);
      setPres(value); setCatalogue(c.links);
      setSnapshot({ group: audience, canEdit: r.canEdit === true, value });
    }).catch(() => { if (current) setFailed(true); });
    return () => { current = false; };
  }, [estAffichage, viewId, audience, admin, props.refresh]);
  const toggleHidden = (id) => setPres(p => ({ ...p, hidden: p.hidden.indexOf(id) !== -1 ? p.hidden.filter(x => x !== id) : [...p.hidden, id] }));
  const setLabel = (id, v) => setPres(p => ({ ...p, labels: { ...p.labels, [id]: v } }));
  const setDescription = (id, v) => setPres(p => ({ ...p, descriptions: { ...p.descriptions, [id]: v } }));
  // L'ordre se saisit comme un rang ; on le materialise en liste d'ids triee.
  const ordonne = (ids) => setPres(p => ({ ...p, order: ids }));
  const rangDe = (id) => { const i = pres.order.indexOf(id); return i === -1 ? '' : i + 1; };
  const setRang = (id, v) => {
    const n = parseInt(v, 10);
    const sans = pres.order.filter(x => x !== id);
    if (!n || n < 1) return ordonne(sans);
    sans.splice(Math.min(n - 1, sans.length), 0, id);
    ordonne(sans);
  };
  const saveHidden = () => {
    if (!editable || hSaving || !dirty) return;
    setHSaving(true); setNotice(null);
    window.PortalAPI.api(`/api/applications/portail/content/${viewId}/presentation${_q}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(pres) })
      .then(r => r.json().then(b => ({ ok: r.ok, b })))
      .then(({ ok, b }) => {
        setHSaving(false);
        if (ok && b.group === audience) {
          const value = presentation(b);
          setPres(value); setSnapshot({ ...snapshot, value });
          setNotice({ tone: 'success', msg: 'Affichage enregistré pour ' + libelleVue(audience) + '.' });
          if (window.__reloadPortal) window.__reloadPortal();
        }
        else setNotice({ tone: 'danger', msg: (b && b.error) || "Échec de l'enregistrement." });
      })
      .catch(() => { setHSaving(false); setNotice({ tone: 'danger', msg: "Échec de l'enregistrement." }); });
  };

  // ---- Textes (par vue) ----
  const [texts, setTexts] = React.useState(null);     // map overrides (null = pas chargé)
  const [tSaving, setTSaving] = React.useState(false);
  const [textsFailed, setTextsFailed] = React.useState(false);
  React.useEffect(() => {
    if (estAffichage) return;
    let current = true;
    setTexts(null); setTextsFailed(false);
    window.PortalAPI.apiJson(`/api/applications/portail/content/${viewId}/texts`)
      .then(r => { if (current) setTexts(r.texts || {}); })
      .catch(() => { if (current) setTextsFailed(true); });
    return () => { current = false; };
  }, [viewId, estAffichage]);
  const setOne = (k, v) => setTexts(t => ({ ...(t || {}), [k]: v }));
  const saveTexts = () => {
    // On n'envoie que les overrides non vides (vide = retour au défaut).
    const clean = {};
    Object.keys(texts || {}).forEach(k => { const v = (texts[k] || '').trim(); if (v) clean[k] = texts[k]; });
    const force = Object.keys(clean).length === 0;
    if (force && !window.confirm('Effacer tous les textes personnalisés de cette vue ?')) return;
    setTSaving(true); setNotice(null);
    window.PortalAPI.api(`/api/applications/portail/content/${viewId}/texts`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ texts: clean, force }) })
      .then(r => r.json().then(b => ({ ok: r.ok, b })))
      .then(({ ok, b }) => {
        setTSaving(false);
        if (ok) { setTexts(b.texts || {}); setNotice({ tone: 'success', msg: "Textes enregistrés. Rechargez une page pour voir l'effet." }); if (window.__reloadPortal) window.__reloadPortal(); }
        else setNotice({ tone: 'danger', msg: (b && b.error) || "Échec de l'enregistrement." });
      })
      .catch(() => { setTSaving(false); setNotice({ tone: 'danger', msg: "Échec de l'enregistrement." }); });
  };

  // ---- Pages d'aide (par vue) ----
  const pageRequest = React.useRef(0);
  const [pages, setPages] = React.useState(null);
  const [edit, setEdit] = React.useState(null);       // page en édition (objet) ou null
  const [isNew, setIsNew] = React.useState(false);
  const [pSaving, setPSaving] = React.useState(false);
  const loadPages = React.useCallback(() => {
    const seq = ++pageRequest.current;
    window.PortalAPI.apiJson(`/api/applications/portail/content/${viewId}/help-pages`)
      .then(r => { if (seq === pageRequest.current) setPages(r.pages || []); })
      .catch(() => {
        if (seq === pageRequest.current) setNotice({ tone: 'danger', msg: 'Lecture des pages impossible.' });
      });
  }, [viewId]);
  const newPage = () => { setIsNew(true); setEdit({ slug: '', title: '', body_md: '', groups: [], order: (pages ? pages.length + 1 : 1) * 10, enabled: true }); };
  const openPage = (slug) => {
    const seq = ++pageRequest.current;
    window.PortalAPI.apiJson(`/api/applications/portail/content/${viewId}/help-pages/${encodeURIComponent(slug)}`)
      .then(p => { if (seq !== pageRequest.current) return; setIsNew(false); setEdit({ slug: p.slug, title: p.title || '', body_md: p.body_md || '', groups: p.groups || [], order: p.order || 0, enabled: p.enabled !== false }); })
      .catch(() => setNotice({ tone: 'danger', msg: 'Chargement de la page impossible.' }));
  };
  const savePage = () => {
    if (!edit) return;
    const url = isNew ? `/api/applications/portail/content/${viewId}/help-pages` : `/api/applications/portail/content/${viewId}/help-pages/${encodeURIComponent(edit.slug)}`;
    const method = isNew ? 'POST' : 'PUT';
    setPSaving(true); setNotice(null);
    window.PortalAPI.api(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(edit) })
      .then(r => r.json().then(b => ({ ok: r.ok, b })))
      .then(({ ok, b }) => {
        setPSaving(false);
        if (ok) { setEdit(null); loadPages(); setNotice({ tone: 'success', msg: 'Page enregistrée.' }); }
        else setNotice({ tone: 'danger', msg: (b && b.error) || 'Échec.' });
      })
      .catch(() => { setPSaving(false); setNotice({ tone: 'danger', msg: 'Échec.' }); });
  };
  const delPage = (slug) => {
    if (!window.confirm("Supprimer la page « " + slug + " » ?")) return;
    window.PortalAPI.api(`/api/applications/portail/content/${viewId}/help-pages/${encodeURIComponent(slug)}`, { method: 'DELETE' })
      .then(r => { if (r.ok) { loadPages(); setNotice({ tone: 'neutral', msg: 'Page supprimée.' }); } else setNotice({ tone: 'danger', msg: 'Suppression impossible.' }); });
  };

  React.useEffect(() => { if (!estAffichage) loadPages(); }, [estAffichage, loadPages]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); }, [tab, texts, pages, edit, notice, catalogue]);

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 14, gap: 12, flexWrap: 'wrap' }}>
        <div style={{ fontSize: 13, color: 'var(--text-muted)', maxWidth: 640 }}>
          {estAffichage
            ? <>Réglez <strong>ce que voit une audience</strong> : les entrées de navigation proposées aux utilisateurs, et les tuiles de l'accueil — visibilité, libellé affiché, ordre. L'affichage est porté par le <strong>groupe</strong> : un groupe, une vue, jamais une fusion. Rien ici ne ferme un accès : la barrière reste HAProxy et Keycloak.</>
            : <>Modifiez les <strong>libellés</strong> du portail et gérez des <strong>pages d'aide</strong> par vue — sans redéploiement. Un texte vide revient au défaut du code.</>}
        </div>
            {estAffichage && audiences.length > 0 && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span style={{ fontSize: 13, fontWeight: 600 }}>Audience</span>
                <select value={audience} disabled={hSaving} onChange={e => { if (leave()) setAudience(e.target.value); }}
                  style={{ padding: '6px 10px', borderRadius: 6, border: '1px solid var(--accent)',
                           background: 'var(--surface-app)', color: 'var(--text-strong)', fontSize: 13, fontWeight: 600 }}>
                  {audiences.map(a => <option key={a} value={a}>{libelleVue(a)}</option>)}
                </select>
              </div>
            )}
      </div>

      {/* Selecteur de PORTEE : il ne concerne que les textes et les pages
          d'aide, qui appartiennent a une vue precise. Absent de l'onglet
          Affichage, ou il n'y a rien a choisir — on regle le portail. */}
      {!estAffichage && (      <div style={{ marginBottom: 16, display: 'flex', gap: 12, alignItems: 'flex-end' }}>
        <div>
          <label style={{ fontSize: 12, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', display: 'block', marginBottom: 6 }}>Vue</label>
          <select value={viewId} disabled={tSaving || pSaving} onChange={e => {
            if (edit && !window.confirm('Quitter la page en cours de rédaction ?')) return;
            pageRequest.current++;
            setEdit(null); setPages(null); setTexts(null); setNotice(null); setViewId(e.target.value);
          }} style={{ padding: '7px 10px', borderRadius: 6, border: '1px solid var(--border-default)', background: 'var(--surface-app)', color: 'var(--text-strong)', fontSize: 13, maxWidth: 280 }}>
            {VIEWS.map(v => <option key={v.id} value={v.id}>{v.label}</option>)}
          </select>
        </div>
      </div>)}

      {notice && <div style={{ marginBottom: 14 }}><Banner tone={notice.tone} title={notice.tone === 'danger' ? 'Erreur' : 'OK'}>{notice.msg}</Banner></div>}

      <div style={cc.tabs}>
        {(estAffichage ? [['affichage', 'Affichage', 'eye-off', pres.hidden.length]] : [['textes', 'Textes', 'text-cursor-input', KEYS.length], ['aide', "Pages d'aide", 'book-open', pages ? pages.length : 0]]).map(([id, label, icon, n]) => (
          <button key={id} onClick={() => setTab(id)} style={{ ...cc.tab, ...(tab === id ? cc.tabOn : {}) }}>
            <I n={icon} style={{ width: 15, height: 15 }} />{label}<span style={cc.tabCount}>{n}</span>
          </button>
        ))}
      </div>

      {/* ===== AFFICHAGE : montrer, renommer, ordonner ===== */}
      {tab === 'affichage' && !ready && <div role="status">
        {failed ? 'Lecture impossible. Cliquez sur Rafraîchir pour réessayer.' :
          audience ? 'Chargement de la vue…' : 'Aucune audience disponible.'}
      </div>}
      {tab === 'affichage' && ready && (
        <div>
          <div style={{ ...cc.card, padding: 14, marginBottom: 12 }} role="status">
            <strong>{libelleVue(audience)}</strong> · {!editable ? 'Lecture seule' : dirty ? 'Modifications en attente' : 'Modification autorisée'}
            <div style={{ marginTop: 6, fontSize: 13 }}>
              {admin ? 'Tuiles servies à ce groupe seul. Les droits des autres groupes restent cumulés.'
                : 'La liste des tuiles est limitée à votre catalogue personnel.'}
              {!editable && ' Cette vue est en dehors de votre périmètre d’écriture.'}
            </div>
          </div>
          <div style={{ fontSize: 12.5, color: 'var(--text-muted)', marginBottom: 12, maxWidth: 680 }}>
            Ce que <strong>cette page</strong> montre, sous quel nom, avec quelle description et dans quel
            ordre. Ces propriétés d'affichage du portail ne modifient aucune application. Décocher ne ferme
            aucun accès : l'URL reste joignable, l'accès est décidé par HAProxy et Keycloak. Un libellé ou
            une description vide revient à celle de l'inventaire, un rang vide place l'élément à la suite.
            Pour retirer une application pour de bon, on la retire de l'<strong>inventaire</strong> et on
            redéploie.
            <br /><br />
            Pour ajouter une icône devant le nom (ex. marquer une application expérimentale), préfixer le
            libellé par <code>:nom-icone:</code> — exemple : <code>:flask-conical: LinShare (test)</code>.
            Noms d'icônes disponibles : <a href="https://lucide.dev/icons/" target="_blank" rel="noopener noreferrer">lucide.dev/icons</a>.
          </div>
          <div style={{ marginBottom: 12 }}>
            {editable && <Button variant="primary" icon={<I n="save" />} onClick={saveHidden} disabled={hSaving || !dirty}>
              {hSaving ? 'Enregistrement…' : 'Enregistrer'}
            </Button>}
          </div>
          <fieldset disabled={!editable || hSaving} style={{ border: 0, margin: 0, padding: 0, minWidth: 0 }}>
          {/* Menus « Mon compte » — meme liste `hidden`, un id de menu ne peut pas
              entrer en collision avec un id d'application. Les admins les voient
              toujours, sinon ils ne pourraient plus les remettre. */}
          <div style={{ ...cc.card, marginBottom: 16 }}>
            <div style={{ padding: '10px 14px', borderBottom: '1px solid var(--border-subtle)', fontSize: 12.5, color: 'var(--text-muted)' }}>
              <strong>Menus « Mon compte »</strong> — décochez ceux que les utilisateurs ne doivent pas voir dans la navigation. Les administrateurs les gardent.
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16, padding: '12px 14px' }}>
              {MENUS.map(m => (
                <label key={m.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 7, fontSize: 13, color: 'var(--text-body)', cursor: 'pointer' }}>
                  <input type="checkbox" checked={pres.hidden.indexOf(m.id) === -1} onChange={() => toggleHidden(m.id)} />
                  {m.label}
                </label>
              ))}
            </div>
          </div>

          {catalogue.length === 0 && <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>Aucune tuile dans ce catalogue.</div>}
          {catalogue.length > 0 && (
            <div style={{ ...cc.card, overflowX: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead><tr>
                  <th style={{ ...cc.th, width: 60 }}>Montrer</th>
                  <th style={cc.th}>Application (inventaire)</th>
                  <th style={cc.th}>Libellé affiché</th>
                  <th style={cc.th}>Description affichée</th>
                  <th style={{ ...cc.th, width: 70 }}>Rang</th>
                </tr></thead>
                <tbody>
                  {catalogue.map(l => {
                    const masque = pres.hidden.indexOf(l.id) !== -1;
                    return (
                      <tr key={l.id} style={{ opacity: masque ? 0.5 : 1 }}>
                        <td style={cc.td}><input type="checkbox" checked={!masque} onChange={() => toggleHidden(l.id)} /></td>
                        <td style={cc.td}>
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                            <I n={l.icon || 'link'} style={{ width: 15, height: 15, color: 'var(--text-muted)' }} />
                            {l.label}
                          </span>
                        </td>
                        <td style={cc.td}>
                          <input value={pres.labels[l.id] || ''} placeholder={l.label}
                            onChange={e => setLabel(l.id, e.target.value)}
                            style={{ padding: '5px 8px', borderRadius: 6, border: '1px solid var(--border-default)', background: 'var(--surface-app)', color: 'var(--text-strong)', fontSize: 13, width: '100%', boxSizing: 'border-box' }} />
                        </td>
                        <td style={cc.td}>
                          <input value={pres.descriptions[l.id] || ''} placeholder={l.description || ''}
                            onChange={e => setDescription(l.id, e.target.value)}
                            style={{ padding: '5px 8px', borderRadius: 6, border: '1px solid var(--border-default)', background: 'var(--surface-app)', color: 'var(--text-strong)', fontSize: 13, width: '100%', boxSizing: 'border-box' }} />
                        </td>
                        <td style={cc.td}>
                          <input type="number" min="1" value={rangDe(l.id)}
                            onChange={e => setRang(l.id, e.target.value)}
                            style={{ padding: '5px 8px', borderRadius: 6, border: '1px solid var(--border-default)', background: 'var(--surface-app)', color: 'var(--text-strong)', fontSize: 13, width: 56 }} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          </fieldset>
        </div>
      )}

      {/* ===== TEXTES ===== */}
      {tab === 'textes' && (
        <div>
          {textsFailed && <Banner tone="danger" title="Lecture des textes impossible">Enregistrement suspendu.</Banner>}
          {!textsFailed && texts === null && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement…</div>}
          {texts !== null && KEYS.length === 0 && <div style={cc.empty}>Aucune zone déclarée (content-keys.js).</div>}
          {texts !== null && KEYS.length > 0 && (
            <React.Fragment>
              <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 12 }}>
                <Button variant="primary" icon={<I n="save" />} onClick={saveTexts} disabled={tSaving}>{tSaving ? 'Enregistrement…' : 'Enregistrer les textes'}</Button>
              </div>
              {Object.entries(KEYS.reduce((acc, k) => { (acc[k.group || 'Divers'] = acc[k.group || 'Divers'] || []).push(k); return acc; }, {})).map(([grp, items]) => (
                <div key={grp} style={{ ...cc.card, marginBottom: 14 }}>
                  <div style={cc.grpHead}>{grp}</div>
                  {items.map(k => (
                    <div key={k.key} style={cc.row}>
                      <div style={{ flex: '0 0 240px', minWidth: 200 }}>
                        <div style={{ fontSize: 13, color: 'var(--text-body)', fontWeight: 600 }}>{k.label}</div>
                        <div style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text-faint)' }}>{k.key}</div>
                      </div>
                      <input value={(texts[k.key] != null ? texts[k.key] : '')} placeholder={k.def}
                        onChange={e => setOne(k.key, e.target.value)} style={cc.input} />
                      {texts[k.key] ? <Badge tone="accent">surchargé</Badge> : <Badge tone="neutral">défaut</Badge>}
                    </div>
                  ))}
                </div>
              ))}
              <div style={{ fontSize: 12, color: 'var(--text-faint)', marginTop: 6 }}>Le <em>placeholder</em> grisé montre le texte par défaut. Videz un champ pour y revenir.</div>
            </React.Fragment>
          )}
        </div>
      )}

      {/* ===== PAGES D'AIDE ===== */}
      {tab === 'aide' && (
        <div>
          {edit ? (
            <div style={cc.card}>
              <div style={cc.grpHead}>{isNew ? "Nouvelle page d'aide" : 'Modifier : ' + edit.slug}</div>
              <div style={{ padding: 14, display: 'grid', gap: 12 }}>
                <label style={cc.field}><span style={cc.lbl}>Titre</span>
                  <input value={edit.title} onChange={e => setEdit({ ...edit, title: e.target.value })} style={cc.input} /></label>
                <label style={cc.field}><span style={cc.lbl}>Slug (URL)</span>
                  <input value={edit.slug} disabled={!isNew} onChange={e => setEdit({ ...edit, slug: e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '-') })}
                    style={{ ...cc.input, fontFamily: 'var(--font-mono)', opacity: isNew ? 1 : 0.6 }} placeholder="premiers-pas" /></label>
                <label style={cc.field}><span style={cc.lbl}>Groupes (vide = tous)</span>
                  <input value={(edit.groups || []).join(', ')} onChange={e => setEdit({ ...edit, groups: e.target.value.split(',').map(s => s.trim()).filter(Boolean) })}
                    style={cc.input} placeholder="Nom du groupe (vide = tous les utilisateurs)" /></label>
                <div style={{ display: 'flex', gap: 16, alignItems: 'center' }}>
                  <label style={cc.field}><span style={cc.lbl}>Ordre</span>
                    <input type="number" value={edit.order} onChange={e => setEdit({ ...edit, order: parseInt(e.target.value, 10) || 0 })} style={{ ...cc.input, width: 80 }} /></label>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 7, fontSize: 13, marginTop: 18 }}>
                    <input type="checkbox" checked={edit.enabled !== false} onChange={e => setEdit({ ...edit, enabled: e.target.checked })} />Active</label>
                </div>
                <label style={cc.field}><span style={cc.lbl}>Contenu (Markdown)</span>
                  <textarea value={edit.body_md} onChange={e => setEdit({ ...edit, body_md: e.target.value })} rows={14}
                    style={{ ...cc.input, fontFamily: 'var(--font-mono)', fontSize: 12.5, resize: 'vertical' }} placeholder="# Titre&#10;&#10;Texte en **Markdown**…" /></label>
                <div style={{ display: 'flex', gap: 8 }}>
                  <Button variant="primary" icon={<I n="save" />} onClick={savePage} disabled={pSaving || !edit.title || !edit.slug}>{pSaving ? 'Enregistrement…' : 'Enregistrer'}</Button>
                  <Button variant="secondary" onClick={() => setEdit(null)}>Annuler</Button>
                </div>
              </div>
            </div>
          ) : (
            <React.Fragment>
              <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 12 }}>
                <Button variant="primary" icon={<I n="plus" />} onClick={newPage}>Nouvelle page</Button>
              </div>
              {pages === null && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement…</div>}
              {pages !== null && pages.length === 0 && <div style={cc.empty}><I n="book-open" style={{ width: 34, height: 34, color: 'var(--text-faint)' }} /><div style={{ color: 'var(--text-muted)', fontWeight: 600 }}>Aucune page d'aide</div></div>}
              {pages !== null && pages.length > 0 && (
                <div style={cc.card}>
                  <table style={cc.table}>
                    <thead><tr><th style={cc.th}>Titre</th><th style={cc.th}>Slug</th><th style={cc.th}>Groupes</th><th style={{ ...cc.th, width: 60 }}>Ordre</th><th style={{ ...cc.th, width: 60 }}>Active</th><th style={{ ...cc.th, width: 90 }}></th></tr></thead>
                    <tbody>
                      {pages.map(p => (
                        <tr key={p.slug} style={{ opacity: p.enabled !== false ? 1 : 0.5 }}>
                          <td style={cc.td}>{p.title}</td>
                          <td style={cc.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--text-faint)' }}>{p.slug}</span></td>
                          <td style={cc.td}>{(p.groups && p.groups.length) ? p.groups.map(g => <Badge key={g} tone="neutral">{g}</Badge>) : <span style={{ color: 'var(--text-faint)', fontSize: 12 }}>tous</span>}</td>
                          <td style={cc.td}>{p.order || 0}</td>
                          <td style={cc.td}>{p.enabled !== false ? '✓' : '—'}</td>
                          <td style={cc.td}>
                            <button title="Modifier" onClick={() => openPage(p.slug)} style={cc.iconBtn}><I n="pencil" style={{ width: 15, height: 15 }} /></button>
                            <button title="Supprimer" onClick={() => delPage(p.slug)} style={cc.iconBtn}><I n="trash-2" style={{ width: 15, height: 15 }} /></button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </React.Fragment>
          )}
        </div>
      )}
    </div>
  );
}

const cc = {
  tabs: { display: 'inline-flex', gap: 2, marginBottom: 16, background: 'var(--surface-sunken)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', padding: 3 },
  tab: { display: 'inline-flex', alignItems: 'center', gap: 7, padding: '7px 14px', border: 0, background: 'transparent', color: 'var(--text-muted)', fontSize: 13, fontWeight: 600, borderRadius: 'var(--radius-md)', cursor: 'pointer' },
  tabOn: { background: 'var(--surface-card)', color: 'var(--text-strong)', boxShadow: 'var(--shadow-sm)' },
  tabCount: { fontSize: 11, fontWeight: 700, padding: '1px 7px', borderRadius: 10, background: 'var(--surface-app)', color: 'var(--text-faint)' },
  card: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', boxShadow: 'var(--shadow-sm)' },
  grpHead: { padding: '9px 14px', borderBottom: '1px solid var(--border-subtle)', fontSize: 12.5, fontWeight: 700, color: 'var(--text-body)', background: 'var(--surface-sunken)' },
  row: { display: 'flex', alignItems: 'center', gap: 12, padding: '9px 14px', borderBottom: '1px solid var(--border-subtle)' },
  field: { display: 'flex', flexDirection: 'column', gap: 4 },
  lbl: { fontSize: 12, fontWeight: 600, color: 'var(--text-muted)' },
  input: { padding: '7px 10px', borderRadius: 6, border: '1px solid var(--border-default)', background: 'var(--surface-app)', color: 'var(--text-strong)', fontSize: 13, width: '100%', boxSizing: 'border-box' },
  table: { width: '100%', borderCollapse: 'collapse' },
  th: { textAlign: 'left', padding: '9px 12px', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)' },
  td: { padding: '8px 12px', borderBottom: '1px solid var(--border-subtle)', fontSize: 13, verticalAlign: 'middle' },
  iconBtn: { border: 0, background: 'transparent', color: 'var(--text-faint)', cursor: 'pointer', display: 'inline-flex', padding: 4 },
  empty: { display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8, padding: '40px 0', textAlign: 'center', color: 'var(--text-muted)' },
};

window.ContentConfig = ContentConfig;
