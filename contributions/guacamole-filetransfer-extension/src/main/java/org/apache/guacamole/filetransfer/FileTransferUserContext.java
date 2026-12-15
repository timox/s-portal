package org.apache.guacamole.filetransfer;

import org.apache.guacamole.GuacamoleException;
import org.apache.guacamole.filetransfer.config.FileTransferConfig;
import org.apache.guacamole.filetransfer.rest.FileTransferResource;
import org.apache.guacamole.net.auth.AbstractUserContext;
import org.apache.guacamole.net.auth.AuthenticationProvider;
import org.apache.guacamole.net.auth.User;
import org.apache.guacamole.net.auth.simple.SimpleUser;

/**
 * UserContext minimal pour l'extension Secure File Transfer.
 *
 * Toutes les directories restent vides (heritees de AbstractUserContext) :
 * cette extension ne fournit ni connexions ni utilisateurs, uniquement une
 * ressource REST exposee via getResource().
 *
 * La ressource REST retournee par getResource() est montee par Guacamole sous
 *   /api/session/ext/filetransfer/
 * et est implicitement scope a l'utilisateur authentifie courant.
 */
public class FileTransferUserContext extends AbstractUserContext {

    private final AuthenticationProvider authProvider;
    private final String username;

    public FileTransferUserContext(AuthenticationProvider authProvider,
            String username) {
        this.authProvider = authProvider;
        this.username = username;
    }

    @Override
    public AuthenticationProvider getAuthenticationProvider() {
        return authProvider;
    }

    @Override
    public User self() {
        return new SimpleUser(username);
    }

    @Override
    public Object getResource() throws GuacamoleException {
        return new FileTransferResource(username, FileTransferConfig.getInstance());
    }
}
