/* IdleWarning — verrou d'inactivité du portail (modèle A : inactivité CLIENT).
 *
 * POURQUOI CE MODÈLE. L'ancienne version dérivait le temps restant du `lastAccess`
 * de la session Keycloak. Mais dans notre montage auth-request-only, `lastAccess`
 * n'avance que sur le refresh de token oauth2-proxy (toutes les `cookie_refresh`
 * = 5 min), lui-même provoqué par CE sondage. `lastAccess` suivait donc une dent de
 * scie de 5 min décorrélée de l'activité réelle : le verrou était erratique et
 * « Rester connecté » (qui tapait /api/user = userinfo, sans refresh) ne levait
 * rien. Cf KNOWN-ISSUES.md #9 + docs/03-architecture/sessions-causalite.mmd.
 *
 * CE QUI FAIT FOI MAINTENANT :
 *   - INACTIVITÉ = absence d'activité DOM réelle (mousedown/keydown/scroll/touch),
 *     mesurée côté client. Passé `inactivityLockSecs`, l'overlay se verrouille avec
 *     un décompte de `lockCountdownSecs`. Toute interaction AVANT le verrou réarme
 *     le timer ; une fois verrouillé, SEUL « Rester connecté » réarme (l'overlay
 *     capture le reste, sinon un clic parasite prolongerait la session à l'insu de
 *     l'utilisateur).
 *   - Les SEUILS viennent du serveur (/api/users/me/sessions : inactivityLockSecs,
 *     lockCountdownSecs) — l'admin les règle dans « Politique TTL > Sessions ».
 *   - Keycloak reste l'AUTORITÉ pour la borne absolue (maxRemainingSecs) et pour la
 *     PROPAGATION du logout : si la session SSO disparaît (logout manuel Guacamole,
 *     max lifespan, kill ailleurs), le sondage voit active:false -> forceLogout.
 *
 * À zéro (décompte écoulé, ou session déjà morte, ou max lifespan atteint) on FORCE :
 * DELETE /api/users/me/sessions (kill SSO Keycloak) puis /logout (iframe ?slo=1 ->
 * token Guacamole, puis /oauth2/sign_out).
 *
 * BORNE ABSOLUE (maxRemainingSecs) : Keycloak ne la prolonge JAMAIS, quelle que
 * soit l'activité — contrairement au verrou d'inactivité ci-dessus, elle n'est PAS
 * suspendue par un tunnel Guacamole actif ni par le beacon des apps sœurs. Sans
 * avertissement dédié, une session activement utilisée (ex. tunnel RDP en cours)
 * était coupée sans préavis à l'heure pile (constaté le 19/09/2026, KNOWN-ISSUES.md).
 * Un second avertissement, distinct de celui d'inactivité, se déclenche donc dans
 * les MAX_LIFESPAN_WARNING_SECS dernières secondes, quelle que soit l'activité.
 * Aucun moyen de la repousser (« Rester connecté » n'agit que sur oauth2-proxy,
 * pas sur Keycloak) : le seul bouton proposé, « Se reconnecter maintenant »,
 * ferme donc TOUT (Guacamole compris) puis relance — même effet que « Se
 * déconnecter », en plus rapide vers un nouveau login. Voir `reconnect()`.
 */
