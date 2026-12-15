/* =============================================================================
 * roles.js — rôles de portail et capacités de l'appelant, côté AFFICHAGE.
 *
 * Source unique : GET /api/applications/portail-ui/config, champs `roles`
 * (PortalRole : id, group, navSection, capabilities, onlyGroups) et
 * `capabilities` (toutes pour un admin). Aucun nom de rôle ni de groupe ici :
 * une vue teste une CAPACITÉ, jamais un rôle. L'autorisation réelle reste
 * côté serveur ; ce fichier ne fait que refléter ce que le serveur annonce.
 *
 * Aussi : traduction des codes d'erreur du contrat (rôles et périmètre) en
 * messages lisibles, pour que chaque écran dise la même chose.
 * ========================================================================== */
(function () {
  // `data` = objet construit par l'application racine (index.html) :
  // { isAdmin, capabilities, portalRoles }.
  function can(data, cap) {
    if (!data) return false;
    return !!data.isAdmin || (data.capabilities || []).indexOf(cap) !== -1;
  }

  // Rôles qui portent `cap` : rôles émetteurs possibles d'une annonce
  // (announce.publish) ou d'un document (documents.manage). Ceux de l'appelant,
  // ou, avec `all` (admin), tout le catalogue de l'inventaire.
  function issuingRoles(data, cap, all) {
    var src = all ? (data && data.roleCatalogue) : (data && data.portalRoles);
    return (src || []).filter(function (r) {
      return (r.capabilities || []).indexOf(cap) !== -1;
    });
  }

  // Libellé d'un rôle : sa section de navigation (inventaire), sinon son id.
  function roleLabel(data, id) {
    var src = ((data && data.roleCatalogue) || []).concat((data && data.portalRoles) || []);
    var r = src.filter(function (x) { return x.id === id; })[0];
    return (r && r.navSection) || id;
  }

  // Audiences d'affichage (viewAudiences de portail-ui/config, déjà filtrées
  // par le serveur : celles de l'appelant et celles visibles de ses rôles, sans
  // hiérarchie entre elles). Libellé : « Administrateurs » pour le groupe admin,
  // la navSection d'un rôle pour son groupe, sinon le nom du groupe lui-même.
  function audienceLabel(data, group) {
    if (data && data.adminGroup && group === data.adminGroup) return 'Administrateurs';
    var r = ((data && data.portalRoles) || []).filter(function (x) { return x.group === group; })[0];
    return (r && (r.navSection || r.id)) || group;
  }
  // Audience par défaut : la première dont l'appelant est membre, sinon la première.
  function ownAudience(data) {
    var all = (data && data.viewAudiences) || [];
    var mine = ((data && data.groups) || []).map(function (g) { return String(g).replace(/^.*\//, ''); });
    return all.filter(function (a) { return mine.indexOf(a) !== -1; })[0] || all[0] || '';
  }

  var MESSAGES = {
    capability_required: 'Action non autorisée pour ce profil',
    out_of_scope: 'Hors périmètre',
    target_not_found: 'Cible introuvable',
    groups_required: 'Au moins un groupe cible est requis',
    role_required: 'Rôle émetteur à choisir',
    role_not_held: 'Rôle émetteur non détenu',
    unknown_role: 'Rôle inconnu',
    kc_service_unavailable: 'Annuaire Keycloak indisponible, réessayer plus tard',
    db_unavailable: 'Base du portail indisponible, réessayer plus tard',
  };

  // Message d'une réponse en erreur. `body` = corps JSON (Error du contrat).
  function errorText(body, status, fallback) {
    var code = body && body.code;
    if (code && MESSAGES[code]) {
      var m = MESSAGES[code];
      if (code === 'capability_required' && body.capability) m += ' (capacité ' + body.capability + ')';
      return m + '.';
    }
    return (body && body.error) || fallback || ('Erreur HTTP ' + status);
  }

  // Lecture uniforme d'une réponse fetch : { ok, status, body }.
  function read(r) {
    return r.json().catch(function () { return {}; }).then(function (b) {
      return { ok: r.ok, status: r.status, body: b };
    });
  }

  window.PortalRoles = { can: can, issuingRoles: issuingRoles, roleLabel: roleLabel, audienceLabel: audienceLabel,
                        ownAudience: ownAudience, errorText: errorText, read: read };
})();
