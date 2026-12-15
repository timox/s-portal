# _ds_bundle.js — source propre du design system

`environments/prod/portal/www/_ds_bundle.js` expose `window.PortalAdminDesignSystem_d1545d`
avec 13 composants (Badge, Button, Card, IconButton, StatusDot, Banner, Dialog,
Checkbox, Field, Input, Select, Menu, Tabs).

Le bundle a été **nettoyé** (juillet 2026) : le livrable Claude Design d'origine (`@ds-bundle`
format:3) avait ratissé, en plus des 13 composants, des écrans compilés en double, deux
`window.PORTAL` fantômes et une **appli audio/waveform étrangère** (`uploads/webapp/lib/*`,
wavesurfer…). 423 Ko dont ~91 % mort. Retiré par découpe vérifiée (13/13 composants, 0 erreur).

Sources propres des 13 composants : `design-system/components/`. Pour régénérer proprement
sans repartir de la contamination, transpiler ces .jsx et reproduire l'enveloppe
`(() => { … __ds_scope.X … __ds_ns.X = __ds_scope.X … })()`.
