package org.apache.guacamole.filetransfer;

import org.apache.guacamole.GuacamoleException;
import org.apache.guacamole.net.auth.AbstractAuthenticationProvider;
import org.apache.guacamole.net.auth.AuthenticatedUser;
import org.apache.guacamole.net.auth.UserContext;

/**
 * AuthenticationProvider pour l'extension Secure File Transfer.
 *
 * Ce provider NE gere PAS l'authentification : l'utilisateur est deja
 * authentifie par les extensions openid + jdbc. Il ne fait pas non plus de
 * decoration.
 *
 * Sa SEULE responsabilite : retourner un UserContext depuis getUserContext().
 * En retournant un UserContext dont getResource() expose une ressource REST
 * JAX-RS, Guacamole monte automatiquement cette ressource sous
 *   /api/session/ext/filetransfer/
 * (chemin scope a l'utilisateur authentifie courant).
 *
 * authenticateUser n'est volontairement PAS surcharge (reste null herite de
 * AbstractAuthenticationProvider) : ce provider n'authentifie jamais.
 */
public class FileTransferAuthProvider extends AbstractAuthenticationProvider {

    @Override
    public String getIdentifier() {
        return "filetransfer";
    }

    @Override
    public UserContext getUserContext(AuthenticatedUser authenticatedUser)
            throws GuacamoleException {
        return new FileTransferUserContext(this, authenticatedUser.getIdentifier());
    }
}
