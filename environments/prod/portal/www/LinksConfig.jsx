/* Liens libres — gestion ADMIN (onglet « Liens » de la Configuration).
 *
 * Objet `LienLibre` possédé par le portail : un raccourci simple (libellé + URL
 * + icône lucide + groupes) que l'admin ajoute SANS déploiement. Distinct d'une
 * `Application` de l'inventaire (qui, elle, porte backend/route/OIDC). Fusionné
 * dans /api/catalogue ; l'inventaire prime sur collision d'id (badge « supplanté »).
 * Soumis au masquage par audience comme toute tuile — le masquage se fait dans
 * l'onglet « Affichage », pas ici.
 *
 * API : GET/POST /api/links, PUT/DELETE /api/links/{id} (admin, tracé).
 *
 * Second objet géré ici : les CONNEXIONS PUBLIÉES (connexion Guacamole présentée
 * comme tuile, auprès de groupes cibles). Création et gestion réservées aux
 * admins, uniquement depuis cet onglet. Liste : GET /api/links/connections ;
 * édition et retrait : PublicationDialog (Publication.jsx).
 */
function LinksConfig() {
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const [links, setLinks] = React.useState(null);
  const [err, setErr] = React.useState('');
  const [msg, setMsg] = React.useState('');
  const vide = { label: '', url: '', icon: 'link', groups: [] };
  const [form, setForm] = React.useState(vide);
  const [editId, setEditId] = React.useState(null); // null = création
  const [busy, setBusy] = React.useState(false);

  const charger = React.useCallback(() => {
    window.PortalAPI.apiJson('/api/links')
      .then(b => setLinks((b && b.links) || []))
      .catch(s => setErr(s === 403 ? 'Réservé aux administrateurs.' : 'Chargement impossible.'));
  }, []);
  React.useEffect(() => { charger(); }, [charger]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

  const reset = () => { setForm(vide); setEditId(null); setErr(''); };
  const editer = (l) => { setEditId(l.id); setForm({ label: l.label, url: l.url, icon: l.icon || 'link', groups: (l.groups || []).slice() }); setMsg(''); setErr(''); };

  const enregistrer = () => {
    setErr(''); setMsg('');
    if (!form.label.trim()) { setErr('Le libellé est requis.'); return; }
    if (!/^https?:\/\//i.test(form.url.trim())) { setErr('L’URL doit commencer par http:// ou https://.'); return; }
    setBusy(true);
    const url = editId ? '/api/links/' + encodeURIComponent(editId) : '/api/links';
    window.PortalAPI.api(url, {
      method: editId ? 'PUT' : 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ label: form.label.trim(), url: form.url.trim(), icon: form.icon.trim() || 'link', groups: form.groups }),
    }).then(r => {
      setBusy(false);
      if (!r.ok) { return r.json().then(j => setErr((j && j.error) || ('Erreur ' + r.status))).catch(() => setErr('Erreur ' + r.status)); }
      setMsg(editId ? 'Lien modifié.' : 'Lien créé.');
      reset(); charger();
    }).catch(() => { setBusy(false); setErr('Échec de l’enregistrement.'); });
  };

  const supprimer = (l) => {
    if (!window.confirm('Supprimer le lien « ' + l.label + ' » ?')) return;
    window.PortalAPI.api('/api/links/' + encodeURIComponent(l.id), { method: 'DELETE' })
      .then(r => { if (r.ok) { setMsg('Lien supprimé.'); if (editId === l.id) reset(); charger(); } else setErr('Suppression impossible.'); })
      .catch(() => setErr('Suppression impossible.'));
  };

  return (
    <div style={{ maxWidth: 760 }}>
      <div style={{ marginBottom: 18 }}>
        <div style={{ fontSize: 18, fontWeight: 700, color: 'var(--text-strong)' }}>Liens</div>
        <p style={{ color: 'var(--text-muted)', fontSize: 13, marginTop: 4, lineHeight: 1.5 }}>
          Raccourcis simples ajoutés depuis l’interface (libellé, URL, icône, groupes).
          Ils apparaissent dans l’accueil comme des tuiles et suivent le masquage par audience
          (onglet « Affichage »). Une application de l’inventaire portant le même identifiant
          reste prioritaire.
        </p>
      </div>

      {err && <div style={bandeau('danger')}><I n="alert-triangle" /> <span>{err}</span></div>}
      {msg && <div style={bandeau('success')}><I n="check" /> <span>{msg}</span></div>}

      {/* Formulaire création / édition */}
      <div style={carte}>
        <div style={{ fontWeight: 600, color: 'var(--text-strong)', marginBottom: 12 }}>
          {editId ? 'Modifier le lien' : 'Nouveau lien'}
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
          <label style={champ}><span style={lbl}>Libellé</span>
            <input style={inp} value={form.label} maxLength={80} onChange={e => set('label', e.target.value)} placeholder="Portail RH" />
          </label>
          <label style={champ}><span style={lbl}>Icône (nom lucide)</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <input style={{ ...inp, flex: 1 }} value={form.icon} maxLength={32} onChange={e => set('icon', e.target.value)} placeholder="link" />
              <span style={apercuIcone}><I n={form.icon.trim() || 'link'} /></span>
            </div>
          </label>
        </div>
        <label style={{ ...champ, marginTop: 12 }}><span style={lbl}>URL (http:// ou https://)</span>
          <input style={inp} value={form.url} maxLength={2000} onChange={e => set('url', e.target.value)} placeholder="https://rh.example.fr" />
        </label>

        <div style={{ marginTop: 12 }}>
          <span style={lbl}>Groupes autorisés <span style={{ color: 'var(--text-faint)', fontWeight: 400 }}>— vide = visible de tous</span></span>
          {/* Suggestions de groupes existants (annuaire) — sélection, pas de création. */}
          <window.GroupPicker value={form.groups} onChange={g => set('groups', g)} emptyText="Aucun — visible de tous." />
        </div>

        <div style={{ display: 'flex', gap: 8, marginTop: 16 }}>
          <button style={btnPrimaire} disabled={busy} onClick={enregistrer}>
            <I n={editId ? 'save' : 'plus'} /> {editId ? 'Enregistrer' : 'Créer le lien'}
          </button>
          {editId && <button style={btnSecondaire} onClick={reset}>Annuler</button>}
        </div>
      </div>

      {/* Liste existante */}
      <div style={{ marginTop: 24 }}>
        <div style={{ fontWeight: 600, color: 'var(--text-strong)', marginBottom: 10 }}>Liens existants</div>
        {links === null && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement…</div>}
        {links && !links.length && <div style={{ color: 'var(--text-faint)', fontSize: 14 }}>Aucun lien pour l’instant.</div>}
        {links && links.map(l => (
          <div key={l.id} style={ligne}>
            <span style={{ ...apercuIcone, flex: '0 0 auto' }}><I n={l.icon || 'link'} /></span>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{l.label}</span>
                {l.superseded && <span style={badge} title="Un objet de l’inventaire porte le même identifiant : il est prioritaire, ce lien n’apparaît pas dans l’accueil.">supplanté par l’inventaire</span>}
              </div>
              <a href={l.url} target="_blank" rel="noopener" style={{ color: 'var(--text-muted)', fontSize: 12, textDecoration: 'none', wordBreak: 'break-all' }}>{l.url}</a>
              <div style={{ marginTop: 4, display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                {(l.groups || []).length
                  ? l.groups.map(g => <span key={g} style={{ ...puce, fontSize: 11 }}>{g}</span>)
                  : <span style={{ color: 'var(--text-faint)', fontSize: 11 }}>visible de tous</span>}
              </div>
            </div>
            <div style={{ display: 'flex', gap: 6, flex: '0 0 auto' }}>
              <button style={btnIcone} onClick={() => editer(l)} title="Modifier"><I n="pencil" /></button>
              <button style={{ ...btnIcone, color: 'var(--danger, #e5484d)' }} onClick={() => supprimer(l)} title="Supprimer"><I n="trash-2" /></button>
            </div>
          </div>
        ))}
      </div>

      <PublishedConnections />
    </div>
  );
}

/* Connexions publiées comme applications : liste, publication d'une nouvelle
   connexion (choix dans la liste des connexions), modification et retrait par
   PublicationDialog. */
function PublishedConnections() {
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const [pubs, setPubs] = React.useState(null);
  const [err, setErr] = React.useState('');
  const [dialog, setDialog] = React.useState(null);   // {source, id, name}
  const [choix, setChoix] = React.useState(null);     // null = fermé ; [] = connexions candidates
  const [q, setQ] = React.useState('');

  const charger = React.useCallback(() => {
    setErr('');
    window.PortalAPI.apiJson('/api/links/connections')
      .then(b => setPubs((b && b.connections) || []))
      .catch(s => { setPubs([]); setErr(s === 403 ? 'Réservé aux administrateurs.' : 'Liste des connexions publiées indisponible.'); });
  }, []);
  React.useEffect(() => { charger(); }, [charger]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  // Candidates : connexions de la source locale (celle que sert l'accueil), hors
  // connexions déjà publiées.
  const ouvrirChoix = () => {
    setQ(''); setChoix('chargement');
    window.PortalAPI.apiJson('/api/applications/guacamole-web/connections')
      .then(d => {
        const sources = d.sources || [];
        const locale = sources.find(s => s.source === 'local') || { connections: [] };
        const deja = new Set((pubs || []).map(p => p.connection_id));
        setChoix((locale.connections || [])
          .filter(c => !deja.has(c.connection_id))
          .map(c => ({ id: c.connection_id, name: c.connection_name, proto: (c.protocol || '').toUpperCase() }))
          .sort((a, b) => a.name.localeCompare(b.name)));
      })
      .catch(() => { setChoix(null); setErr('Liste des connexions indisponible.'); });
  };

  const filtre = q.trim().toLowerCase();
  const candidates = Array.isArray(choix) ? choix.filter(c => !filtre || c.name.toLowerCase().includes(filtre)) : [];

  return (
    <div style={{ marginTop: 32 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 6 }}>
        <div style={{ fontWeight: 600, color: 'var(--text-strong)', flex: 1 }}>Connexions publiées</div>
        {choix === null && <button style={btnSecondaire} onClick={ouvrirChoix}><I n="plus" /> Publier une connexion</button>}
      </div>
      <p style={{ color: 'var(--text-muted)', fontSize: 13, marginTop: 0, lineHeight: 1.5 }}>
        Connexions à distance présentées comme tuiles dans l’accueil, pour les membres
        des groupes cibles. Chacun se connecte avec son propre compte : la publication
        retire le login et le mot de passe stockés dans la connexion.
      </p>

      {err && <div style={bandeau('danger')}><I n="alert-triangle" /> <span>{err}</span></div>}

      {choix !== null && (
        <div style={{ ...carte, marginBottom: 16 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
            <div style={{ fontWeight: 600, color: 'var(--text-strong)', flex: 1 }}>Choisir la connexion à publier</div>
            <button style={btnSecondaire} onClick={() => setChoix(null)}>Annuler</button>
          </div>
          {choix === 'chargement'
            ? <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement…</div>
            : <React.Fragment>
                <input style={inp} value={q} onChange={e => setQ(e.target.value)} placeholder="Rechercher une connexion" autoFocus />
                <div style={{ maxHeight: 280, overflowY: 'auto', marginTop: 8 }}>
                  {!candidates.length && <div style={{ color: 'var(--text-faint)', fontSize: 13, padding: '8px 0' }}>Aucune connexion.</div>}
                  {candidates.map(c => (
                    <div key={c.id} style={{ ...ligne, alignItems: 'center', padding: '8px 0', cursor: 'pointer' }}
                      onClick={() => { setChoix(null); setDialog({ source: 'local', id: c.id, name: c.name }); }}>
                      <span style={{ flex: 1, color: 'var(--text-strong)' }}>{c.name}</span>
                      <span style={{ color: 'var(--text-faint)', fontSize: 12 }}>{c.proto}</span>
                    </div>
                  ))}
                </div>
              </React.Fragment>}
        </div>
      )}

      {pubs === null && <div style={{ color: 'var(--text-muted)', fontSize: 14 }}>Chargement…</div>}
      {pubs && !pubs.length && !err && <div style={{ color: 'var(--text-faint)', fontSize: 14 }}>Aucune connexion publiée.</div>}
      {pubs && pubs.map(p => (
        <div key={p.source + ':' + p.connection_id} style={ligne}>
          <span style={{ ...apercuIcone, flex: '0 0 auto' }}><I n={p.icon || 'app-window'} /></span>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{p.label || p.connection_name}</div>
            <div style={{ color: 'var(--text-muted)', fontSize: 12 }}>
              Connexion : {p.connection_name}{p.category ? ' · Catégorie : ' + p.category : ''}
            </div>
            <div style={{ marginTop: 4, display: 'flex', flexWrap: 'wrap', gap: 4 }}>
              {p.groups.map(g => <span key={g} style={{ ...puce, fontSize: 11 }}>{g}</span>)}
            </div>
          </div>
          <div style={{ display: 'flex', gap: 6, flex: '0 0 auto' }}>
            <button style={btnIcone} title="Modifier ou dépublier"
              onClick={() => setDialog({ source: p.source, id: p.connection_id, name: p.connection_name })}><I n="pencil" /></button>
          </div>
        </div>
      ))}

      {dialog && window.PublicationDialog &&
        <window.PublicationDialog conn={dialog} onClose={() => { setDialog(null); charger(); }} />}
    </div>
  );
}

// --- styles ---
const carte = { border: '1px solid var(--border-subtle)', borderRadius: 12, padding: 20, background: 'var(--surface-card)' };
const champ = { display: 'flex', flexDirection: 'column', gap: 6 };
const lbl = { fontSize: 12, fontWeight: 600, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '.03em' };
const inp = { width: '100%', boxSizing: 'border-box', padding: '9px 11px', borderRadius: 8, border: '1px solid var(--border-default)', background: 'var(--surface-card)', color: 'var(--text-strong)', fontFamily: 'inherit', fontSize: 14 };
const apercuIcone = { width: 36, height: 36, borderRadius: 8, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', background: 'var(--accent-soft, rgba(120,120,120,.12))', color: 'var(--accent, var(--text-strong))' };
const puce = { display: 'inline-flex', alignItems: 'center', gap: 4, padding: '3px 6px 3px 9px', borderRadius: 999, background: 'var(--accent-soft, rgba(120,120,120,.12))', color: 'var(--text-strong)', fontSize: 12, fontWeight: 500 };
const btnPrimaire = { display: 'inline-flex', alignItems: 'center', gap: 6, padding: '9px 16px', borderRadius: 8, border: 'none', background: 'var(--accent, #3b7)', color: '#fff', fontWeight: 600, fontSize: 14, cursor: 'pointer' };
const btnSecondaire = { display: 'inline-flex', alignItems: 'center', gap: 6, padding: '9px 16px', borderRadius: 8, border: '1px solid var(--border-default)', background: 'var(--surface-card)', color: 'var(--text-strong)', fontSize: 14, cursor: 'pointer' };
const btnIcone = { display: 'inline-flex', alignItems: 'center', justifyContent: 'center', width: 34, height: 34, borderRadius: 8, border: '1px solid var(--border-default)', background: 'var(--surface-card)', color: 'var(--text-muted)', cursor: 'pointer' };
const ligne = { display: 'flex', alignItems: 'flex-start', gap: 12, padding: '12px 0', borderBottom: '1px solid var(--border-subtle)' };
const badge = { fontSize: 11, fontWeight: 600, padding: '2px 8px', borderRadius: 999, background: 'rgba(229,72,77,.14)', color: 'var(--danger, #e5484d)' };
function bandeau(tone) {
  const c = tone === 'danger' ? { bg: 'rgba(229,72,77,.12)', fg: '#e5484d' } : { bg: 'rgba(48,164,108,.12)', fg: '#30a46c' };
  return { display: 'flex', alignItems: 'center', gap: 8, padding: '10px 14px', borderRadius: 8, background: c.bg, color: c.fg, fontSize: 13, marginBottom: 14 };
}

window.LinksConfig = LinksConfig;
