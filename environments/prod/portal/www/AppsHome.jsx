/* Hero 1 — Accueil : grille d'applications avec recherche, survol, état vide,
   et bascule Grille / Liste (variante esthétique à trancher). */
function AppsHome(props) {
  const { Card, Input, Badge, Banner , Select } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  // Icone dans le TITRE, pilotee depuis Configuration > Affichage (renommage) :
  // un libelle prefixe ":nom-icone:" (ex. ":flask-conical: LinShare (test)")
  // affiche l'icone Lucide correspondante devant le nom. Aucun champ inventaire
  // ni redeploiement necessaire -- juste le champ libelle deja editable par les
  // correspondants/admins. Marqueur absent -> rendu inchange (texte seul).
  const parseTitleIcon = (name) => {
    const m = /^:([a-z0-9-]+):\s*(.*)$/.exec(name || '');
    return m ? { icon: m[1], text: m[2] } : { icon: null, text: name };
  };
  const TitleWithIcon = ({ name, style }) => {
    const { icon, text } = parseTitleIcon(name);
    return (
      <span style={style}>
        {icon && <I n={icon} style={{ marginRight: 5, verticalAlign: '-2px' }} />}
        {text}
      </span>
    );
  };
  const [q, setQ] = React.useState('');
  const [view, setView] = React.useState('grid');
  const [linkApps, setLinkApps] = React.useState(null);  // projection de l'inventaire (/api/catalogue)
  const [pres, setPres] = React.useState({ hidden: [], labels: {}, order: [], descriptions: {} });  // affichage de CETTE page
  const [launchErr, setLaunchErr] = React.useState(null);
  // Application en cours de lancement (son id) : le navigateur jetable met
  // quelques secondes a demarrer, l'utilisateur doit le VOIR.
  const [launching, setLaunching] = React.useState(null);
  // Vue regardee (audience). Un admin/correspondant peut basculer sur une vue
  // « d'en dessous » pour TESTER ce que verront ces utilisateurs. REGARDER n'ouvre
  // aucun acces : l'autorisation reste verifiee par le serveur. La vue est
  // TOUJOURS explicite (jamais « la mienne » ambigue).
  const [vue, setVue] = React.useState('');
  const data = props.data;
  const libelleVue = (a) => window.PortalRoles.audienceLabel(data, a);

  // Source = /api/catalogue : la projection des `Application` de l'inventaire,
  // deja filtree COTE SERVEUR sur les groupes de l'utilisateur.
  //
  // Ce que CETTE page affiche — masquage, libelles, ordre — vient d'ailleurs, et
  // c'est voulu : ce sont des proprietes du portail (une `Application` qui possede
  // ses donnees), pas du catalogue (une projection en lecture seule). Masquer ne
  // ferme aucun acces : l'URL reste joignable, la barriere est HAProxy et Keycloak.
  React.useEffect(() => {
    // Vue d'une AUDIENCE explicite (le serveur tolere l'absence pour le GET, mais
    // on veut savoir laquelle on regarde). Attendre que la vue soit fixee.
    if (vue) {
      window.PortalAPI && window.PortalAPI.apiJson('/api/applications/portail/content/applications/presentation?group=' + encodeURIComponent(vue))
        .then(r => setPres({ hidden: r.hidden || [], labels: r.labels || {}, order: r.order || [], descriptions: r.descriptions || {} }))
        .catch(() => setPres({ hidden: [], labels: {}, order: [], descriptions: {} }));
    }
    window.PortalAPI && window.PortalAPI.apiJson('/api/catalogue')
      .then(r => setLinkApps((r.links || []).map(l => ({
        id: l.id,
        // La description de l'inventaire (l.description) prime : c'est le texte
        // ecrit specifiquement pour CETTE application (ex. "Bastion RDP/SSH/VNC").
        // Repli sur un libelle generique par type UNIQUEMENT quand elle est vide
        // (liens libres notamment). Avant ce correctif, le libelle generique
        // ecrasait TOUJOURS la vraie description, meme quand elle existait.
        name: l.label,
        desc: l.description || ({ guacamole: 'Connexion distante', bastion: 'Navigateur confiné', oidc: 'Application', rdweb: 'RemoteApp', proxysite: 'Site proxifié' })[l.type] || 'Lien',
        icon: l.icon || 'link', url: l.url, tone: 'accent', type: l.type, ref: l.ref,
      }))))
      .catch(() => setLinkApps([]));
  }, [vue]);

  // Audiences proposees : viewAudiences de portail-ui/config, deja filtrees par
  // le serveur (les siennes et celles visibles de ses roles, sans hierarchie).
  // Vue par defaut = LA SIENNE, toujours explicite.
  const audiences = data.viewAudiences || [];
  const maVue = window.PortalRoles.ownAudience(data);
  React.useEffect(() => { if (maVue) setVue(v => v || maVue); }, [maVue]);

  // 3 methodes de la vue sur les proprietes de sa page : masquer, renommer,
  // reordonner. Un id absent de `order` passe apres ceux qui y figurent, dans
  // l'ordre rendu par le catalogue.
  const tous = (linkApps && linkApps.length) ? linkApps : (data.apps || []);
  const rang = (a) => { const i = pres.order.indexOf(a.id); return i === -1 ? 9999 : i; };
  const apps = tous
    .filter(a => pres.hidden.indexOf(a.id) === -1)
    .map(a => (pres.labels[a.id] || pres.descriptions[a.id])
      ? { ...a, name: pres.labels[a.id] || a.name, desc: pres.descriptions[a.id] || a.desc }
      : a)
    .sort((x, y) => rang(x) - rang(y));
  const filtered = apps.filter(a => (a.name + ' ' + (a.desc || '')).toLowerCase().includes(q.toLowerCase()));

  // Groupement en catégories : les « sites proxifiés » (intranet, pharmsap…) dans
  // leur propre section. En-têtes affichés uniquement s'il y a plus d'une
  // catégorie (sinon liste plate, comme avant).
  const catOf = (t) => t === 'proxysite' ? 'Applications proxifiées' : 'Applications';
  const CAT_ORDER = ['Applications', 'Applications proxifiées'];
  const byCat = {};
  filtered.forEach(a => { const c = catOf(a.type); (byCat[c] = byCat[c] || []).push(a); });
  const cats = CAT_ORDER.filter(c => byCat[c]);
  const showHeadings = cats.length > 1;

  // Ouverture : URL -> nouvel onglet ; connexion Guacamole / bastion -> launch.
  // L'accès reste enforce par la source (ex. 403 = pas de droit Guacamole sur
  // la connexion). On affiche l'erreur au lieu de planter.
  const launch = (app) => {
    setLaunchErr(null);
    // ORDRE SIGNIFICATIF : le TYPE decide avant l'URL. Une application lancee
    // (bastion, connexion Guacamole) porte quand meme une URL — celle du site ou
    // l'utilisateur atterrit — et la tester d'abord la rendrait injoignable.
    let call = null;
    if (app.type === 'guacamole' && app.ref) {
      const cid = Number(String(app.ref).split(':').pop());
      call = window.PortalAPI.api('/api/sessions', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ connection_id: cid }) });
    } else if (app.type === 'bastion') {
      // Libre-service : je cree (ou relance) MON navigateur. Pas /launch, qui
      // n'ouvre qu'une affectation posee par un admin.
      // La tuile apporte SA cible : le portail porte plusieurs applications de ce
      // type (l'intranet, Webfor v2...). Le serveur la valide contre les domaines
      // autorises — sans quoi l'endpoint deviendrait un ouvre-tout.
      call = window.PortalAPI.api('/api/applications/bastion/self-launch', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(app.url ? { url: app.url } : {}),
      });
    }
    if (!call) {
      if (app.url) { window.open(app.url, '_blank', 'noopener'); return; }
      setLaunchErr('Lien non lançable (cible manquante).');
      return;
    }

    // L'adresse n'existe pas avant le clic : le navigateur jetable est cree a la
    // demande (demarrage d'un conteneur = quelques secondes) et son URL porte un
    // jeton a usage unique. On ouvre donc l'onglet TOUT DE SUITE, tant qu'on est
    // dans le geste de l'utilisateur — un window.open differe serait bloque comme
    // popup — puis on l'amene a destination quand la reponse arrive.
    //
    // Bastion (self-service) : NOM DE FENETRE STABLE, pas '_blank'. Le modele est
    // 1 seul navigateur confine par user (self-launch reutilise toujours la meme
    // session) : cibler un nom fixe fait que le 2e clic (et les suivants) navigue
    // dans l'onglet DEJA ouvert au lieu de tenter d'en ouvrir un nouveau — sans
    // quoi le popup-blocker laisse passer le 1er window.open() (dans le geste de
    // clic) mais bloque les suivants, sans retour visible (l'onglet vide se
    // referme silencieusement sur l'echec du fallback async).
    // noopener CASSE la reutilisation par nom (verifie sur MDN Window/open) :
    // avec noopener, un nom non-vide est traite comme '_blank' -> nouvelle
    // fenetre a CHAQUE appel, quel que soit le nom. D'ou l'empilement d'onglets
    // vides observe : chaque clic croyait reutiliser 'navigateur_confine' mais
    // en ouvrait un nouveau a chaque fois. Pas de noopener pour le bastion.
    //
    // Guacamole (_blank) : meme piege sous une autre forme. window.open() AVEC
    // noopener renvoie toujours null (aucune reference scriptable vers une
    // fenetre sans opener, cf. MDN) — meme avec la cible magique '_blank' qui
    // garantit deja une fenetre neuve a chaque appel (noopener n'y est donc pour
    // rien niveau reouverture, mais casse la navigation differee). onglet valait
    // donc toujours null : l'onglet about:blank ouvert dans le geste du clic
    // restait orphelin, et l'arrivee de la reponse ouvrait un SECOND onglet
    // (fallback du else) avec l'URL reelle. Meme remede : pas de noopener ici.
    const isBastion = app.type === 'bastion';
    const cible = isBastion ? 'navigateur_confine' : '_blank';
    const onglet = window.open('', cible);
    setLaunching(app.id || app.name);
    let fini = false;
    const echec = (msg) => {
      if (fini) return;
      fini = true;
      setLaunching(null);
      if (onglet) { try { onglet.close(); } catch (e) { /* onglet deja ferme */ } }
      setLaunchErr('« ' + app.name + ' » : ' + msg);
    };
    // L'attente ne doit JAMAIS tourner indefiniment : un indicateur sans fin
    // transforme une panne connue du serveur en enquete.
    const minuteur = setTimeout(() => echec('trop long, lancement abandonne. Reessayez, et signalez si cela persiste.'), 60000);

    call
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b: b })))
      .then(({ ok, status, b }) => {
        clearTimeout(minuteur);
        if (fini) return;
        if (ok && b && b.url) {
          fini = true;
          setLaunching(null);
          if (onglet) onglet.location = b.url; else window.open(b.url, cible);
          return;
        }
        echec((b && (b.message || b.error)) || ('échec (HTTP ' + status + ')'));
      })
      .catch(() => { clearTimeout(minuteur); echec('lancement impossible (réseau).'); });
  };

  const tone = (t) => ({
    accent: { bg: 'var(--accent-wash)', fg: 'var(--accent)' },
    warning: { bg: 'var(--warning-wash)', fg: 'var(--warning)' },
    success: { bg: 'var(--success-wash)', fg: 'var(--success-text)' },
    neutral: { bg: 'var(--neutral-wash)', fg: 'var(--text-muted)' },
  }[t] || { bg: 'var(--neutral-wash)', fg: 'var(--text-muted)' });

  // Bascule de vue, réservée à qui a plus d'une audience (admin/correspondant) :
  // tester ce que voit un niveau « en dessous ». Libellés clairs, jamais « Ma vue ».
  const selecteurVue = audiences.length > 1 ? (
    <Select value={vue} onChange={e => setVue(e.target.value)} style={{ minWidth: 200 }}>
      {audiences.map(a => (
        <option key={a} value={a}>{libelleVue(a) + (a === maVue ? ' (ma vue)' : '')}</option>
      ))}
    </Select>
  ) : null;

  const search = (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
      {selecteurVue}
      <div style={{ width: 280 }}>
        <Input value={q} onChange={e => setQ(e.target.value)} placeholder={window.t('home.search.placeholder', 'Rechercher…')} leadingIcon={<I n="search" />} />
      </div>
      <div style={seg.wrap}>
        <button style={{ ...seg.btn, ...(view === 'grid' ? seg.on : null) }} onClick={() => setView('grid')} title="Grille"><I n="layout-grid" /></button>
        <button style={{ ...seg.btn, ...(view === 'list' ? seg.on : null) }} onClick={() => setView('list')} title="Liste"><I n="list" /></button>
      </div>
    </div>
  );

  // Une seule application peut etre en preparation a la fois : on compare l'id.
  const enAttente = (app) => launching !== null && launching === (app.id || app.name);
  // Reutilise l'animation deja definie pour le chargeur du portail (index.html),
  // qui respecte deja prefers-reduced-motion.
  const rotation = { animation: 'pl-rot .8s linear infinite' };

  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: window.t('home.title', 'Applications'), actions: search })}
      <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
        {audiences.length > 1 && vue && vue !== maVue && <div style={{ marginBottom: 18 }}>
          <Banner tone="info" title={'Aperçu de la vue « ' + libelleVue(vue) + ' »'}>
            Cet aperçu montre ce que voient ces utilisateurs, pas le portail personnel. Les accès
            restent inchangés — ouvrir une application reste soumis aux droits en cours.
          </Banner>
        </div>}
        {launchErr && <div style={{ marginBottom: 18 }} onClick={() => setLaunchErr(null)}><Banner tone="danger" title="Lancement refusé">{launchErr}</Banner></div>}
        {filtered.length === 0 ? (
          <div style={empty.wrap}>
            <div style={empty.icon}><I n="search-x" /></div>
            <div style={empty.title}>Aucun résultat</div>
            <div style={empty.sub}>Aucune application ne correspond à «&nbsp;{q}&nbsp;».</div>
          </div>
        ) : (
          cats.map(cat => (
            <div key={cat} style={{ marginBottom: showHeadings ? 26 : 0 }}>
              {showHeadings && <div style={catHeading}>{cat}</div>}
              {view === 'grid' ? (
                <div style={grid}>
                  {byCat[cat].map((app, i) => {
                    const c = tone(app.tone);
                    return (
                      <div key={(app.ref || app.name) + i} onClick={() => enAttente(app) ? null : launch(app)}
                           title={parseTitleIcon(app.name).text + (app.desc ? ' — ' + app.desc : '')}
                           style={{ cursor: enAttente(app) ? 'progress' : 'pointer', display: 'block', opacity: enAttente(app) ? 0.75 : 1 }}>
                      <Card interactive>
                        <div style={{ display: 'flex', gap: 14, alignItems: 'flex-start' }}>
                          <div style={{ ...iconTile, background: c.bg, color: c.fg }}>
                            <I n={enAttente(app) ? 'loader-circle' : app.icon} style={enAttente(app) ? rotation : null} />
                          </div>
                          <div style={{ minWidth: 0 }}>
                            <TitleWithIcon name={app.name} style={appName} />
                            <div style={appDesc}>{enAttente(app) ? 'Préparation en cours…' : app.desc}</div>
                          </div>
                          <span style={launchHint}><I n={enAttente(app) ? 'hourglass' : 'arrow-up-right'} /></span>
                        </div>
                      </Card>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <Card padded={false} style={{ overflow: 'hidden' }}>
                  {byCat[cat].map((app, i) => {
                    const c = tone(app.tone);
                    return (
                      <div key={(app.ref || app.name) + i} onClick={() => enAttente(app) ? null : launch(app)}
                        title={parseTitleIcon(app.name).text + (app.desc ? ' — ' + app.desc : '')}
                        style={{ ...listRow, borderTop: i ? '1px solid var(--border-subtle)' : 'none', cursor: enAttente(app) ? 'progress' : 'pointer' }}
                        onMouseEnter={e => e.currentTarget.style.background = 'var(--surface-hover)'}
                        onMouseLeave={e => e.currentTarget.style.background = 'transparent'}>
                        <div style={{ ...iconTileSm, background: c.bg, color: c.fg }}><I n={app.icon} /></div>
                        <TitleWithIcon name={app.name} style={{ fontWeight: 600, color: 'var(--text-strong)', width: 180 }} />
                        <div style={{ color: 'var(--text-muted)', fontSize: 13, flex: 1 }}>{enAttente(app) ? 'Préparation en cours…' : app.desc}</div>
                        <span style={{ color: 'var(--text-faint)' }}><I n={enAttente(app) ? 'hourglass' : 'arrow-up-right'} /></span>
                      </div>
                    );
                  })}
                </Card>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
}

const grid = { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(264px, 1fr))', gap: 16 };
const catHeading = { fontSize: 13, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.04em', color: 'var(--text-muted)', margin: '4px 2px 12px' };
const iconTile = { width: 44, height: 44, flex: '0 0 auto', borderRadius: 10, display: 'flex', alignItems: 'center', justifyContent: 'center' };
const iconTileSm = { width: 34, height: 34, flex: '0 0 auto', borderRadius: 8, display: 'flex', alignItems: 'center', justifyContent: 'center' };
const appName = { fontWeight: 600, fontSize: 15, color: 'var(--text-strong)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' };
const appDesc = { fontSize: 13, color: 'var(--text-muted)', marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' };
const launchHint = { marginLeft: 'auto', color: 'var(--text-faint)', flex: '0 0 auto' };
const listRow = { display: 'flex', alignItems: 'center', gap: 14, padding: '12px 16px', transition: 'background .12s ease', cursor: 'pointer' };
const seg = {
  wrap: { display: 'inline-flex', border: '1px solid var(--border-default)', borderRadius: 'var(--radius-md)', overflow: 'hidden', background: 'var(--surface-card)' },
  btn: { width: 34, height: 34, border: 0, background: 'transparent', color: 'var(--text-muted)', cursor: 'pointer', display: 'inline-flex', alignItems: 'center', justifyContent: 'center' },
  on: { background: 'var(--accent-wash)', color: 'var(--accent)' },
};
const empty = {
  wrap: { display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', padding: '80px 20px', textAlign: 'center' },
  icon: { width: 56, height: 56, borderRadius: 14, background: 'var(--surface-sunken)', color: 'var(--text-faint)', display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: 14 },
  title: { fontSize: 16, fontWeight: 600, color: 'var(--text-strong)' },
  sub: { fontSize: 14, color: 'var(--text-muted)', marginTop: 4 },
};

window.AppsHome = AppsHome;