(function () {
  const POLL_MS = 30000;   // sondage session (propagation logout + borne absolue)
  const TICK_MS = 1000;    // horloge locale d'inactivité
  const MAX_LIFESPAN_WARNING_SECS = 60;   // préavis avant la borne absolue Keycloak
  // Activité des apps SŒURS sans client OIDC (akvorado, GLPI…) : elles
  // posent un cookie horodaté `pomeguac_activity` sur le domaine parent via
  // activity-beacon.js. Si ce cookie est FRAIS, l'utilisateur est actif ailleurs
  // -> on ne verrouille pas (même logique que les tunnels Guacamole actifs).
  const BEACON_FRESH_MS = 30000;
  function beaconActivityTs() {
    const m = document.cookie.match(/(?:^|;\s*)pomeguac_activity=(\d+)/);
    return m ? Number(m[1]) : 0;
  }

  function IdleWarning() {
    const [locked, setLocked] = React.useState(false);
    const [remaining, setRemaining] = React.useState(null);   // décompte affiché (s)
    const [busy, setBusy] = React.useState(false);

    // Seuils serveur (repli prudent avant la 1re réponse de l'API).
    const inactivityLock = React.useRef(300);   // s d'inactivité avant verrou
    const lockCountdown = React.useRef(120);    // s de décompte une fois verrouillé
    const maxRemaining = React.useRef(null);    // borne absolue Keycloak (s), au dernier sondage
    const maxRemainingAt = React.useRef(0);     // Date.now() du sondage ayant fixé maxRemaining
    const lockReason = React.useRef('idle');    // 'idle' | 'max_lifespan' — pilote le texte affiché

    const lastActivity = React.useRef(Date.now());  // dernière activité DOM (ms)
    const poller = React.useRef(null);
    const ticker = React.useRef(null);
    const dying = React.useRef(false);          // déconnexion en cours : ne plus rien faire
    const lockedRef = React.useRef(false);      // miroir de `locked` pour les listeners DOM
    const opened = React.useRef(false);         // session_open émis une seule fois
    const wasLocked = React.useRef(false);      // transitions de verrou (trace)
    const activeTunnels = React.useRef(0);      // tunnels Guacamole actifs (dernier sondage)

    const base = (window.PortalAPI && window.PortalAPI.base) || '';

    // TÉLÉMÉTRIE UI best-effort : jamais bloquant. Le serveur IMPOSE l'identité
    // (X-Forwarded-User) et la provenance — le navigateur n'est pas une source d'audit.
    const postEvent = React.useCallback((event, detail) => {
      try {
        fetch(base + '/api/session-events', {
          method: 'POST', credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ event: event, detail: detail || {} }),
        }).catch(function () {});
      } catch (e) { /* jamais bloquant */ }
    }, [base]);

    const clearTimers = React.useCallback(() => {
      if (poller.current) { clearTimeout(poller.current); poller.current = null; }
      if (ticker.current) { clearInterval(ticker.current); ticker.current = null; }
    }, []);

    // Déconnexion TOTALE : Keycloak d'abord (tue les sessions SSO -> tous les clients),
    // puis /logout du portail (token Guacamole, cookie oauth2-proxy). Si l'appel échoue,
    // on part quand même : /logout appelle /oauth2/sign_out -> end_session Keycloak.
    const forceLogout = React.useCallback((reason) => {
      if (dying.current) return;
      dying.current = true;
      clearTimers();
      postEvent('forced_logout', { reason: reason || 'unspecified' });
      const go = () => { window.location.href = base + '/logout'; };
      fetch(base + '/api/users/me/sessions', { method: 'DELETE', credentials: 'same-origin' })
        .then(go).catch(go);
    }, [base, clearTimers, postEvent]);

    // Réarme le timer d'inactivité (activité réelle ou « Rester connecté »).
    const arm = React.useCallback(() => {
      lastActivity.current = Date.now();
      if (lockedRef.current) {
        lockedRef.current = false;
        setLocked(false);
        setRemaining(null);
        postEvent('unlock', {});
      }
    }, [postEvent]);

    // Écoute l'activité DOM. TANT QUE non verrouillé, toute interaction réarme. Une
    // fois VERROUILLÉ, on n'écoute plus : l'overlay capture les évènements et seul le
    // bouton « Rester connecté » (arm) peut relancer la session.
    React.useEffect(() => {
      const onActivity = () => { if (!lockedRef.current && !dying.current) lastActivity.current = Date.now(); };
      const evs = ['mousedown', 'keydown', 'wheel', 'touchstart', 'scroll'];
      evs.forEach(e => window.addEventListener(e, onActivity, { passive: true }));
      return () => evs.forEach(e => window.removeEventListener(e, onActivity));
    }, []);

    // Horloge locale : chaque seconde, mesure l'inactivité réelle et pilote le verrou.
    React.useEffect(() => {
      ticker.current = setInterval(() => {
        if (dying.current) return;

        // BORNE ABSOLUE Keycloak : évaluée EN PREMIER, avant toute suppression par
        // activité — un tunnel actif ou le beacon des apps sœurs ne la repoussent
        // jamais (cf. en-tête du fichier). Valeur interpolée depuis le dernier
        // sondage (30 s) pour un décompte à la seconde près.
        if (maxRemaining.current != null) {
          const maxNow = maxRemaining.current - Math.floor((Date.now() - maxRemainingAt.current) / 1000);
          if (maxNow <= 0) { forceLogout('max_lifespan'); return; }
          if (maxNow <= MAX_LIFESPAN_WARNING_SECS) {
            if (!lockedRef.current || lockReason.current !== 'max_lifespan') {
              lockedRef.current = true;
              lockReason.current = 'max_lifespan';
              setLocked(true);
              postEvent('max_lifespan_warning', { maxRemainingSecs: maxNow });
            }
            setRemaining(maxNow);
            wasLocked.current = true;
            return;   // la borne absolue prime sur l'avertissement d'inactivité
          }
        }
        // Si on sort de la fenêtre de préavis max_lifespan (nouveau sondage l'a
        // repoussée — session renouvelée ailleurs) sans être par ailleurs verrouillé
        // pour inactivité, on lève le verrou.
        if (lockedRef.current && lockReason.current === 'max_lifespan') {
          lockedRef.current = false;
          setLocked(false);
          setRemaining(null);
        }

        // Session Guacamole ACTIVE (dernier sondage) = activité réelle : l'utilisateur
        // est dans un autre onglet, le navigateur gèle/throttle les timers du portail et
        // l'inactivité DOM devient trompeuse. Tant qu'un tunnel est actif -> jamais de
        // verrou ni de logout POUR INACTIVITÉ (la borne absolue ci-dessus reste active),
        // et on DÉVERROUILLE si on s'était verrouillé pour inactivité.
        if (activeTunnels.current > 0) {
          lastActivity.current = Date.now();
          if (lockedRef.current && lockReason.current === 'idle') { lockedRef.current = false; setLocked(false); setRemaining(null); }
          return;
        }
        // Activité dans une app sœur (akvorado…) via le cookie beacon :
        // même traitement qu'un tunnel Guacamole actif -> pas de verrou d'inactivité.
        const bTs = beaconActivityTs();
        if (bTs && Date.now() - bTs < BEACON_FRESH_MS) {
          lastActivity.current = Date.now();
          if (lockedRef.current && lockReason.current === 'idle') { lockedRef.current = false; setLocked(false); setRemaining(null); }
          return;
        }
        const idle = Math.floor((Date.now() - lastActivity.current) / 1000);
        const lockAt = inactivityLock.current;
        const budget = lockAt + lockCountdown.current;
        if (idle >= budget) { forceLogout('idle_timeout'); return; }   // décompte écoulé
        if (idle >= lockAt) {
          const left = budget - idle;                     // secondes avant logout
          if (!lockedRef.current) {
            lockedRef.current = true;
            lockReason.current = 'idle';
            setLocked(true);
            postEvent('idle_warning', { idleSecs: idle, lockCountdownSecs: lockCountdown.current });
          }
          setRemaining(left);
        }
        wasLocked.current = lockedRef.current;
      }, TICK_MS);
      return () => { if (ticker.current) { clearInterval(ticker.current); ticker.current = null; } };
    }, [forceLogout, postEvent]);

    // Sondage session : NE PILOTE PLUS l'inactivité. Il sert (1) à récupérer les
    // seuils serveur, (2) à la borne absolue Keycloak (maxRemainingSecs), (3) à la
    // PROPAGATION du logout (active:false -> forceLogout). Best-effort.
    const pollRef = React.useRef(null);
    const schedule = React.useCallback((ms) => {
      if (poller.current) clearTimeout(poller.current);
      poller.current = setTimeout(() => { if (pollRef.current) pollRef.current(); }, ms);
    }, []);
    const poll = React.useCallback(() => {
      if (dying.current) return;
      fetch(base + '/api/users/me/sessions', { credentials: 'same-origin' })
        .then(r => (r.ok ? r.json() : Promise.reject(r.status)))
        .then(d => {
          if (dying.current) return;
          if (d.active === false) {
            // PRÉCISION DE LA TRACE : le sondage voit active:false SANS savoir pourquoi
            // (Keycloak ne renvoie qu'une liste de sessions vide, pas une cause). On
            // infère la borne absolue si le dernier maxRemainingSecs connu, extrapolé à
            // maintenant, est déjà à 0 — sinon la session a bien été fermée ailleurs.
            const maxAtDetection = maxRemaining.current != null
              ? maxRemaining.current - Math.floor((Date.now() - maxRemainingAt.current) / 1000)
              : null;
            forceLogout(maxAtDetection != null && maxAtDetection <= 0 ? 'max_lifespan' : 'session_ended');
            return;
          }
          // Tunnels Guacamole actifs (dernier sondage connu) -> pilote le ticker, qui
          // empêche verrou et logout tant que > 0 (activité réelle dans un autre onglet).
          activeTunnels.current = Number(d.activeTunnels) > 0 ? Number(d.activeTunnels) : 0;
          if (Number.isFinite(Number(d.inactivityLockSecs))) inactivityLock.current = Number(d.inactivityLockSecs);
          if (Number.isFinite(Number(d.lockCountdownSecs))) lockCountdown.current = Number(d.lockCountdownSecs);
          const mx = Number(d.maxRemainingSecs);
          if (Number.isFinite(mx)) {
            maxRemaining.current = mx;
            maxRemainingAt.current = Date.now();
            if (mx <= 0) { forceLogout('max_lifespan'); return; }   // filet de sécurité si le ticker a été throttlé
          }
          schedule(POLL_MS);
        })
        .catch((e) => {
          // 401 = auth-request oauth2-proxy KO : session morte (cookie orphelin,
          // expiration, logout ailleurs) -> déconnexion propre.
          if (e === 401) { postEvent('session_lost', { status: 401 }); forceLogout('session_lost'); return; }
          // Autre erreur (réseau, 5xx) : on ne déconnecte PAS, on réessaie.
          if (!dying.current) schedule(POLL_MS);
        });
    }, [base, forceLogout, schedule, postEvent]);
    React.useEffect(() => { pollRef.current = poll; }, [poll]);

    React.useEffect(() => {
      if (!opened.current) { opened.current = true; postEvent('session_open', {}); }
    }, [postEvent]);

    React.useEffect(() => {
      poll();
      return clearTimers;
    }, [poll, clearTimers]);

    // « Rester connecté » : réarme le timer local (l'interaction EST l'activité). On
    // touche aussi un endpoint authentifié pour laisser oauth2-proxy rafraîchir la
    // session si elle a dépassé cookie_refresh (borne Keycloak repoussée d'autant),
    // mais l'autorité du verrou est désormais purement locale.
    const stay = React.useCallback(() => {
      if (busy || dying.current) return;
      setBusy(true);
      arm();
      fetch(base + '/api/users/me/sessions', { credentials: 'same-origin' })
        .catch(() => {})
        .then(() => { setBusy(false); });
    }, [base, busy, arm]);

    // « Se reconnecter maintenant » (borne absolue uniquement). NE PAS confondre
    // avec un simple /oauth2/sign_in : tant que la session Keycloak sous-jacente
    // est valide, ce point d'entrée la RÉUTILISE en silence (c'est le principe
    // même du SSO) — il ne repousse PAS ssoSessionMaxLifespan, dont le compteur
    // est attaché au début de la session, pas à chaque nouvelle autorisation
    // client. Forcer une vraie ré-authentification (prompt=login) exigerait le
    // format de config "alpha" d'oauth2-proxy (non utilisé ici) : hors de portée
    // de ce correctif. La SEULE façon fiable d'obtenir une session neuve est
    // donc de fermer réellement la session en cours — comme « Se déconnecter »,
    // ce bouton coupe donc AUSSI Guacamole (aucun moyen de l'éviter) ; il ne se
    // distingue que par une raison de trace dédiée et un message honnête.
    const reconnect = React.useCallback(() => {
      postEvent('reconnect_initiated', {});
      forceLogout('user_reconnect');
    }, [postEvent, forceLogout]);

    if (!locked) return null;
    const isMaxLifespan = lockReason.current === 'max_lifespan';

    // VERROU : l'overlay couvre tout, capture clics et clavier. Rien ne « passe au
    // travers » pour prolonger la session à l'insu de l'utilisateur.
    const swallow = (e) => { e.stopPropagation(); };
    const overlay = {
      position: 'fixed', inset: 0, background: 'rgba(15,18,26,.72)',
      display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 10000,
      backdropFilter: 'blur(2px)',
    };
    const card = {
      background: 'var(--surface-card)', border: '1px solid var(--border-default)',
      borderRadius: 'var(--radius-lg)', padding: 24, width: 'min(440px, calc(100vw - 32px))',
      boxShadow: '0 24px 60px rgba(0,0,0,.35)', fontFamily: 'var(--font-sans)',
    };
    const btn = {
      borderRadius: 'var(--radius-md)', padding: '9px 16px', fontSize: 14,
      fontWeight: 600, cursor: 'pointer', border: '1px solid transparent',
    };

    return (
      <div style={overlay} role="dialog" aria-modal="true" aria-labelledby="idle-title"
           onMouseDown={swallow} onClick={swallow} onKeyDown={swallow}>
        <div style={card} onMouseDown={swallow} onClick={swallow}>
          <div id="idle-title" style={{ fontSize: 17, fontWeight: 700, color: 'var(--text-strong)', marginBottom: 10 }}>
            {isMaxLifespan ? 'Durée maximale de session atteinte' : 'La session va expirer'}
          </div>
          <div style={{ fontSize: 14, color: 'var(--text-muted)', lineHeight: 1.55, marginBottom: 20 }}>
            {isMaxLifespan ? (
              <React.Fragment>
                Par sécurité, déconnexion dans <strong style={{ color: 'var(--text-strong)' }}>{remaining}&nbsp;s</strong> — durée
                maximale de session atteinte, quelle que soit l'activité en cours. Impossible
                de la prolonger : toutes les sessions ouvertes seront fermées, y compris
                Guacamole, que vous agissiez ou non. « Se reconnecter maintenant » le fait tout
                de suite, à votre initiative, plutôt que d'attendre la coupure automatique.
              </React.Fragment>
            ) : (
              <React.Fragment>
                Par sécurité, déconnexion dans <strong style={{ color: 'var(--text-strong)' }}>{remaining}&nbsp;s</strong> faute d'activité.
                Toutes les sessions ouvertes seront fermées, y compris Guacamole.
                Rester connecté ?
              </React.Fragment>
            )}
          </div>
          <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end' }}>
            <button
              style={{ ...btn, background: 'transparent', color: 'var(--text-muted)', borderColor: 'var(--border-default)' }}
              onClick={() => forceLogout('user_logout')}>Se déconnecter</button>
            {isMaxLifespan ? (
              <button
                style={{ ...btn, background: 'var(--accent)', color: '#fff' }}
                onClick={reconnect}>Se reconnecter maintenant</button>
            ) : (
              <button
                style={{ ...btn, background: 'var(--accent)', color: '#fff', opacity: busy ? 0.6 : 1 }}
                disabled={busy}
                onClick={stay}>{busy ? 'Vérification…' : 'Rester connecté'}</button>
            )}
          </div>
        </div>
      </div>
    );
  }

  window.IdleWarning = IdleWarning;
})();
