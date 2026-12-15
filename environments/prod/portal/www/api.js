/* =============================================================================
 * api.js — couche d'accès API de la maquette portail.
 *
 * UN SEUL endroit pour :
 *   1. la base des URL : le portail est servi à la racine, base = "".
 *      PortalAPI.base reste exposée pour les appelants (vues, logout).
 *   2. la CONVENTION endpoints — URL PAR OBJET (object-URL). Chaque page appelle
 *      directement l'URL cible du contrat (openapi-global.yaml), p.ex.
 *        /api/applications/guacamole-web/connections
 *        /api/users/me/credentials
 *        /api/sessions
 *      Il n'y a plus de namespace agent (`/api/agent/<service>/…` SUPPRIMÉ).
 *
 * Helper principal : api(path[, opts]) / apiJson(path[, opts]) — `path` est
 * l'object-URL absolu (commençant par /api/…). raw()/rawJson() restent pour les
 * chemins hors-/api (ex: /oauth2/*).
 *
 * Compat : agent(service, path[, opts]) / agentJson(...) sont CONSERVÉS comme
 * fines coquilles — le 1er argument `service` est désormais IGNORÉ (vestigial),
 * `path` doit déjà être l'object-URL. À terme, migrer les appels vers api().
 * ========================================================================== */
(function () {
  // Racine. L'ancien calcul (1er segment du chemin) servait l'instance /test/,
  // supprimée le 18/06/2026 ; il faussait la base sur toute URL profonde.
  var BASE = '';

  // Garde d'authentification : quand la session oauth2 est terminée/vidée, HAProxy
  // (auth-request) renvoie 401 sur les XHR /api/* (ou redirige vers /oauth2). Dans
  // ce cas on RELANCE le flux de connexion (retour à l'URL courante via rd), au
  // lieu de laisser l'UI sur une page cassée/vide. Point unique : tous les appels
  // passent par agent()/raw().
  var _redirecting = false;
  function _reauth() {
    var rd = window.location.pathname + window.location.search;
    window.location.replace(BASE + '/oauth2/sign_in?rd=' + encodeURIComponent(rd));
  }
  var _oauthRe = /\/oauth2\/|\/protocol\/openid-connect\//;
  function authGuard(r) {
    // Un 401 (ou une redirection oauth2/keycloak) est SUSPECT mais pas une preuve :
    // il peut être applicatif (une app qui refuse) ou transitoire. On NE déconnecte
    // PAS d'emblée : on CONFIRME d'abord via la sonde /api/user (exemptée
    // d'auth-request côté HAProxy -> renvoie 401 UNIQUEMENT si la session oauth2 est
    // réellement finie). Ça évite d'éjecter tout le portail sur un 401 d'un seul écran.
    var suspect = r && (r.status === 401 || (r.redirected && _oauthRe.test(r.url || '')));
    if (suspect && !_redirecting) {
      _redirecting = true;
      fetch(BASE + '/api/user', { credentials: 'same-origin' }).then(function (pr) {
        if (pr.status === 401 || (pr.redirected && _oauthRe.test(pr.url || ''))) {
          _reauth();                 // session réellement perdue -> re-login
        } else {
          _redirecting = false;      // session OK : c'était un 401 applicatif, on reste
        }
      }).catch(function () { _redirecting = false; });
    }
    return r;
  }

  // Appel DIRECT d'un object-URL : `path` est l'URL cible absolue (/api/…), seul
  // le préfixe d'instance est ajouté. Plus aucun namespace agent généré.
  function api(path, opts) {
    var url = BASE + '/' + String(path).replace(/^\/+/, '');
    return fetch(url, Object.assign({ credentials: 'same-origin' }, opts || {})).then(authGuard);
  }
  // Helper JSON : api() + parse + rejet sur status non-2xx (pas de fallback
  // silencieux côté transport ; chaque écran décide quoi faire de l'erreur).
  function apiJson(path, opts) {
    return api(path, opts).then(function (r) {
      if (!r.ok) return Promise.reject(r.status);
      return r.json();
    });
  }

  // Compat : `service` IGNORÉ (vestigial). `path` = object-URL absolu déjà résolu
  // par l'appelant. Aucun préfixe /api/agent/ n'est plus construit.
  function agent(service, path, opts) { return api(path, opts); }
  function agentJson(service, path, opts) { return apiJson(path, opts); }

  // Chemins hors-/api (ex: /oauth2/*, /openapi.yaml) : seul le préfixe d'instance
  // est appliqué. Identique à api() côté transport, sémantique « hors contrat objet ».
  function raw(path, opts) {
    var url = BASE + '/' + String(path).replace(/^\/+/, '');
    return fetch(url, Object.assign({ credentials: 'same-origin' }, opts || {})).then(authGuard);
  }
  function rawJson(path, opts) {
    return raw(path, opts).then(function (r) {
      if (!r.ok) return Promise.reject(r.status);
      return r.json();
    });
  }

  window.PortalAPI = { base: BASE, api: api, apiJson: apiJson, agent: agent, agentJson: agentJson, raw: raw, rawJson: rawJson };
})();
