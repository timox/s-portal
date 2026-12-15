/* Manifeste des TEXTES éditables du portail (approche « ciblée »).
 *
 * SOURCE UNIQUE de la liste des zones surchargeables par l'admin. Chaque entrée :
 *   key   : identifiant stable ([a-z0-9._-]) utilisé par window.t('key', 'défaut')
 *   label : libellé humain montré dans l'onglet admin « Contenus »
 *   def   : texte par défaut (DOIT correspondre au 2e argument du t() dans le code)
 *   group : regroupement d'affichage dans le panneau admin
 *
 * Pour rendre une nouvelle zone éditable : (1) wrapper le texte dans le composant
 * avec window.t('ma.cle', 'Texte par défaut'), (2) ajouter l'entrée ici. Rien
 * d'autre — l'override vit en base (pomeguac_settings 'content_texts'), édité
 * depuis l'onglet Contenus, résolu au chargement par window.t.
 */
window.PORTAL_CONTENT_KEYS = [
  { group: 'Accueil', key: 'home.title', def: 'Applications', label: 'Titre de la page d’accueil' },
  { group: 'Accueil', key: 'home.search.placeholder', def: 'Rechercher…', label: 'Placeholder du champ de recherche' },
  { group: 'Aide', key: 'help.title', def: 'Aide', label: 'Titre de la section Aide' },
];
