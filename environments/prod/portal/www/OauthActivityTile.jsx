/* OauthActivityTile — dernière activité authentifiée, par utilisateur.
 *
 * D'OÙ VIENT LA DONNÉE. Chaque requête HTTP authentifiée, quelle que soit
 * l'application visée, déclenche une sous-requête `auth-request` de HAProxy vers
 * oauth2-proxy. Celui-ci en journalise une ligne nominative et horodatée à la
 * seconde. C'est le seul point de la chaîne qui voit passer TOUT le trafic
 * authentifié — portail, Akvorado, et le reste.
 *
 * Lecture seule, via le contrat existant `GET /api/logs?host=&file=&tail=N`.
 * Cette tuile ne modifie rien : ni le verrou d'inactivité, ni la trace de
 * session, ni le comptage d'activité du portail. Elle donne à voir, rien d'autre.
 *
 * CE QUI EST LISIBLE, ET CE QUI NE L'EST PAS. La ligne porte QUI (le courriel),
 * QUAND (horodatage), D'OÙ (IP appelante) et le statut. Elle ne porte PAS
 * l'application visée : le chemin journalisé est toujours `/oauth2/auth`, la
 * sous-requête d'authentification, jamais l'URL d'origine. On ne l'invente pas
 * par corrélation d'horodatages avec le journal HAProxy — on affiche ce qui est
 * écrit.
 */
const LOG_FILE = 'oauth2-proxy.log';
const TAIL = 2000;   // plafond serveur (api_v2 : max 2000)

// Format : Aug 11 21:21:01 host oauth2-proxy[pid] <ip> - <reqid> - <user>
//          [2026/08/11 19:21:01] <upstream> <methode> - "<chemin>" HTTP/1.1
//          "<user-agent>" <statut> <taille> <duree>
const LINE_RE = new RegExp(
  '^\\w{3}\\s+\\d+\\s+[\\d:]{8}\\s+\\S+\\s+oauth2-proxy\\[\\d+\\]\\s+' +
  '(\\S+)\\s+-\\s+\\S+\\s+-\\s+(\\S+)\\s+' +
  '\\[([^\\]]+)\\]\\s+\\S+\\s+(\\S+)\\s+\\S+\\s+"([^"]*)"\\s+\\S+\\s+"[^"]*"\\s+(\\d{3})'
);

// L'horodatage entre crochets est en UTC (constaté : 21:21 en syslog local =
// 19:21 entre crochets). On le convertit explicitement plutôt que de laisser
// le navigateur deviner.
function parseUtc(s) {
  const m = /^(\d{4})\/(\d{2})\/(\d{2})\s+(\d{2}):(\d{2}):(\d{2})/.exec(s || '');
  if (!m) return null;
  return Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]);
}

function since(ms) {
  if (ms == null) return '—';
  const s = Math.max(0, Math.floor((Date.now() - ms) / 1000));
  if (s < 60) return s + ' s';
  if (s < 3600) return Math.floor(s / 60) + ' min';
  if (s < 86400) return Math.floor(s / 3600) + ' h';
  return Math.floor(s / 86400) + ' j';
}

function clock(ms) {
  if (ms == null) return '—';
  const d = new Date(ms);
  const p = n => String(n).padStart(2, '0');
  return p(d.getDate()) + '/' + p(d.getMonth() + 1) + ' ' + p(d.getHours()) + ':' +
         p(d.getMinutes()) + ':' + p(d.getSeconds());
}

// Agrège les lignes par utilisateur. Les lignes anonymes (`-` en position
// utilisateur : sondes, /ping, requêtes non authentifiées) sont écartées :
// elles ne disent rien de l'activité de quelqu'un.
function aggregate(lines) {
  const byUser = new Map();
  let parsed = 0, anonymous = 0, oldest = null, newest = null;
  for (const raw of lines) {
    const m = LINE_RE.exec(String(raw));
    if (!m) continue;
    parsed++;
    const [, ip, user, ts, method, path, status] = m;
    const at = parseUtc(ts);
    if (at != null) {
      if (oldest == null || at < oldest) oldest = at;
      if (newest == null || at > newest) newest = at;
    }
    if (!user || user === '-') { anonymous++; continue; }
    let e = byUser.get(user);
    if (!e) { e = { user, last: null, count: 0, ips: new Set(), status: '', method: '', path: '' }; byUser.set(user, e); }
    e.count++;
    e.ips.add(ip);
    if (e.last == null || (at != null && at >= e.last)) {
      e.last = at; e.status = status; e.method = method; e.path = path;
    }
  }
  const rows = Array.from(byUser.values()).sort((a, b) => (b.last || 0) - (a.last || 0));
  return { rows, parsed, anonymous, oldest, newest };
}

