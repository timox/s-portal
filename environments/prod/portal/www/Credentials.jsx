/* Hero 3 — Mes identifiants : comptes credential réutilisables (modèle v3).
   Source RÉELLE = GET /api/users/me/credentials/accounts -> UNE liste :
   le compte par défaut 'AD principal' (is_default) + les identifiants nommés.
   CRUD via POST/PUT/DELETE /api/users/me/credentials/accounts. Pas de notion
   de "source" sur un compte (la source est portée par la connexion/binding).
   Champ réel de méthode d'auth = auth_method ('password'|'ssh_key', badge
   dans la 2e table) — 'tags' reste purement cosmétique, sans comportement.
   La gestion du mot de passe AD principal est CENTRALISÉE ici (retirée de la
   page Connexions RDP) ; le compte par défaut est toujours auth_method=password. */
function Credentials(props) {
  const { Button, IconButton, Badge, StatusDot, Dialog, Field, Input, Select } = window.PortalAdminDesignSystem_d1545d;
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;
  const data = props.data;
  const accounts = data.credentialAccounts || [];
  const defaults = accounts.filter(a => a.is_default);
  const named = accounts.filter(a => !a.is_default);

  const [open, setOpen] = React.useState(false);
  const [help, setHelp] = React.useState(false);
  const [editAcc, setEditAcc] = React.useState(null);
  const [defaultMode, setDefaultMode] = React.useState(false);
  const [fLabel, setFLabel] = React.useState('');
  const [fLogin, setFLogin] = React.useState('');
  const [fAuthMethod, setFAuthMethod] = React.useState('password');
  const [fPwd, setFPwd] = React.useState('');
  const [fPrivateKey, setFPrivateKey] = React.useState('');
  const [fPassphrase, setFPassphrase] = React.useState('');
  const [fTags, setFTags] = React.useState([]);
  const [tagDraft, setTagDraft] = React.useState('');
  const [tagColor, setTagColor] = React.useState('neutral');
  const [fTtl, setFTtl] = React.useState('24');

  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  // Re-fetch IN-PLACE (pas de window.location.reload qui revient à l'accueil).
  const reload = () => (window.__reloadPortal || function () {})();

  // Palette de tags = tons du design system (Badge). Le pastille de couleur est
  // un indicateur visuel ; le rendu réel passe par <Badge tone=...>.
  const TAG_COLORS = ['neutral', 'info', 'success', 'warning', 'danger', 'accent'];
  const COLOR_SWATCH = { neutral: '#6b7280', info: '#2563eb', success: '#16a34a', warning: '#d97706', danger: '#dc2626', accent: '#7c3aed' };

  // Max imposé = 1 jour (page « Politique TTL »). Les valeurs > 1 jour sont
  // CONSERVÉES mais inhibées (disabled) — visibles si la politique évolue.
  // Le plafond est aussi imposé CÔTÉ SERVEUR (_upsert_account), pas juste ici.
  const TTL_OPTS = [
    { value: '1', label: '1 heure' },
    { value: '2', label: '2 heures' },
    { value: '4', label: '4 heures' },
    { value: '8', label: '8 heures' },
    { value: '24', label: '1 jour' },
    { value: '168', label: '7 jours', disabled: true },
    { value: '720', label: '30 jours', disabled: true },
    { value: '2160', label: '90 jours', disabled: true },
    { value: '0', label: 'Jamais (déconseillé)', disabled: true },
  ];

  // TTL -> {text, tone} dérivé des champs réels (expires_at / is_valid / =0 jamais).
  const ttlInfo = (a) => {
    if (!a) return { text: '—', tone: 'success' };
    if (a.expires_in_hours === 0) return { text: 'Jamais', tone: 'success' };
    if (a.is_valid === false) return { text: 'Secret purgé', tone: 'danger' };
    if (!a.expires_at) return { text: '—', tone: 'success' };
    const days = Math.floor((new Date(a.expires_at) - new Date()) / 86400000);
    if (days <= 0) return { text: 'Expire bientôt', tone: 'warning' };
    if (days <= 3) return { text: 'Expire dans ' + days + ' j', tone: 'warning' };
    return { text: 'Valide ' + days + ' j', tone: 'success' };
  };

  const openCreate = () => { setEditAcc(null); setDefaultMode(false); setFLabel(''); setFLogin(''); setFAuthMethod('password'); setFPwd(''); setFPrivateKey(''); setFPassphrase(''); setFTags([]); setTagDraft(''); setTagColor('neutral'); setFTtl('720'); setOpen(true); };
  const openCreateDefault = () => { setEditAcc(null); setDefaultMode(true); setFLabel('AD principal'); setFLogin(''); setFAuthMethod('password'); setFPwd(''); setFPrivateKey(''); setFPassphrase(''); setFTags([]); setTagDraft(''); setTagColor('neutral'); setFTtl('720'); setOpen(true); };
  const openEdit = (a) => { setEditAcc(a); setDefaultMode(!!a.is_default); setFLabel(a.label); setFLogin(a.login); setFAuthMethod(a.auth_method || 'password'); setFPwd(''); setFPrivateKey(''); setFPassphrase(''); setFTags(a.tags || []); setTagDraft(''); setTagColor('neutral'); setFTtl(String(a.expires_in_hours != null ? a.expires_in_hours : 720)); setOpen(true); };

  const addTag = () => {
    const label = tagDraft.trim();
    if (!label) return;
    if (fTags.length >= 8) { alert('Maximum 8 tags'); return; }
    if (fTags.some(tg => tg.label.toLowerCase() === label.toLowerCase())) { setTagDraft(''); return; }
    setFTags(fTags.concat([{ label: label, color: tagColor }]));
    setTagDraft('');
  };

  const save = () => {
    const body = {};
    if (editAcc) {
      // Édition : n'envoyer que ce qui change. Le libellé du compte par défaut
      // reste 'AD principal' (réservé, non éditable -> non envoyé).
      if (!editAcc.is_default && fLabel && fLabel !== editAcc.label) body.label = fLabel;
      if (fLogin && fLogin !== editAcc.login) body.login = fLogin;
      const currentMethod = editAcc.auth_method || 'password';
      if (fAuthMethod !== currentMethod) body.auth_method = fAuthMethod;
      if (fAuthMethod === 'ssh_key') {
        // Changer la passphrase seule sans la clé n'est pas supporté côté
        // serveur (réécriture complète du secret) : on ne renvoie l'une sans
        // l'autre que si la clé est fournie.
        if (fPrivateKey) { body.private_key = fPrivateKey; body.passphrase = fPassphrase || ''; }
      } else if (fPwd) {
        body.password = fPwd;
      }
      if (JSON.stringify(fTags) !== JSON.stringify(editAcc.tags || [])) body.tags = fTags;
      if (String(fTtl) !== String(editAcc.expires_in_hours)) body.expires_in_hours = parseInt(fTtl, 10);
      if (Object.keys(body).length === 0) { setOpen(false); return; }
    } else {
      if (!fLabel || !fLogin) { alert('Libellé et login requis'); return; }
      if (fAuthMethod === 'ssh_key') {
        if (!fPrivateKey) { alert('Clé privée SSH requise'); return; }
        body.auth_method = 'ssh_key'; body.private_key = fPrivateKey;
        if (fPassphrase) body.passphrase = fPassphrase;
      } else {
        if (!fPwd) { alert('Mot de passe requis'); return; }
        body.auth_method = 'password'; body.password = fPwd;
      }
      body.label = fLabel; body.login = fLogin;
      body.tags = fTags; body.expires_in_hours = parseInt(fTtl, 10);
    }
    window.PortalAPI.api(editAcc ? '/api/users/me/credentials/accounts/' + editAcc.id : '/api/users/me/credentials/accounts', {
      method: editAcc ? 'PUT' : 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then(r => r.ok ? r.json().catch(() => ({})) : r.json().then(d => Promise.reject(d)))
      .then(() => { setOpen(false); reload(); })
      .catch(d => alert((d && d.error) || 'Enregistrement impossible'));
  };

  const del = (a) => {
    if (!confirm('Supprimer l’identifiant « ' + a.label + ' » ?' + (a.is_default ? '\n(compte AD par défaut)' : ''))) return;
    window.PortalAPI.api('/api/users/me/credentials/accounts/' + a.id, { method: 'DELETE' })
      .then(r => { if (r.ok) reload(); else r.json().then(d => alert(d.error || 'Suppression impossible')).catch(() => alert('Suppression impossible')); })
      .catch(() => alert('Suppression impossible'));
  };

  // Le bouton "Ajouter" generique a ete retire (redondant avec "Nouvel identifiant
  // nomme"). L'en-tete porte desormais l'aide "?" sur le coffre-fort.
  const actions = (
    <div style={{ display: 'inline-flex', alignItems: 'center', gap: 12 }}>
      <a href="https://openbao.org" target="_blank" rel="noreferrer"
         title="Les mots de passe sont conservés dans OpenBao, coffre-fort de secrets (openbao.org)"
         style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12,
                  color: 'var(--text-muted)', textDecoration: 'none', whiteSpace: 'nowrap' }}>
        <I n="vault" /> Coffre-fort&nbsp;: <strong style={{ color: 'var(--text-strong)', fontWeight: 600 }}>OpenBao</strong>
      </a>
      <IconButton label="À propos du coffre-fort" onClick={() => setHelp(true)}><I n="help-circle" /></IconButton>
    </div>
  );

  const rowActions = (a) => (
    <div style={{ display: 'inline-flex', gap: 4 }}>
      <IconButton label="Modifier" onClick={() => openEdit(a)}><I n="pencil" /></IconButton>
      <IconButton label="Supprimer" variant="danger" onClick={() => del(a)}><I n="trash-2" /></IconButton>
    </div>
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {window.PageHeader({ title: 'Mes identifiants', actions })}
      <div style={{ flex: 1, overflowY: 'auto', padding: 32 }}>
        <div style={t.card}>
          <table style={t.table}>
            <thead>
              <tr>
                <th style={t.th}>Libellé</th>
                <th style={t.th}>Login</th>
                <th style={t.th}>Validité (TTL)</th>
                <th style={{ ...t.th, textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {defaults.map((cr) => {
                const ti = ttlInfo(cr);
                return (
                  <tr key={cr.id} style={t.tr}
                    onMouseEnter={e => e.currentTarget.style.background = 'var(--surface-hover)'}
                    onMouseLeave={e => e.currentTarget.style.background = 'transparent'}>
                    <td style={t.td}><span style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{cr.label}</span> <Badge tone="info" pill>défaut</Badge></td>
                    <td style={t.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 13, color: 'var(--text-body)' }}>{cr.login}</span></td>
                    <td style={t.td}><Badge tone={ti.tone} pill><StatusDot status={ti.tone} /> {ti.text}</Badge></td>
                    <td style={{ ...t.td, textAlign: 'right' }}>{rowActions(cr)}</td>
                  </tr>
                );
              })}
              {defaults.length === 0 && (
                <tr><td colSpan={4} style={{ ...t.td, textAlign: 'center', color: 'var(--text-faint)' }}>
                  Aucun compte AD par défaut. <Button variant="secondary" size="sm" icon={<I n="plus" />} onClick={openCreateDefault}>Définir mon compte AD principal</Button>
                </td></tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Identifiants nommés — réutilisables, alternatifs au compte par défaut */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', margin: '28px 0 12px' }}>
          <h2 style={{ margin: 0, fontSize: 16, fontWeight: 600, color: 'var(--text-strong)' }}>Identifiants nommés</h2>
          <Button variant="secondary" size="sm" icon={<I n="plus" />} onClick={openCreate}>Nouvel identifiant nommé</Button>
        </div>
        <div style={t.card}>
          <table style={t.table}>
            <thead>
              <tr>
                <th style={t.th}>Libellé</th>
                <th style={t.th}>Login</th>
                <th style={t.th}>Tags</th>
                <th style={{ ...t.th, textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {named.map(nc => (
                <tr key={nc.id} style={t.tr}
                  onMouseEnter={e => e.currentTarget.style.background = 'var(--surface-hover)'}
                  onMouseLeave={e => e.currentTarget.style.background = 'transparent'}>
                  <td style={t.td}><span style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{nc.label}</span>{' '}
                    {nc.auth_method === 'ssh_key' && <Badge tone="accent" pill><I n="key" /> Clé SSH</Badge>}</td>
                  <td style={t.td}><span style={{ fontFamily: 'var(--font-mono)', fontSize: 13, color: 'var(--text-body)' }}>{nc.login}</span></td>
                  <td style={t.td}>{(nc.tags && nc.tags.length)
                    ? <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>{nc.tags.map((tg, i) => <Badge key={i} tone={tg.color} pill>{tg.label}</Badge>)}</div>
                    : <span style={{ color: 'var(--text-faint)' }}>—</span>}</td>
                  <td style={{ ...t.td, textAlign: 'right' }}>{rowActions(nc)}</td>
                </tr>
              ))}
              {named.length === 0 && <tr><td colSpan={4} style={{ ...t.td, textAlign: 'center', color: 'var(--text-faint)' }}>Aucun identifiant nommé.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      {open && (
        <Dialog key={editAcc ? 'e' + editAcc.id : (defaultMode ? 'newdef' : 'new')}
          title={editAcc ? (editAcc.is_default ? 'Modifier le compte AD principal' : 'Modifier l’identifiant') : (defaultMode ? 'Définir mon compte AD principal' : 'Ajouter un identifiant')}
          onClose={() => setOpen(false)}
          footer={<>
            <Button variant="secondary" onClick={() => setOpen(false)}>Annuler</Button>
            <Button variant="primary" onClick={save}>{editAcc ? 'Enregistrer' : 'Créer'}</Button>
          </>}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <Field label="Libellé" required hint={defaultMode ? 'Compte par défaut (libellé réservé).' : 'Nom affiché dans la liste'}>
              {defaultMode
                ? <Input mono value="AD principal" readOnly />
                : <Input placeholder="ex. Root Linux (lab)" value={fLabel} onChange={e => setFLabel(e.target.value)} />}
            </Field>
            <Field label="Login" required>
              <Input mono placeholder="utilisateur@example.lan" value={fLogin} onChange={e => setFLogin(e.target.value)} />
            </Field>
            <Field label="Tags" hint="Étiquettes libres avec couleur, purement indicatives (max 8).">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {fTags.length > 0 && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {fTags.map((tg, i) => (
                      <Badge key={i} tone={tg.color} pill>
                        {tg.label}
                        <span onClick={() => setFTags(fTags.filter((_, j) => j !== i))}
                          title="Retirer" style={{ cursor: 'pointer', marginLeft: 6, fontWeight: 700, opacity: 0.7 }}>×</span>
                      </Badge>
                    ))}
                  </div>
                )}
                <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <div style={{ flex: 1 }}>
                    <Input placeholder="ex. SSH lab" value={tagDraft}
                      onChange={e => setTagDraft(e.target.value)}
                      onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addTag(); } }} />
                  </div>
                  <div style={{ display: 'flex', gap: 4 }}>
                    {TAG_COLORS.map(col => (
                      <span key={col} onClick={() => setTagColor(col)} title={col}
                        style={{ width: 18, height: 18, borderRadius: '50%', cursor: 'pointer', background: COLOR_SWATCH[col],
                                 boxShadow: tagColor === col ? '0 0 0 2px var(--surface-card), 0 0 0 4px var(--text-strong)' : 'inset 0 0 0 1px rgba(0,0,0,.15)' }} />
                    ))}
                  </div>
                  <Button variant="secondary" size="sm" icon={<I n="plus" />} onClick={addTag}>Ajouter</Button>
                </div>
              </div>
            </Field>
            {!defaultMode && (
              <Field label="Méthode d'authentification" hint="Mot de passe ou clé SSH — exclusifs, jamais les deux à la fois.">
                <Select value={fAuthMethod} onChange={e => {
                  const m = e.target.value;
                  setFAuthMethod(m);
                  // Change de méthode : vide les brouillons de l'autre, pas de
                  // secret de la méthode précédente envoyé par erreur.
                  setFPwd(''); setFPrivateKey(''); setFPassphrase('');
                }}>
                  <option value="password">Mot de passe</option>
                  <option value="ssh_key">Clé SSH</option>
                </Select>
              </Field>
            )}
            {fAuthMethod === 'ssh_key' && !defaultMode ? (
              <>
                <Field label="Clé privée SSH" required={!editAcc}
                  hint={editAcc ? 'Laisser vide pour ne pas changer (la passphrase seule ne peut pas être modifiée sans re-coller la clé).' : 'Format PEM (-----BEGIN ... PRIVATE KEY-----).'}>
                  <textarea value={fPrivateKey} onChange={e => setFPrivateKey(e.target.value)} rows={6}
                    placeholder={'-----BEGIN OPENSSH PRIVATE KEY-----\n…\n-----END OPENSSH PRIVATE KEY-----'}
                    style={{ fontFamily: 'var(--font-mono, monospace)', fontSize: 13, padding: 8,
                      borderRadius: 8, border: '1px solid var(--border-default)', background: 'var(--surface-card)',
                      color: 'var(--text-strong)', resize: 'vertical' }} />
                </Field>
                <Field label="Passphrase" hint="Optionnel — uniquement si la clé en est protégée.">
                  <Input type="password" value={fPassphrase} onChange={e => setFPassphrase(e.target.value)} />
                </Field>
              </>
            ) : (
              <Field label="Mot de passe" required={!editAcc} hint={editAcc ? 'Laisser vide pour ne pas changer.' : undefined}>
                <Input type="password" value={fPwd} onChange={e => setFPwd(e.target.value)} />
              </Field>
            )}
            <Field label="Durée de conservation (TTL)" hint="Durée pendant laquelle OpenBao conserve le secret. À l'échéance il est détruit et une nouvelle saisie est nécessaire — cela ne change rien au mot de passe/à la clé dans l'annuaire ou côté cible.">
              <Select defaultValue={fTtl} onChange={e => setFTtl(e.target.value)}>
                {TTL_OPTS.map(o => <option key={o.value} value={o.value} disabled={o.disabled}>{o.label}</option>)}
              </Select>
            </Field>
          </div>
        </Dialog>
      )}

      {help && (
        <Dialog title="Coffre-fort des identifiants" onClose={() => setHelp(false)}
          footer={<Button variant="primary" onClick={() => setHelp(false)}>Compris</Button>}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14, fontSize: 14, color: 'var(--text-body)', lineHeight: 1.5 }}>
            <p style={{ margin: 0 }}>
              Les mots de passe sont conservés dans <strong>OpenBao</strong> (<a href="https://openbao.org"
              target="_blank" rel="noreferrer" style={{ color: 'var(--text-strong)' }}>openbao.org</a>), un
              coffre-fort de secrets dédié — jamais dans la base du portail, jamais en clair.
            </p>
            {[
              ['lock', 'Chiffré au repos', 'Le coffre chiffre chaque secret avec une clé maître scellée. Une fois enregistré, un mot de passe n’est plus jamais réaffiché en clair — y compris à son propriétaire.'],
              ['user-check', 'Isolé par utilisateur', 'Chaque secret vit sous le chemin du titulaire (users/<compte>/creds/…) et n’est lisible que par lui. Les autres utilisateurs et l’interface d’administration du portail ne les listent pas.'],
              ['shield', 'Jamais exposé au navigateur', 'Le mot de passe n’est déchiffré que côté serveur, au lancement d’une session, le temps de fabriquer un jeton temporaire (~5 min). Il ne transite jamais vers le navigateur.'],
              ['timer', 'Durée de conservation (TTL)', 'Le TTL est la durée pendant laquelle le coffre conserve le secret — il ne dit rien de la validité du mot de passe dans l’annuaire. À l’échéance, OpenBao périme la version et la purge la détruit : le portail ne peut plus ouvrir de session sans une nouvelle saisie. Une durée courte est recommandée.'],
              ['shield-alert', 'Ce que borne le TTL', 'Tant que le secret est conservé, une session portail détournée permettrait d’ouvrir des sessions distantes sans jamais connaître le mot de passe. La durée de conservation est ce qui limite cette fenêtre.'],
            ].map(([icon, title, body]) => (
              <div key={title} style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
                <span style={{ color: 'var(--text-strong)', marginTop: 2 }}><I n={icon} /></span>
                <div>
                  <div style={{ fontWeight: 600, color: 'var(--text-strong)' }}>{title}</div>
                  <div style={{ color: 'var(--text-muted)' }}>{body}</div>
                </div>
              </div>
            ))}
          </div>
        </Dialog>
      )}
    </div>
  );
}

const t = {
  card: { background: 'var(--surface-card)', border: '1px solid var(--border-subtle)', borderRadius: 'var(--radius-lg)', overflow: 'hidden', boxShadow: 'var(--shadow-sm)' },
  table: { width: '100%', borderCollapse: 'collapse' },
  th: { textAlign: 'left', padding: '11px 16px', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-faint)', background: 'var(--surface-sunken)', borderBottom: '1px solid var(--border-subtle)' },
  tr: { transition: 'background .12s ease' },
  td: { padding: '11px 16px', borderBottom: '1px solid var(--border-subtle)', fontSize: 14, verticalAlign: 'middle' },
};

window.Credentials = Credentials;
