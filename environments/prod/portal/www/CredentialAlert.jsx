/* CredentialAlert — avertissement sur le compte AD principal du coffre.
   Affiché au-dessus de chaque écran quand le compte « AD principal » est absent,
   purgé ou proche de sa fin de conservation. Lit les comptes déjà chargés par la
   coquille (/api/users/me/credentials/accounts) : aucun appel supplémentaire.

   Ce que signifient les états : la durée du compte est la RÉTENTION du secret
   dans OpenBao (credential_store._store_secret), pas la validité du mot de passe
   dans l'AD, que le portail ne connaît pas. L'avertissement parle donc du coffre.
   Masquage : pour la session de l'onglet seulement ; revient à la reconnexion. */

const CRED_ALERT_KEY = 'credAlertHidden';

function credentialAlertState(accounts) {
  const def = (accounts || []).find(a => a.is_default);
  if (!def) return { title: 'Mot de passe AD non enregistré',
    text: 'Aucun compte AD principal dans le coffre : les connexions distantes ne peuvent pas être lancées avec l’identité AD.' };
  if (def.is_valid === false) return { title: 'Mot de passe AD expiré dans le coffre',
    text: 'La durée de conservation est écoulée et le secret a été purgé : les connexions distantes ne peuvent plus être lancées avec l’identité AD.' };
  return null;
}

function CredentialAlert({ accounts, loaded, onUpdate }) {
  const { Banner, Button } = window.PortalAdminDesignSystem_d1545d;
  const [hidden, setHidden] = React.useState(() => {
    try { return sessionStorage.getItem(CRED_ALERT_KEY) === '1'; } catch (e) { return false; }
  });
  if (!loaded || hidden) return null;
  const st = credentialAlertState(accounts);
  if (!st) return null;
  const hide = () => { try { sessionStorage.setItem(CRED_ALERT_KEY, '1'); } catch (e) {} setHidden(true); };
  return (
    <div style={{ padding: '16px 32px 0' }}>
      <Banner tone="warning" title={st.title}>
        <div>{st.text}</div>
        <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
          <Button variant="primary" size="sm" onClick={onUpdate}>Mettre à jour le mot de passe</Button>
          <Button variant="ghost" size="sm" onClick={hide}>Plus tard</Button>
        </div>
      </Banner>
    </div>
  );
}

window.CredentialAlert = CredentialAlert;