function OauthActivityTile({ tick }) {
  const [host, setHost] = React.useState(null);
  const [state, setState] = React.useState({ loading: true, err: null, agg: null, lines: 0 });

  // Découverte de l'hôte porteur du journal : on ne code pas l'IP du cœur en
  // dur. Faite une seule fois, pas à chaque rafraîchissement.
  React.useEffect(() => {
    let alive = true;
    window.PortalAPI.apiJson('/api/logs')
      .then(d => {
        const hosts = (d && d.hosts) || [];
        return Promise.all(hosts.map(h =>
          window.PortalAPI.apiJson('/api/logs?host=' + encodeURIComponent(h))
            .then(r => ((r && r.files) || []).indexOf(LOG_FILE) >= 0 ? h : null)
            .catch(() => null)
        ));
      })
      .then(found => {
        if (!alive) return;
        const h = (found || []).filter(Boolean)[0] || null;
        if (!h) setState(s => ({ ...s, loading: false, err: 'Aucun hôte ne porte ' + LOG_FILE }));
        else setHost(h);
      })
      .catch(e => { if (alive) setState(s => ({ ...s, loading: false, err: String((e && e.message) || e) })); });
    return () => { alive = false; };
  }, []);

  React.useEffect(() => {
    if (!host) return;
    let alive = true;
    setState(s => ({ ...s, loading: true }));
    window.PortalAPI.apiJson('/api/logs?host=' + encodeURIComponent(host) + '&file=' + encodeURIComponent(LOG_FILE) + '&tail=' + TAIL)
      .then(d => {
        if (!alive) return;
        const lines = (d && d.lines) || [];
        setState({ loading: false, err: null, agg: aggregate(lines), lines: lines.length });
      })
      .catch(e => { if (alive) setState(s => ({ ...s, loading: false, err: String((e && e.message) || e) })); });
    return () => { alive = false; };
  }, [host, tick]);

  const agg = state.agg;
  return (
    <Tile icon="key-round" title="Activité authentifiée (oauth2-proxy)" tag={state.err ? 'ERR' : 'OK'}
      desc={"Dernière requête authentifiée par utilisateur, lue dans le journal d'oauth2-proxy. " +
            "Toute requête vers une application du portail y passe. Lecture seule : cette vue " +
            "n'influence ni le verrou d'inactivité ni la trace de session."}>
      {state.err && <TileError err={{ msg: state.err }} />}
      {state.loading && !agg && <Loading />}
      {agg && (
        <React.Fragment>
          <div style={{ fontSize: 12, opacity: 0.7, marginBottom: 8 }}>
            Fenêtre : {state.lines} ligne(s) lue(s), {agg.parsed} exploitable(s)
            {agg.anonymous > 0 && <span> · {agg.anonymous} sans utilisateur (sondes, requêtes non authentifiées)</span>}
            {agg.oldest != null && <span> · de {clock(agg.oldest)} à {clock(agg.newest)}</span>}
          </div>
          {agg.rows.length === 0 && <Banner tone="warning" title="Aucune activité nominative">
            Aucune ligne de ce journal ne porte d'utilisateur sur la fenêtre lue.
          </Banner>}
          {agg.rows.length > 0 && (
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
              <thead>
                <tr style={{ textAlign: 'left', opacity: 0.6 }}>
                  <th>Utilisateur</th><th>Dernière activité</th><th>Il y a</th>
                  <th>Requêtes</th><th>IP appelante</th><th>Statut</th>
                </tr>
              </thead>
              <tbody>
                {agg.rows.map(r => (
                  <tr key={r.user} style={{ borderTop: '1px solid rgba(127,127,127,.2)' }}>
                    <td>{r.user}</td>
                    <td>{clock(r.last)}</td>
                    <td>{since(r.last)}</td>
                    <td>{r.count}</td>
                    <td>{Array.from(r.ips).join(', ')}</td>
                    <td>{r.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div style={{ fontSize: 12, opacity: 0.6, marginTop: 10 }}>
            L'application visée n'est pas lisible ici : oauth2-proxy journalise le chemin de la
            sous-requête d'authentification (<code>/oauth2/auth</code>), jamais l'URL d'origine.
          </div>
        </React.Fragment>
      )}
    </Tile>
  );
}

window.OauthActivityTile = OauthActivityTile;
