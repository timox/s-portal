package org.apache.guacamole.filetransfer.util;

import javax.ws.rs.WebApplicationException;
import javax.ws.rs.core.Response;
import java.nio.file.Path;
import java.nio.file.Paths;

/**
 * Helpers de securite filesystem pour l'extension Secure File Transfer.
 *
 * Toute valeur fournie par le client (nom de fichier, sous-chemin) ET le nom
 * d'utilisateur (defense en profondeur, bien qu'il vienne de la session
 * authentifiee Guacamole cote serveur) DOIT passer par ces helpers avant
 * d'etre utilisee pour construire un chemin disque.
 *
 * Regles :
 *   - rejet de null / vide
 *   - rejet de '..', backslash, NUL, et de tout chemin absolu (leading '/')
 *   - les sous-chemins imbriques sont autorises (ex: dossier/fichier.txt)
 *   - apres resolution + normalisation, le chemin DOIT rester sous la base
 *     <base>/<user> ; sinon HTTP 400.
 */
public final class PathSafety {

    private PathSafety() {
    }

    /**
     * Valide un composant de nom (nom de fichier ou nom d'utilisateur).
     * Autorise les sous-chemins relatifs imbriques mais rejette toute
     * tentative de traversal ou de chemin absolu.
     *
     * @param name la valeur a valider
     * @return la valeur validee (inchangee)
     * @throws WebApplicationException 400 si invalide
     */
    public static String sanitizeName(String name) {
        if (name == null || name.isEmpty()) {
            throw badRequest("name is required");
        }
        if (name.indexOf('\0') >= 0) {
            throw badRequest("name contains NUL");
        }
        if (name.indexOf('\\') >= 0) {
            throw badRequest("name contains backslash");
        }
        // Chemin absolu interdit (echappe la base utilisateur).
        if (name.startsWith("/")) {
            throw badRequest("name must not be absolute");
        }
        // Traversal interdit, sous toutes ses formes (segment '..').
        for (String segment : name.split("/")) {
            if (segment.equals("..")) {
                throw badRequest("name must not contain '..'");
            }
        }
        return name;
    }

    /**
     * Resout un nom valide sous la base utilisateur <baseDir>/<user> et
     * verifie que le chemin normalise reste confine sous cette base.
     *
     * @param baseDir base (staging, drive ou quarantine)
     * @param username nom d'utilisateur (sera sanitize ici aussi)
     * @param name nom/sous-chemin du fichier (sera sanitize ici aussi)
     * @return le Path absolu normalise, garanti sous <baseDir>/<user>
     * @throws WebApplicationException 400 si le chemin echappe la base
     */
    public static Path resolveUnderUser(String baseDir, String username, String name) {
        String safeUser = sanitizeName(username);
        String safeName = sanitizeName(name);

        Path userRoot = Paths.get(baseDir, safeUser).normalize().toAbsolutePath();
        Path resolved = userRoot.resolve(safeName).normalize().toAbsolutePath();

        if (!resolved.startsWith(userRoot)) {
            throw badRequest("resolved path escapes user directory");
        }
        return resolved;
    }

    /**
     * Resout le repertoire racine de l'utilisateur sous une base donnee.
     *
     * @param baseDir base (staging, drive ou quarantine)
     * @param username nom d'utilisateur (sera sanitize ici aussi)
     * @return le Path absolu normalise <baseDir>/<user>
     */
    public static Path userRoot(String baseDir, String username) {
        String safeUser = sanitizeName(username);
        return Paths.get(baseDir, safeUser).normalize().toAbsolutePath();
    }

    private static WebApplicationException badRequest(String message) {
        return new WebApplicationException(message, Response.Status.BAD_REQUEST);
    }
}
