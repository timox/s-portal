/* pomeguac — activity-beacon.js  (TEMPLATE réutilisable)
 *
 * BUT : faire compter l'activité d'une app SANS client OIDC (akvorado,
 * GLPI, Zabbix… — tout ce qui passe par l'auth-request oauth2-proxy) dans la
 * surveillance d'inactivité du portail (IdleWarning). Sans ça, l'utilisateur est
 * actif dans l'app mais l'onglet portail ne le voit pas -> verrou + logout au bout
 * de `inactivityLockSecs` (5 min par défaut).
 *
 * PRINCIPE : sur activité DOM réelle, on écrit un cookie horodaté sur le domaine
 * PARENT (partagé par tous les sous-domaines, ex. .example.com). L'IdleWarning du
 * portail lit ce cookie à chaque tick ; s'il est frais, il considère l'utilisateur
 * actif — exactement comme il le fait déjà pour les tunnels Guacamole
 * (activeTunnels). Quand l'utilisateur s'arrête, plus d'écriture -> le cookie
 * périme (max-age) -> le décompte d'inactivité reprend normalement.
 *
 * POSE :
 *   - App SERVIE PAR LE PORTAIL / même site :
 *       <script src="/activity-beacon.js" defer></script>
 *   - Autre site (autre sous-domaine) : copie-colle ce contenu en inline, ou
 *       <script src="https://portail.<domaine>/activity-beacon.js" defer></script>
 *
 * CONFIG (optionnelle, à définir AVANT le script) :
 *   window.POMEGUAC_ACTIVITY_DOMAIN = ".example.com"; // sinon auto (2 derniers labels)
 *
 * NB : cookie non-httponly (posé/lu par JS), SameSite=Lax, Secure en https. Il ne
 * contient qu'un horodatage (aucune donnée sensible). Doit valoir le MÊME nom que
 * celui lu par IdleWarning.jsx (pomeguac_activity).
 */
(function () {
  var COOKIE = 'pomeguac_activity';
  var WRITE_THROTTLE_MS = 10000;   // au plus une écriture toutes les 10 s
  var COOKIE_MAX_AGE = 120;        // s : périme vite si l'activité cesse

  function parentDomain() {
    if (window.POMEGUAC_ACTIVITY_DOMAIN) return window.POMEGUAC_ACTIVITY_DOMAIN;
    var h = location.hostname;
    if (/^[0-9.]+$/.test(h) || h.indexOf('.') < 0) return h;   // IP ou hôte nu : pas de domaine parent
    return '.' + h.split('.').slice(-2).join('.');             // ex. .example.com
  }

  var domain = parentDomain();
  var secure = location.protocol === 'https:' ? '; Secure' : '';
  var last = 0;

  function stamp() {
    var now = Date.now();
    if (now - last < WRITE_THROTTLE_MS) return;
    last = now;
    document.cookie = COOKIE + '=' + now + '; domain=' + domain +
      '; path=/; max-age=' + COOKIE_MAX_AGE + '; SameSite=Lax' + secure;
  }

  ['mousedown', 'keydown', 'wheel', 'touchstart', 'scroll', 'pointerdown']
    .forEach(function (e) { window.addEventListener(e, stamp, { passive: true }); });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') stamp();
  });
  stamp();   // ouverture de la page = activité
})();
