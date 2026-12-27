/* Correspondants — niveau 1, entre les administrateurs et les utilisateurs.

   Les publications sont gérées par les administrateurs dans Configuration > Liens.
   Les correspondants interviennent selon leurs capacités et leur périmètre.

   Données RÉELLES, aucun repli :
     GET /api/sessions   (sessions du portail + sessions distantes en cours)

   Composer la vue d'un groupe ne se fait PAS ici : c'est de l'affichage, donc
   l'écran « Vue des utilisateurs » (ContentConfig en mode display), qui écrit la
   présentation du groupe. Un correspondant ne distribue aucun droit.

   Une source injoignable s'affiche comme telle : jamais une liste vide qui
   ferait passer une panne pour « rien à voir ». */
function Correspondants(props) {
  const { Button, Banner, Card, Badge, Input } = window.PortalAdminDesignSystem_d1545d;
  const R = window.PortalRoles;
  const data = props.data || {};
  // Deux entrees de menu, un seul composant : l'entree active dit laquelle.
  // (La composition de la vue d'un groupe n'est PAS ici : c'est l'ecran
  // Configuration > Affichage, reutilise pour les correspondants.)
  const ecran = props.tab === 'corr_archive' ? 'archive'
              : props.tab === 'corr_actions' ? 'actions'
              : props.tab === 'corr_provision' ? 'provision'
              : 'sessions';
  const I = ({ n, style }) => <span style={{ display: 'inline-flex', ...style }} dangerouslySetInnerHTML={{ __html: '<i data-lucide="' + n + '"></i>' }} />;

  // --- Qui est connecté ---------------------------------------------------
  const [sessions, setSessions] = React.useState(null);   // {sso, tunnels} | null
  const [sessErr, setSessErr] = React.useState(null);

  const chargerSessions = React.useCallback(() => {
    setSessErr(null);
    window.PortalAPI.api('/api/sessions')
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        if (!ok) { setSessErr(R.errorText(b, status)); setSessions({ sso: [], tunnels: [] }); return; }
        setSessions((b && b.data) || { sso: [], tunnels: [] });
        if (b && b.sourceErrors && b.sourceErrors.length) {
          setSessErr(b.sourceErrors.map(e => e.source + ' : ' + e.error).join(' — '));
        }
      })
      .catch(() => { setSessErr('Service injoignable'); setSessions({ sso: [], tunnels: [] }); });
  }, []);

  // Deconnexion forcee : meme endpoint que l'auto-deconnexion (IdleWarning.jsx),
  // one-shot SSO + sessions distantes + navigateur confine. Le serveur gate deja
  // les droits (soi-meme ; admin sur n'importe qui ; correspondant sur un tiers
  // SAUF si la cible est elle-meme admin) -- pas de logique de permission cote
  // front, un correspondant qui tente sur un admin recevra un 403 explicite.
  const [deconnexionEnCours, setDeconnexionEnCours] = React.useState(null);
  const deconnecter = (username) => {
    if (!username) return;
    if (!confirm('Déconnecter « ' + username + ' » (session + sessions distantes en cours) ?')) return;
    setDeconnexionEnCours(username);
    window.PortalAPI.api('/api/users/' + encodeURIComponent(username) + '/sessions', { method: 'DELETE' })
      .then(R.read)
      .then(({ ok, status, body }) => {
        setDeconnexionEnCours(null);
        if (ok) chargerSessions();
        else alert(R.errorText(body, status, 'Déconnexion impossible.'));
      })
      .catch(() => { setDeconnexionEnCours(null); alert('Déconnexion impossible'); });
  };

  // --- Journal des actions sur l'interface ---------------------------------
  // Qui a modifie l'affichage, publie quoi, quand. Lu dans la trace des actions
  // (categorie « affectation ») — jamais les logs containers, imbuvables ici.
  const [actions, setActions] = React.useState(null);
  const [actErr, setActErr] = React.useState(null);
  const chargerActions = React.useCallback(() => {
    setActErr(null);
    window.PortalAPI.api('/api/logs?category=affectation&limit=100')
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        if (!ok) { setActErr(R.errorText(b, status)); setActions([]); return; }
        setActions((b && b.data && b.data.entries) || []);
      })
      .catch(() => { setActErr('Service injoignable'); setActions([]); });
  }, []);

  // --- Déclaration d'anomalie ----------------------------------------------
  // Le correspondant décrit le problème (titre + description) et valide : le
  // serveur capture AUTOMATIQUEMENT la fenêtre de logs (2h glissantes, comme
  // l'ancien lien de téléchargement direct) — jamais les logs eux-mêmes, qui
  // restent dans le magasin rsyslog et sont régénérés par l'admin à la demande.
  // Historise qui/quand/statut : POST /api/anomalies, GET /api/anomalies
  // (le serveur filtre déjà aux déclarations du correspondant appelant).
  const [anomTitre, setAnomTitre] = React.useState('');
  const [anomDescription, setAnomDescription] = React.useState('');
  const [anomEnvoi, setAnomEnvoi] = React.useState(false);
  const [anomErr, setAnomErr] = React.useState(null);
  const [anomListErr, setAnomListErr] = React.useState(null);
  const [mesAnomalies, setMesAnomalies] = React.useState(null);

  const chargerAnomalies = React.useCallback(() => {
    setAnomListErr(null);
    window.PortalAPI.api('/api/anomalies')
      .then(r => r.json().catch(() => ({})).then(b => ({ ok: r.ok, status: r.status, b })))
      .then(({ ok, status, b }) => {
        if (!ok) { setAnomListErr(R.errorText(b, status)); setMesAnomalies([]); return; }
        setMesAnomalies((b && b.anomalies) || []);
      })
      .catch(() => { setAnomListErr('Service injoignable'); setMesAnomalies([]); });
  }, []);

  const declarerAnomalie = () => {
    const titre = anomTitre.trim(), description = anomDescription.trim();
    if (!titre || !description) return;
    setAnomEnvoi(true); setAnomErr(null);
    window.PortalAPI.api('/api/anomalies', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: titre, description }),
    })
      .then(R.read)
      .then(({ ok, status, body }) => {
        setAnomEnvoi(false);
        if (!ok) { setAnomErr(R.errorText(body, status, 'Échec de la déclaration.')); return; }
        setAnomTitre(''); setAnomDescription('');
        chargerAnomalies();
      })
      .catch(() => { setAnomEnvoi(false); setAnomErr('Service injoignable.'); });
  };

  // Effet APRÈS les déclarations de chargerSessions/chargerActions/chargerAnomalies :
  // sinon la fonction est référencée dans sa zone morte (const non hoisté) et le
  // rendu crashe.
  React.useEffect(() => {
    if (ecran === 'sessions') chargerSessions();
    if (ecran === 'actions') chargerActions();
    if (ecran === 'archive') chargerAnomalies();
  }, [ecran, chargerSessions, chargerActions, chargerAnomalies]);
  React.useEffect(() => { window.lucide && window.lucide.createIcons(); });

  // --- Validation d'un utilisateur -----------------------------------------
  // Le correspondant n'a pas de delegation sur le groupe portail AD : il ne fait
  // pas l'affectation, il CONSTATE quand elle est effective (present dans
  // Keycloak = affectation AD synchronisee), verifie compte actif + groupe,
  // affiche les droits portail QUE CES GROUPES donnent deja (access, croise
  // cote serveur avec accessMatrix — pur diagnostic, rien n'est modifie ici :
  // modifier un groupe reste un acte dans l'annuaire), repere une incoherence
  // eventuelle cote Guacamole (guacamole.status), et cree le partage reseau
  // s'il manque. Un bouton declenche la resynchro AD->Keycloak (lecture seule
  // cote AD) pour ne pas attendre le prochain login apres un changement de
  // groupe fait dans l'annuaire. Appels d'API propres : /api/users?q= ,
  // GET /api/users/<login>/groups , POST /api/users/<login>/sync-ldap ,
  // POST /api/users/<login>/provision-drive.
  // Un utilisateur hors du périmètre de l'appelant est refusé par le serveur
  // (403 out_of_scope) : affiché « Hors périmètre », jamais confondu avec
  // « absent de Keycloak ».
  const [pq, setPq] = React.useState('');
  const [pSugg, setPSugg] = React.useState([]);
  const [pUser, setPUser] = React.useState(null);      // {username, name}
  const [pStatus, setPStatus] = React.useState(null);  // {exists, enabled, groups, access, guacamole} | {err} | null
  const [pShare, setPShare] = React.useState(null);    // null | {ok} | {err}
  const [pBusy, setPBusy] = React.useState(false);
  const [pSyncBusy, setPSyncBusy] = React.useState(false);
  const [pSyncErr, setPSyncErr] = React.useState(null);
  // Connexions au portail (evenements login/logout_completed du journal de session,
  // GET /api/logs?category=session&username=). Capacite logs.read : un role
  // sans elle recoit 403, affiche comme tel. null | {entries} | {err}
  const [pLogins, setPLogins] = React.useState(null);
  // Identifiant principal : GET /api/users/<login>/credentials/default.
  // null | {has_default, credential} | {err}
  const [pCred, setPCred] = React.useState(null);
  // Connexions Guacamole : GET /api/applications/guacamole-web/history?user=.
  // null | {connections, unavailable} | {err}
  const [pHist, setPHist] = React.useState(null);

  // --- Qui est dans un groupe (sens inverse de la validation) ---------------
  // Raccourcis : les audiences d'affichage de l'appelant (viewAudiences, déjà
  // filtrées par le serveur selon son périmètre), plus n'importe quel autre
  // groupe en saisie libre. GET /api/groups/<nom>/members.
  const GROUPES_PRINCIPAUX = data.viewAudiences || [];
  const [gqName, setGqName] = React.useState('');
  const [gqActif, setGqActif] = React.useState(null);   // nom du groupe affiche
  const [gqMembers, setGqMembers] = React.useState(null); // {exists, members} | null
  const [gqBusy, setGqBusy] = React.useState(false);
  const [filter, setFilter] = React.useState('');
  const [page, setPage] = React.useState(1);
  const [searchError, setSearchError] = React.useState(null);
  const groupRequest = React.useRef(0);
  const userRequest = React.useRef(0);
  const diagnostic = React.useRef(null);
  const voirGroupe = (nom, number = 1, query = '') => {
    const n = (nom || gqName).trim();
    if (!n) return;
    const seq = ++groupRequest.current;
    setPage(number); setFilter(query);
    setGqActif(n); setGqName(n); setGqBusy(true); setGqMembers(null);
    const url = '/api/groups/' + encodeURIComponent(n) + '/members?page=' + number + '&q=' + encodeURIComponent(query);
    window.PortalAPI.apiJson(url)
      .then(d => { if (seq === groupRequest.current) setGqMembers({ ...d, query }); })
      .catch(status => {
        if (seq !== groupRequest.current) return;
        setGqMembers({
          exists: false, members: [],
          err: status === 404 ? null : status === 403 ? 'Hors périmètre.' : 'Recherche impossible (' + status + ').',
        });
      })
      .finally(() => { if (seq === groupRequest.current) setGqBusy(false); });
  };

  React.useEffect(() => {
    const q = pq.trim();
    if (q.length < 2 || pUser) return;
    let current = true;
    const timer = setTimeout(() => {
      window.PortalAPI.apiJson('/api/users?q=' + encodeURIComponent(q))
        .then(b => {
          if (!current) return;
          setPSugg(b.users);
          if (!b.users.length) setSearchError('Aucun compte visible pour cette recherche.');
        })
        .catch(() => { if (current) setSearchError('Annuaire indisponible. Réessayez.'); });
    }, 200);
    return () => { current = false; clearTimeout(timer); };
  }, [pq, pUser]);

  const EVT_CONNEXION = { login: 'Connexion', logout_completed: 'Déconnexion' };
  const dateFr = (iso) => iso ? new Date(iso).toLocaleString('fr-FR') : '—';
  const choisirUser = (u) => {
    if (pBusy || pSyncBusy) return;
    const seq = ++userRequest.current;
    setSearchError(null);
    setPUser(u); setPq(u.username); setPSugg([]); setPStatus(null); setPShare(null); setPSyncErr(null); setPLogins(null); setPCred(null); setPHist(null);
    const lu = (setter, msg) => ({ ok, status, body }) => seq === userRequest.current && setter(ok ? body : { err: R.errorText(body, status, msg) });
    const injoignable = setter => () => seq === userRequest.current && setter({ err: 'Service injoignable.' });
    window.PortalAPI.api('/api/users/' + encodeURIComponent(u.username) + '/credentials/default')
      .then(R.read).then(lu(setPCred, 'Identifiant illisible.')).catch(injoignable(setPCred));
    window.PortalAPI.api('/api/applications/guacamole-web/history?user=' + encodeURIComponent(u.username))
      .then(R.read).then(lu(setPHist, 'Historique illisible.')).catch(injoignable(setPHist));
    if (!R.can(data, 'logs.read')) {
      setPLogins({ err: 'Journal du portail non accessible à ce rôle.' });
    } else {
      window.PortalAPI.api('/api/logs?category=session&limit=500&username=' + encodeURIComponent(u.username))
        .then(R.read)
        .then(({ ok, status, body }) => {
          if (seq !== userRequest.current) return;
          if (!ok) { setPLogins({ err: status === 403 ? 'Journal du portail non accessible à ce rôle.' : R.errorText(body, status, 'Journal illisible.') }); return; }
          const ev = ((body && body.data && body.data.entries) || [])
            .filter(e => EVT_CONNEXION[e.event]).slice(0, 5);
          setPLogins({ entries: ev });
        })
        .catch(injoignable(setPLogins));
    }
    window.PortalAPI.api('/api/users/' + encodeURIComponent(u.username) + '/groups')
      .then(R.read)
      .then(({ ok, status, body }) => seq === userRequest.current && setPStatus(ok ? body : { err: R.errorText(body, status, 'Contrôle impossible.') }))
      .catch(() => seq === userRequest.current && setPStatus({ err: 'Service injoignable.' }));
  };
  // Groupe qui donne accès au portail : déduit par le serveur (accès « portal »
  // de la matrice, calculé sur les groupes de l'utilisateur) — aucun nom de
  // groupe ici.
  const grpValide = !!pStatus && (pStatus.access || []).some(a => a.app === 'portal' && a.level && a.level !== 'none');

  const resynchroniser = () => {
    if (!pUser) return;
    setPSyncBusy(true); setPSyncErr(null);
    window.PortalAPI.api('/api/users/' + encodeURIComponent(pUser.username) + '/sync-ldap', { method: 'POST' })
      .then(R.read)
      .then(({ ok, status, body }) => {
        setPSyncBusy(false);
        if (ok) setPStatus(body); else setPSyncErr(R.errorText(body, status, 'Synchronisation impossible.'));
      })
      .catch(() => { setPSyncBusy(false); setPSyncErr('Service injoignable.'); });
  };

  const verifierPartage = () => {
    if (!pUser) return;
    setPBusy(true); setPShare(null);
    window.PortalAPI.api('/api/users/' + encodeURIComponent(pUser.username) + '/provision-drive', { method: 'POST' })
      .then(R.read)
      .then(({ ok, status, body }) => {
        setPBusy(false);
        setPShare(ok ? { ok: true } : { err: R.errorText(body, status, 'Échec de la vérification.') });
      })
      .catch(() => { setPBusy(false); setPShare({ err: 'Service injoignable.' }); });
  };

  // --- Rendu ---------------------------------------------------------------
  const th = { textAlign: 'left', padding: '10px 12px', fontSize: 12, letterSpacing: '.06em',
               textTransform: 'uppercase', color: 'var(--text-faint)', fontWeight: 600 };
  const td = { padding: '10px 12px', fontSize: 14, borderTop: '1px solid var(--border-subtle)' };

  if (ecran === 'provision') {
    const ligne = (etat, titre, sous) => (
      <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10, padding: '10px 0', borderTop: '1px solid var(--border-subtle)' }}>
        <span style={{ marginTop: 1, color: etat === true ? '#30a46c' : etat === false ? '#e5484d' : 'var(--text-faint)' }}>
          <I n={etat === true ? 'check-circle-2' : etat === false ? 'x-circle' : 'circle-dashed'} />
        </span>
        <div>
          <div style={{ fontSize: 14, color: 'var(--text-strong)' }}>{titre}</div>
          {sous && <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2 }}>{sous}</div>}
        </div>
      </div>
    );
    return (
      <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
        {window.PageHeader({ title: 'Validation d’un utilisateur' })}
        <div style={{ flex: 1, overflowY: 'auto', padding: 32, maxWidth: 1200 }}>
          <Card>
            <div style={{ fontSize: 14, lineHeight: 1.6, color: 'var(--text-muted)' }}>
              <p style={{ marginTop: 0 }}>Vérifier qu’un utilisateur est prêt. L’ajout au groupe portail se fait dans l’annuaire, hors périmètre correspondant. Cet écran constate quand l’affectation est synchronisée dans Keycloak, contrôle le compte, et crée le partage réseau s’il manque.</p>
              <p style={{ marginBottom: 0 }}>Contrôles : présence dans Keycloak, compte actif, groupe donnant accès au portail, état du compte Guacamole, identifiant principal (saisi, périmé ou non), dernières connexions au portail et à Guacamole, partage réseau. Un utilisateur hors du périmètre est signalé « Hors périmètre ».</p>
            </div>
          </Card>
          <div style={{ height: 16 }} />
          <Card>
            <label style={{ display: 'flex', flexDirection: 'column', gap: 8, position: 'relative' }}>
              <span style={{ fontSize: 14, fontWeight: 600 }}>Utilisateur</span>
              <Input disabled={pBusy || pSyncBusy} value={pq} onChange={e => {
                userRequest.current++;
                setPq(e.target.value); setPUser(null); setPStatus(null); setPShare(null);
                setPSugg([]); setSearchError(null);
              }} placeholder="Rechercher par nom ou login (2 caractères min.)…" />
              {/* Liste de suggestions : surfaces/bordures via les tokens du DS
                  (tokens/colors.css). Ne PAS inventer de token (--surface-raised,
                  --surface, --border n'existent pas) : le navigateur tombe alors sur
                  la valeur de repli, ici un fond sombre, et le texte --text-strong
                  (gray-900) devient illisible — liste noir sur noir. */}
              {pSugg.length > 0 && (
                <div style={{ position: 'absolute', top: '100%', left: 0, right: 0, zIndex: 10, background: 'var(--surface-card)', border: '1px solid var(--border-default)', borderRadius: 'var(--radius-md)', boxShadow: 'var(--shadow-md)', marginTop: 4, maxHeight: 240, overflowY: 'auto' }}>
                  {pSugg.map(u => (
                    <button key={u.username} type="button" onClick={() => choisirUser(u)}
                            onMouseEnter={e => e.currentTarget.style.background = 'var(--surface-hover)'}
                            onMouseLeave={e => e.currentTarget.style.background = 'transparent'}
                            style={{ display: 'block', width: '100%', textAlign: 'left', padding: '8px 12px', border: 'none', background: 'transparent', cursor: 'pointer', color: 'var(--text-strong)', fontFamily: 'inherit', fontSize: 13 }}>
                      {u.username}{u.name ? ' — ' + u.name : ''}
                    </button>
                  ))}
                </div>
              )}
            </label>

            <div ref={diagnostic} tabIndex={-1} role="status" style={{ fontSize: 13, marginTop: 10 }}>
              {pUser ? 'Compte sélectionné · ' + pUser.username : searchError}
            </div>
            {pUser && pStatus && pStatus.err && (
              <div style={{ marginTop: 16 }}><Banner tone="danger" title="Contrôle refusé">{pStatus.err}</Banner></div>
            )}
            {pUser && pStatus && !pStatus.err && (
              <div style={{ marginTop: 16 }}>
                {ligne(pStatus.exists, 'Présent dans Keycloak',
                       pStatus.exists ? 'Affectation annuaire synchronisée.' : 'Absent : affectation annuaire non synchronisée, ou login incorrect.')}
                {ligne(pStatus.exists ? pStatus.enabled : null, 'Compte actif',
                       pStatus.exists && !pStatus.enabled ? 'Compte désactivé dans Keycloak.' : null)}
                {ligne(pStatus.exists ? grpValide : null, 'Groupe portail',
                       (pStatus.groups && pStatus.groups.length) ? pStatus.groups.join(', ') : 'Aucun groupe.')}
                <div style={{ padding: '2px 0 10px 30px' }}>
                  <Button variant="secondary" disabled={pSyncBusy || pBusy} onClick={resynchroniser} icon={<I n="refresh-cw" />}>
                    {pSyncBusy ? 'Synchronisation…' : 'Resynchroniser depuis l’annuaire'}
                  </Button>
                  <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 6 }}>
                    Si un groupe vient d’être changé dans l’annuaire, ce bouton relit AD sans attendre le prochain login. Lecture seule côté AD — rien n’y est écrit.
                  </div>
                  {pSyncErr && <div style={{ fontSize: 12, color: '#e5484d', marginTop: 4 }}>{pSyncErr}</div>}
                </div>
                {pStatus.access && pStatus.access.length > 0 && (
                  <div style={{ padding: '10px 0', borderTop: '1px solid var(--border-subtle)' }}>
                    <div style={{ fontSize: 14, color: 'var(--text-strong)', marginBottom: 8 }}>Droits portail avec ces groupes</div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                      {pStatus.access.filter(a => a.level !== 'none').map(a => (
                        <span key={a.app} style={{
                          fontSize: 12, padding: '3px 8px', borderRadius: 999,
                          background: a.level === 'admin' ? '#e5484d22' : '#30a46c22',
                          color: a.level === 'admin' ? '#e5484d' : '#30a46c',
                        }}>{a.app} ({a.level === 'admin' ? 'admin' : 'utilisateur'})</span>
                      ))}
                      {pStatus.access.every(a => a.level === 'none') && (
                        <span style={{ fontSize: 12, color: 'var(--text-faint)' }}>Aucun droit applicatif avec les groupes actuels.</span>
                      )}
                    </div>
                  </div>
                )}
                {pStatus.guacamole && (() => {
                  const g = pStatus.guacamole;
                  if (g.status === 'ok') return ligne(true, 'Compte Guacamole', `${g.group_count} groupe(s), ${g.permission_count} permission(s).`);
                  if (g.status === 'disabled') return ligne(false, 'Compte Guacamole', 'Compte Guacamole désactivé.');
                  if (g.status === 'orphan_entity') return ligne(null, 'Compte Guacamole',
                    'En attente de première connexion : les permissions existent déjà, le compte se finalise au premier login sur guacamole.example.com. Aucune action requise.');
                  return ligne(null, 'Compte Guacamole', 'Pas encore de compte (normal si l’utilisateur n’a pas encore de connexion Guacamole).');
                })()}
                {(() => {
                  if (!pCred) return ligne(null, 'Identifiant principal', 'Chargement…');
                  if (pCred.err) return ligne(null, 'Identifiant principal', pCred.err);
                  if (!pCred.has_default) return ligne(false, 'Identifiant principal', 'Aucun mot de passe saisi dans « Mes identifiants ».');
                  const c = pCred.credential;
                  return ligne(c.is_valid, 'Identifiant principal',
                    (c.is_valid ? 'Mot de passe enregistré pour ' : 'Mot de passe périmé, à ressaisir, pour ') + c.login
                    + ' — saisi le ' + dateFr(c.updated_at)
                    + (c.expires_at ? (c.is_valid ? ', expire le ' : ', expiré depuis le ') + dateFr(c.expires_at) : ', sans expiration') + '.');
                })()}
                <div style={{ padding: '10px 0', borderTop: '1px solid var(--border-subtle)' }}>
                  <div style={{ fontSize: 14, color: 'var(--text-strong)', marginBottom: 8 }}>Dernières traces de connexion</div>
                  <div style={{ fontSize: 12, color: 'var(--text-muted)', marginBottom: 4 }}>Portail</div>
                  {!pLogins ? <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>Chargement…</div>
                    : pLogins.err ? <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>{pLogins.err}</div>
                    : pLogins.entries.length === 0 ? <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>Aucune connexion dans le journal récent.</div>
                    : pLogins.entries.map((e, i) => (
                      <div key={i} style={{ fontSize: 13 }}>{dateFr(e.timestamp)} — {EVT_CONNEXION[e.event]}{e.ip ? ' depuis ' + e.ip : ''}</div>
                    ))}
                  <div style={{ fontSize: 12, color: 'var(--text-muted)', margin: '8px 0 4px' }}>Guacamole</div>
                  {!pHist ? <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>Chargement…</div>
                    : pHist.err ? <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>{pHist.err}</div>
                    : (
                      <React.Fragment>
                        {pHist.connections.length === 0 && pHist.unavailable.length === 0 && (
                          <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>Aucune connexion Guacamole.</div>
                        )}
                        {pHist.connections.map((c, i) => (
                          <div key={i} style={{ fontSize: 13 }}>{dateFr(c.start)} — {c.connection}{c.end ? '' : ' (en cours)'}</div>
                        ))}
                        {pHist.unavailable.length > 0 && (
                          <div style={{ fontSize: 12, color: '#e5484d' }}>Historique injoignable : {pHist.unavailable.join(', ')}.</div>
                        )}
                      </React.Fragment>
                    )}
                </div>
                {ligne(pShare ? !!pShare.ok : null, 'Partage réseau',
                       pShare ? (pShare.ok ? 'Partage prêt.' : pShare.err) : 'Non vérifié.')}

                <div style={{ marginTop: 16 }}>
                  <Button variant="primary" disabled={!pStatus.exists || !grpValide || pBusy || pSyncBusy || !R.can(data, 'drive.provision')} onClick={verifierPartage} icon={<I n="folder-check" />}>
                    {pBusy ? 'Vérification…' : 'Vérifier / créer le partage'}
                  </Button>
                </div>
              </div>
            )}
          </Card>

          <div style={{ height: 16 }} />
          <Card>
            <div style={{ fontSize: 14, fontWeight: 600, marginBottom: 4 }}>Qui est dans un groupe ?</div>
            <div style={{ fontSize: 13, color: 'var(--text-muted)', marginBottom: 12 }}>
              Sens inverse : composition d'un groupe plutôt que groupes d'un utilisateur.
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 10 }}>
              {GROUPES_PRINCIPAUX.map(g => (
                <Button key={g} variant={gqActif === g ? 'primary' : 'secondary'} size="sm" onClick={() => voirGroupe(g)} title={g}>{R.audienceLabel(data, g)}</Button>
              ))}
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', maxWidth: 420 }}>
              <div style={{ flex: 1 }}><Input placeholder="Autre groupe (nom exact)…" value={gqName} onChange={e => setGqName(e.target.value)} /></div>
              <Button variant="secondary" size="sm" icon={<I n="search" />} disabled={!gqName.trim() || gqBusy} onClick={() => voirGroupe()}>Voir</Button>
            </div>

            {gqActif && (
              <form style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 12 }}
                    onSubmit={e => { e.preventDefault(); voirGroupe(gqActif, 1, filter); }}>
                <Input aria-label="Filtrer les membres" value={filter} placeholder="Nom, identifiant ou service"
                       onChange={e => setFilter(e.target.value)} />
                <Button type="submit" variant="secondary" disabled={gqBusy}>Filtrer</Button>
                <Button type="button" variant="secondary" disabled={gqBusy} onClick={() => voirGroupe(gqActif)}>Effacer</Button>
              </form>
            )}
            {gqBusy && <div style={{ marginTop: 12, color: 'var(--text-faint)', fontSize: 13 }}>Chargement…</div>}
            {!gqBusy && gqMembers && (
              gqMembers.err ? (
                <div style={{ marginTop: 12, fontSize: 13, color: '#e5484d' }}>{gqMembers.err}</div>
              ) : !gqMembers.exists ? (
                <div style={{ marginTop: 12, fontSize: 13, color: 'var(--text-faint)' }}>Groupe « {gqActif} » introuvable dans Keycloak.</div>
              ) : (
                <div style={{ marginTop: 12 }}>
                  <div style={{ fontSize: 13, color: 'var(--text-muted)', marginBottom: 6 }}>
                    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10 }}>
                      <span role="status">« {gqActif} » · page {page} · {gqMembers.members.length} membre(s) sur cette page
                        {gqMembers.query && ' · filtre « ' + gqMembers.query + ' »'}</span>
                      <Button variant="secondary" size="sm" disabled={page === 1}
                              onClick={() => voirGroupe(gqActif, page - 1, gqMembers.query)}>Précédent</Button>
                      <Button variant="secondary" size="sm" disabled={!gqMembers.hasMore}
                              onClick={() => voirGroupe(gqActif, page + 1, gqMembers.query)}>Suivant</Button>
                    </div>
                  </div>
                  {gqMembers.members.length > 0 && (
                    <div style={{ overflowX: 'auto', border: '1px solid var(--border-subtle)', borderRadius: 8 }}>
                      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                        <thead>
                          <tr style={{ textAlign: 'left' }}>
                            {['sAMAccountName', 'Prénom', 'Nom', 'Mail', 'Service', 'Compagnie', ''].map(h => (
                              <th key={h} style={{ ...td, borderTop: 'none', fontSize: 12, fontWeight: 600, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '.04em' }}>{h}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {gqMembers.members.map(u => (
                            <tr key={u.username}>
                              <td style={td}>
                                <Button variant="secondary" size="sm" disabled={pBusy || pSyncBusy} onClick={() => {
                                  choisirUser(u); diagnostic.current?.focus();
                                }}>{u.username}</Button>
                              </td>
                              <td style={td}>{u.givenName || '—'}</td>
                              <td style={td}>{u.sn || '—'}</td>
                              <td style={td}>{u.mail || '—'}</td>
                              <td style={td}>{u.department || '—'}</td>
                              <td style={td}>{u.compagnie || '—'}</td>
                              <td style={{ ...td, textAlign: 'right' }}>{!u.enabled && <Badge tone="danger">désactivé</Badge>}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )
            )}
          </Card>
        </div>
      </div>
    );
  }

  if (ecran === 'archive') {
    const quand = (iso) => (iso || '').replace('T', ' ').slice(0, 16);
    return (
      <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
        {window.PageHeader({ title: 'Déclarer une anomalie' })}
        <div style={{ flex: 1, overflowY: 'auto', padding: 32, display: 'flex', flexDirection: 'column', gap: 20 }}>
          {anomErr && <Banner tone="danger" title="Déclaration impossible">{anomErr}</Banner>}
          {anomListErr && <Banner tone="danger" title="Historique indisponible">{anomListErr}</Banner>}
          <Card>
            <label style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <span style={{ fontSize: 14, fontWeight: 600 }}>Titre</span>
              <Input value={anomTitre} onChange={e => setAnomTitre(e.target.value)}
                     placeholder="Ce qui ne marche pas, en une phrase…" />
            </label>
            <div style={{ height: 12 }} />
            <label style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <span style={{ fontSize: 14, fontWeight: 600 }}>Description</span>
              <textarea value={anomDescription} onChange={e => setAnomDescription(e.target.value)} rows={4}
                placeholder="Pour qui, l'action en cours au moment du problème…"
                style={{ padding: '10px 12px', borderRadius: 6, border: '1px solid var(--border-default)',
                         background: 'var(--surface-app)', color: 'var(--text-strong)', fontSize: 14,
                         fontFamily: 'inherit', resize: 'vertical' }} />
            </label>
            <div style={{ marginTop: 16 }}>
              <Button variant="primary" icon={<I n="send" />} disabled={anomEnvoi || !anomTitre.trim() || !anomDescription.trim()}
                      onClick={declarerAnomalie}>
                {anomEnvoi ? 'Envoi…' : 'Déclarer l\'anomalie'}
              </Button>
            </div>
            <div style={{ marginTop: 12, fontSize: 13, color: 'var(--text-muted)' }}>
              Les 2 dernières heures de journaux sont capturées automatiquement pour diagnostic.
            </div>
          </Card>

          <Card>
            <div style={{ fontWeight: 600, marginBottom: 4 }}>Mes déclarations</div>
            {mesAnomalies === null ? <div style={{ color: 'var(--text-faint)' }}>Chargement…</div> : (
              mesAnomalies.length === 0 ? <div style={{ color: 'var(--text-faint)' }}>Aucune anomalie déclarée.</div> : (
                <div style={{ overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                    <thead><tr><th style={th}>Titre</th><th style={th}>Déclarée le</th><th style={th}>Statut</th></tr></thead>
                    <tbody>{mesAnomalies.map(a => (
                      <tr key={a.id}>
                        <td style={{ ...td, fontWeight: 600 }}>{a.title}</td>
                        <td style={{ ...td, whiteSpace: 'nowrap' }}>{quand(a.created_at)}</td>
                        <td style={td}><Badge tone={a.status === 'resolved' ? 'success' : 'warning'}>
                          {a.status === 'resolved' ? 'Résolue' : 'Ouverte'}</Badge></td>
                      </tr>))}
                    </tbody>
                  </table>
                </div>
              )
            )}
          </Card>
        </div>
      </div>
    );
  }

  if (ecran === 'actions') {
    const quand = (e) => (e.timestamp || '').replace('T', ' ').slice(0, 19);
    const decrire = (e) => {
      const d = e.detail || {};
      if (e.event === 'modif_affichage') {
        const bouts = [];
        if ((d.masques || []).length) bouts.push('masqué : ' + d.masques.join(', '));
        if ((d.demasques || []).length) bouts.push('affiché : ' + d.demasques.join(', '));
        if ((d.renommes || []).length) bouts.push('renommé : ' + d.renommes.join(', '));
        if (d.reordonne) bouts.push('réordonné');
        return 'Affichage « ' + (d.vue || '?') + ' » — ' + (bouts.join(' ; ') || 'aucun changement');
      }
      if (e.event === 'publication') return 'Publié « ' + (d.connexion || '?') + ' » vers ' + (d.groupe || '?');
      if (e.event === 'retrait_publication') return 'Retiré « ' + (d.connexion || '?') + ' » de ' + (d.groupe || '?');
      if (e.event === 'publication_application') return 'Application « ' + (d.connexion || '?') + ' » : libellé/icône/catégorie';
      if (e.event === 'bastion_kill') return 'Navigateur confiné fermé (' + (d.cname || '?') + ')';
      return e.event || e.message || '—';
    };
    return (
      <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
        {window.PageHeader({
          title: 'Journal des actions',
          actions: <Button variant="secondary" icon={<I n="refresh-cw" />} onClick={chargerActions}>Rafraîchir</Button>,
        })}
        <div style={{ flex: 1, overflowY: 'auto', padding: 32, display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div style={{ color: 'var(--text-muted)', fontSize: 13 }}>
            Qui a modifié l'affichage ou publié quoi, et quand. Les 100 dernières actions.
          </div>
          {actErr && <Banner tone="danger" title="Journal indisponible">{actErr}</Banner>}
          <Card>
            {actions === null ? <div style={{ color: 'var(--text-faint)' }}>Chargement…</div> : (
              actions.length === 0 ? <div style={{ color: 'var(--text-faint)' }}>Aucune action enregistrée.</div> : (
                <div style={{ overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                    <thead><tr><th style={th}>Quand</th><th style={th}>Qui</th><th style={th}>Action</th></tr></thead>
                    <tbody>{actions.map((e, i) => (
                      <tr key={i}>
                        <td style={{ ...td, whiteSpace: 'nowrap' }}>{quand(e)}</td>
                        <td style={{ ...td, fontWeight: 600, whiteSpace: 'nowrap' }}>{e.username || '—'}</td>
                        <td style={td}>{decrire(e)}</td>
                      </tr>))}
                    </tbody>
                  </table>
                </div>
              )
            )}
          </Card>
        </div>
      </div>
    );
  }

  const sso = (sessions && sessions.sso) || [];
    const tunnels = (sessions && sessions.tunnels) || [];
    return (
      <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
        {window.PageHeader({
          title: 'Qui est connecté',
          actions: <Button variant="secondary" icon={<I n="refresh-cw" />} onClick={chargerSessions}>Rafraîchir</Button>,
        })}
        <div style={{ flex: 1, overflowY: 'auto', padding: 32, display: 'flex', flexDirection: 'column', gap: 20 }}>
          {sessErr && <Banner tone="danger" title="Source indisponible">{sessErr}</Banner>}

          <Card>
            <div style={{ fontWeight: 600, marginBottom: 4 }}>Sessions du portail</div>
            <div style={{ color: 'var(--text-muted)', fontSize: 13, marginBottom: 12 }}>
              Une ligne par poste connecté (session d'authentification).
            </div>
            {sessions === null ? <div style={{ color: 'var(--text-faint)' }}>Chargement…</div> : (
              sso.length === 0 ? <div style={{ color: 'var(--text-faint)' }}>Personne n'est connecté au portail.</div> : (
                <div style={{ overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                    <thead><tr><th style={th}>Utilisateur</th><th style={th}>Adresse</th><th style={th}>Inactivité</th><th style={th}></th></tr></thead>
                    <tbody>{sso.map((s, i) => (
                      <tr key={i}>
                        <td style={{ ...td, fontWeight: 600 }}>{s.username || '—'}</td>
                        <td style={td}>{s.ip || '—'}</td>
                        <td style={td}>{s.idleSecs !== undefined && s.idleSecs !== null ? (s.idleSecs + ' s') : '—'}</td>
                        <td style={td}>
                          {s.username && <Button variant="ghost" size="sm" icon={<I n="log-out" />}
                            disabled={deconnexionEnCours === s.username}
                            onClick={() => deconnecter(s.username)}>Déconnecter</Button>}
                        </td>
                      </tr>))}
                    </tbody>
                  </table>
                </div>
              )
            )}
          </Card>

          <Card>
            <div style={{ fontWeight: 600, marginBottom: 4 }}>Sessions distantes en cours</div>
            <div style={{ color: 'var(--text-muted)', fontSize: 13, marginBottom: 12 }}>
              Connexions Guacamole réellement ouvertes en ce moment.
            </div>
            {sessions === null ? <div style={{ color: 'var(--text-faint)' }}>Chargement…</div> : (
              tunnels.length === 0 ? <div style={{ color: 'var(--text-faint)' }}>Aucune session distante ouverte.</div> : (
                <div style={{ overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                    <thead><tr><th style={th}>Utilisateur</th><th style={th}>Connexion</th><th style={th}>Depuis</th></tr></thead>
                    <tbody>{tunnels.map((t, i) => (
                      <tr key={i}>
                        <td style={{ ...td, fontWeight: 600 }}>{t.username || '—'}</td>
                        <td style={td}>{t.connection || '—'}</td>
                        <td style={td}>{t.start ? String(t.start).replace('T', ' ').slice(0, 16) : '—'}</td>
                      </tr>))}
                    </tbody>
                  </table>
                </div>
              )
            )}
          </Card>
        </div>
      </div>
    );

}

window.Correspondants = Correspondants;
