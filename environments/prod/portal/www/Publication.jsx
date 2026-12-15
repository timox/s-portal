/* Publication d'une connexion Guacamole comme application (tuile de l'accueil),
   auprès de GROUPES CIBLES. Réservé aux admins, ouvert depuis la Configuration,
   onglet « Liens » (LinksConfig.jsx).

   API (contrat openapi.yaml) :
     GET    /api/connections/{source}/{id}/application   identité + groupes cibles
     PUT    /api/connections/{source}/{id}/application   {label, icon, category, groups}
     DELETE /api/connections/{source}/{id}/application   dépublier

   `groups` est obligatoire et non vide (400 groups_required) ; chaque groupe doit
   exister (404 target_not_found). La visibilité « pour tous » s'obtient en listant le groupe
   des utilisateurs. Retirer une publication passe par « Dépublier », jamais par
   une liste vide. */
function PublicationDialog({ conn, onClose }) {
  const { Button, Banner, Dialog, Field, Input } = window.PortalAdminDesignSystem_d1545d;
  const R = window.PortalRoles;
  const url = '/api/connections/' + encodeURIComponent(conn.source) + '/' + encodeURIComponent(conn.id) + '/application';
  const [form, setForm] = React.useState(null);      // {label, icon, category, groups} | null = chargement
  const [publiee, setPubliee] = React.useState(false);
  const [err, setErr] = React.useState(null);
  const [info, setInfo] = React.useState(null);
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    window.PortalAPI.api(url).then(R.read).then(({ ok, status, body }) => {
      if (!ok) { setErr(R.errorText(body, status, 'Lecture impossible.')); return; }
      const g = (body && body.groups) || [];
      setForm({ label: body.label || '', icon: body.icon || '', category: body.category || '', groups: g });
      setPubliee(g.length > 0);
    }).catch(() => setErr('Service injoignable.'));
  }, [url]);

  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));
  const envoyer = (method, corps, succes) => {
    setBusy(true); setErr(null); setInfo(null);
    window.PortalAPI.api(url, corps
      ? { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corps) }
      : { method })
      .then(R.read)
      .then(({ ok, status, body }) => {
        setBusy(false);
        if (!ok) { setErr(R.errorText(body, status, 'Enregistrement impossible.')); return; }
        succes(body || {});
        (window.__reloadPortal || function () {})();
      })
      .catch(() => { setBusy(false); setErr('Service injoignable.'); });
  };
  const publier = () => envoyer('PUT', { label: form.label.trim(), icon: form.icon.trim(), category: form.category.trim(), groups: form.groups },
    b => { setPubliee(true); setForm(f => ({ ...f, groups: b.groups || f.groups })); setInfo('Publication enregistrée.'); });
  const depublier = () => {
    if (!confirm('Retirer la tuile « ' + (form.label || conn.name) + ' » de l’accueil ? La connexion elle-même est conservée.')) return;
    envoyer('DELETE', null, () => { setPubliee(false); setForm({ label: '', icon: '', category: '', groups: [] }); setInfo('Publication retirée.'); });
  };

  return (
    <Dialog title={publiee ? 'Modifier la publication de « ' + conn.name + ' »' : 'Publier « ' + conn.name + ' » comme application'} onClose={onClose}
      footer={<>
        {publiee && <Button variant="danger" onClick={depublier} disabled={busy}>Dépublier</Button>}
        <Button variant="secondary" onClick={onClose}>Fermer</Button>
        <Button variant="primary" onClick={publier} disabled={busy || !form || !form.groups.length}>
          {busy ? 'Enregistrement…' : (publiee ? 'Mettre à jour' : 'Publier')}
        </Button>
      </>}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        {err && <Banner tone="danger" title="Refusé">{err}</Banner>}
        {info && <Banner tone="success">{info}</Banner>}
        {!form && !err && <div style={{ color: 'var(--text-faint)', fontSize: 13 }}>Chargement…</div>}
        {form && (
          <React.Fragment>
            <Field label="Libellé" hint="Vide = nom de la connexion.">
              <Input value={form.label} onChange={e => set('label', e.target.value)} placeholder={conn.name} />
            </Field>
            <Field label="Icône (nom lucide)" hint="Vide = icône du protocole.">
              <Input value={form.icon} onChange={e => set('icon', e.target.value)} placeholder="monitor" />
            </Field>
            <Field label="Catégorie" hint="Catégorie de la grille Applications.">
              <Input value={form.category} onChange={e => set('category', e.target.value)} />
            </Field>
            <Field label="Groupes cibles (obligatoire)" hint="La tuile n'est servie qu'aux membres de ces groupes.">
              <window.GroupPicker value={form.groups} onChange={g => set('groups', g)}
                emptyText="Aucun groupe : la publication est impossible sans groupe cible." />
            </Field>
          </React.Fragment>
        )}
      </div>
    </Dialog>
  );
}

window.PublicationDialog = PublicationDialog;
