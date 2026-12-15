/**
 * Guacamole logout redirect extension.
 *
 * Apache Guacamole 1.6 n'implemente PAS le logout OIDC (ni RP-initiated, ni
 * back-channel) : cliquer "Deconnexion" ne tue que la session locale, la session
 * SSO Keycloak reste active -> "reconnexion" silencieuse. Et l'IdP ne peut pas
 * fermer Guacamole. Cf https://issues.apache.org/jira/browse/GUACAMOLE-519
 * (SLO OpenID, corrige seulement en 1.7/main) et GUACAMOLE-758 (l'IdP ne ferme
 * pas Guacamole, duplicate de 519). Cette extension est le contournement.
 *
 * 1) DECORATION du logout : apres l'invalidation native du jeton (POST /api/tokens,
 *    verifie par test le 19/09/2026 — guacamole-common-js n'utilise pas DELETE
 *    malgre ce qu'on pourrait attendre), le navigateur est redirige vers la page
 *    logout du portail (portail.<domain>/logout), qui ferme
 *    la session SSO Keycloak (/oauth2/sign_out + end_session). -> vrai prompt de
 *    login a la prochaine connexion.
 *
 * 2) DECLENCHEMENT PAR URL (?slo=1) : permet au PORTAIL de fermer la session
 *    Guacamole (sens portail -> Guacamole, impossible nativement). Le portail
 *    redirige le navigateur vers guacamole.<domain>/guacamole/?slo=1 ; on
 *    declenche alors le logout decore (kill Guacamole + redirection portail).
 *
 * 3) LIEN JETON <-> COMPTE PORTAIL : la session Guacamole (jeton en localStorage)
 *    survit a une deconnexion du portail si le rebond ?slo=1 n'a pas tue le jeton
 *    (onglet ferme, expiration, iframe). Le compte suivant connecte au portail
 *    retrouvait alors la session Guacamole du precedent (constate le 09/11/2026 :
 *    un utilisateur a vu la session d'un autre). Au chargement et a chaque retour sur l'onglet,
 *    on lit l'identite du portail (/oauth2/userinfo, meme hote, cookie oauth2-proxy)
 *    et on la compare au proprietaire du jeton :
 *      - session OpenID : le nom Guacamole EST le login portail -> comparaison directe ;
 *      - toute session : le jeton est lie au compte portail qui l'a vu naitre
 *        (une session json-auth porte le login AD, pas le login portail).
 *    Divergence, ou portail sans session -> invalidation locale du jeton (sans
 *    deconnecter le portail) puis rechargement : Guacamole repasse par Keycloak.
 *
 * URL portail deduite du hostname courant : guacamole.<domain> => portail.<domain>.
 * Sans configuration cote guacamole.properties.
 */

// Helper : URL de logout du portail deduite du hostname Guacamole courant.
function _portalLogoutUrl() {
    var parts = window.location.hostname.split('.');
    if (parts.length >= 2)
        return 'https://portail.' + parts.slice(-2).join('.') + '/logout';
    return '/';
}

angular.module('index').config(['$provide', function($provide) {

    $provide.decorator('authenticationService', ['$delegate', function($delegate) {

        var originalLogout = $delegate.logout;

        // Invalidation du jeton SANS redirection vers le portail : sert quand le
        // jeton n'appartient pas au compte portail courant, qu'il ne faut pas
        // deconnecter.
        $delegate.invalidateLocal = function() {
            return originalLogout.apply($delegate, arguments);
        };

        $delegate.logout = function() {
            // Logout natif (invalidation du jeton via POST /api/tokens, clear
            // state) PUIS redirection vers le portail. Quel que soit le resultat
            // de l'API (succes/echec),
            // l'utilisateur a demande a se deconnecter -> on quitte vers le portail.
            return originalLogout.apply($delegate, arguments).finally(function() {
                window.location.href = _portalLogoutUrl();
            });
        };

        return $delegate;
    }]);

}]);

// Declenchement du logout par URL (?slo=1), au demarrage de l'app.
angular.module('index').run(['authenticationService', function(authenticationService) {

    if (!/[?&]slo=1(?:&|$)/.test(window.location.search))
        return;

    // Token Guacamole present (session active) ? -> logout decore (kill + redirige).
    var token = authenticationService.getCurrentToken
        ? authenticationService.getCurrentToken() : null;

    if (token) {
        authenticationService.logout();
    } else {
        // Pas de session Guacamole a fermer -> on enchaine directement au portail,
        // sans laisser l'OIDC re-loger l'utilisateur.
        window.location.href = _portalLogoutUrl();
    }

}]);

// Lien jeton Guacamole <-> compte portail (cf. 3 en tete de fichier).
var _OWNER_KEY = 'pomeguac.tokenOwner';

angular.module('index').run(['$http', '$rootScope', '$window', 'authenticationService',
        function($http, $rootScope, $window, authenticationService) {

    if (/[?&]slo=1(?:&|$)/.test($window.location.search))
        return;

    var checking = false;
    var pending = false;

    var readOwner = function() {
        try { return JSON.parse($window.localStorage.getItem(_OWNER_KEY)) || {}; }
        catch (e) { return {}; }
    };

    // Le jeton est toujours invalide. Le rechargement, lui, n'a lieu qu'une fois
    // par 30 s et par onglet : une divergence persistante entre le nom Guacamole
    // et le login portail ne doit pas faire boucler l'onglet sur Keycloak.
    var drop = function() {
        $window.localStorage.removeItem(_OWNER_KEY);
        authenticationService.invalidateLocal()['finally'](function() {
            var last = Number($window.sessionStorage.getItem('pomeguac.dropAt')) || 0;
            if (Date.now() - last < 30000) {
                $window.console.error('logout-redirect : identite Guacamole differente du portail apres reconnexion');
                return;
            }
            $window.sessionStorage.setItem('pomeguac.dropAt', String(Date.now()));
            $window.location.reload();
        });
    };

    var check = function() {
        var token = authenticationService.getCurrentToken();
        if (!token)
            return;
        if (checking) {
            pending = true;
            return;
        }
        checking = true;

        $http.get('/oauth2/userinfo', { cache: false }).then(function(response) {
            var portalUser = ((response.data || {}).preferredUsername
                || (response.data || {}).user || '').toLowerCase();
            if (!portalUser)
                return drop();

            // getDataSource()/getCurrentUsername() ne sont connus qu'une fois le
            // jeton revalide (resolve des routes) : avant, seul le lien joue.
            if (authenticationService.getDataSource() === 'openid'
                    && (authenticationService.getCurrentUsername() || '').toLowerCase() !== portalUser)
                return drop();

            var owner = readOwner();
            if (owner.token === token && owner.user !== portalUser)
                return drop();

            $window.localStorage.setItem(_OWNER_KEY,
                JSON.stringify({ token: token, user: portalUser }));

        }, function(response) {
            // Pas de session portail : la session Guacamole ne lui survit pas.
            // Autre erreur (reseau, 5xx) : on ne coupe pas une session sur un aleas.
            if (response.status === 401 || response.status === 403)
                drop();
        })['finally'](function() {
            checking = false;
            if (pending) {
                pending = false;
                check();
            }
        });
    };

    // Chargement (jeton lu en localStorage), routes resolues (jeton revalide,
    // source connue), nouveau jeton (json-auth, OpenID), retour sur l'onglet.
    check();
    $rootScope.$on('$routeChangeSuccess', check);
    $rootScope.$on('guacLogin', check);
    $window.document.addEventListener('visibilitychange', function() {
        if ($window.document.visibilityState === 'visible')
            check();
    });

}]);
