package org.apache.guacamole.filetransfer.rest;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.apache.guacamole.filetransfer.config.FileTransferConfig;
import org.apache.guacamole.filetransfer.util.PathSafety;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import javax.ws.rs.Consumes;
import javax.ws.rs.DELETE;
import javax.ws.rs.GET;
import javax.ws.rs.HeaderParam;
import javax.ws.rs.POST;
import javax.ws.rs.PathParam;
import javax.ws.rs.Produces;
import javax.ws.rs.WebApplicationException;
import javax.ws.rs.core.MediaType;
import javax.ws.rs.core.Response;
import javax.ws.rs.core.StreamingOutput;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Stream;

/**
 * Ressource REST de l'extension Secure File Transfer.
 *
 * Ce n'est PAS une Application JAX-RS : c'est l'objet retourne par
 * FileTransferUserContext.getResource(), monte par Guacamole sous
 *   /api/session/ext/filetransfer/
 * et scope a l'utilisateur authentifie courant.
 *
 * Le nom d'utilisateur est injecte cote serveur (depuis la session Guacamole)
 * dans le constructeur : il N'est PAS fourni par le client. Il est neanmoins
 * sanitize (defense en profondeur) via PathSafety.
 *
 * Modele de repertoires :
 *   <staging>/<user>/   : depot upload, en attente de scan AV  -> PENDING
 *   <drive>/<user>/     : fichiers scannes "clean"             -> CLEAN
 *   <quarantine>/<user>/: fichiers infectes isoles (lecture seule cote ext)
 *
 * L'extension ECRIT uniquement sous staging, LIT sous drive (et liste
 * staging), et SUPPRIME sous staging ou drive. Elle n'ecrit JAMAIS dans
 * drive (le scanner possede la transition staging -> drive).
 */
@Produces(MediaType.APPLICATION_JSON)
public class FileTransferResource {

    private static final Logger logger = LoggerFactory.getLogger(FileTransferResource.class);
    private static final ObjectMapper mapper = new ObjectMapper();

    private static final String STATUS_PENDING = "PENDING";
    private static final String STATUS_CLEAN = "CLEAN";
    private static final String STATUS_INFECTED = "INFECTED";
    private static final String STATUS_GONE = "GONE";

    private final String username;
    private final FileTransferConfig config;

    public FileTransferResource(String username, FileTransferConfig config) {
        this.username = username;
        this.config = config;
    }

    // ═════════════════════════════════════════════
    // Liste des fichiers de l'utilisateur
    // ═════════════════════════════════════════════

    /**
     * Liste fusionnee des fichiers de l'utilisateur :
     *   - staging/<user>/**  -> status PENDING
     *   - drive/<user>/**    -> status CLEAN
     * Chaque entree : {name (relatif sous le dossier user), size, status, mtime}.
     */
    @GET
    @javax.ws.rs.Path("files")
    public Response listFiles() {
        ArrayNode files = mapper.createArrayNode();

        try {
            collectFiles(config.getStagingDir(), STATUS_PENDING, files);
            collectFiles(config.getDriveDir(), STATUS_CLEAN, files);
            // Fichiers infectes isoles : on les remonte aussi (statut INFECTED)
            // pour AVERTIR l'utilisateur qu'un de ses depots a ete bloque.
            collectQuarantine(config.getQuarantineDir(), files);
        } catch (IOException e) {
            logger.error("[filetransfer] Erreur listing fichiers user={}", username, e);
            return errorResponse("Erreur lecture des fichiers : " + e.getMessage());
        }

        return Response.ok(files.toString()).build();
    }

    private void collectFiles(String baseDir, String status, ArrayNode out) throws IOException {
        Path userRoot = PathSafety.userRoot(baseDir, username);
        if (!Files.isDirectory(userRoot)) {
            return;
        }

        try (Stream<Path> walk = Files.walk(userRoot)) {
            List<Path> regular = new ArrayList<>();
            walk.filter(Files::isRegularFile).forEach(regular::add);

            for (Path p : regular) {
                String relative = userRoot.relativize(p).toString();
                BasicFileAttributes attrs = Files.readAttributes(p, BasicFileAttributes.class);
                ObjectNode entry = mapper.createObjectNode();
                entry.put("name", relative);
                entry.put("size", attrs.size());
                entry.put("status", status);
                entry.put("mtime", attrs.lastModifiedTime().toMillis());
                out.add(entry);
            }
        }
    }

    /**
     * Liste les fichiers en quarantaine de l'utilisateur (statut INFECTED).
     * Le scanner les renomme {@code <nom>.<YYYYMMDDThhmmssZ>} ; on retire ce
     * suffixe horodate pour reafficher le nom d'origine cote utilisateur.
     * Aucune action (download/delete) n'est offerte sur ces fichiers : c'est
     * un simple AVERTISSEMENT, la quarantaine reste geree par l'admin/cron.
     */
    private void collectQuarantine(String baseDir, ArrayNode out) throws IOException {
        Path userRoot = PathSafety.userRoot(baseDir, username);
        if (!Files.isDirectory(userRoot)) {
            return;
        }

        try (Stream<Path> walk = Files.walk(userRoot)) {
            List<Path> regular = new ArrayList<>();
            walk.filter(Files::isRegularFile).forEach(regular::add);

            for (Path p : regular) {
                String relative = userRoot.relativize(p).toString();
                String display = relative.replaceFirst("\\.\\d{8}T\\d{6}Z$", "");
                BasicFileAttributes attrs = Files.readAttributes(p, BasicFileAttributes.class);
                ObjectNode entry = mapper.createObjectNode();
                entry.put("name", display);
                entry.put("size", attrs.size());
                entry.put("status", STATUS_INFECTED);
                entry.put("mtime", attrs.lastModifiedTime().toMillis());
                out.add(entry);
            }
        }
    }

    // ═════════════════════════════════════════════
    // Upload (vers staging uniquement)
    // ═════════════════════════════════════════════

    /**
     * Upload d'un fichier dans staging/<user>/<safe-name>.
     * Le nom est passe via le header X-File-Name (URL-encode par le frontend),
     * le contenu via le flux brut de la requete.
     */
    @POST
    @javax.ws.rs.Path("upload")
    @Consumes(MediaType.APPLICATION_OCTET_STREAM)
    public Response upload(
            @HeaderParam("X-File-Name") String rawName,
            InputStream body) {

        String decodedName = rawName;
        if (rawName != null) {
            try {
                decodedName = URLDecoder.decode(rawName, StandardCharsets.UTF_8.name());
            } catch (Exception e) {
                decodedName = rawName;
            }
        }

        // Sanitize + resolution confinee sous staging/<user>/.
        Path target = PathSafety.resolveUnderUser(config.getStagingDir(), username, decodedName);
        String safeRelative = PathSafety.userRoot(config.getStagingDir(), username)
                .relativize(target).toString();

        try {
            Files.createDirectories(target.getParent());

            long max = config.getMaxSize();
            long written = 0;
            try (OutputStream os = Files.newOutputStream(target)) {
                byte[] buf = new byte[8192];
                int n;
                while ((n = body.read(buf)) != -1) {
                    written += n;
                    if (max > 0 && written > max) {
                        os.close();
                        Files.deleteIfExists(target);
                        throw new WebApplicationException(
                                "File exceeds maximum size of " + max + " bytes",
                                Response.Status.REQUEST_ENTITY_TOO_LARGE);
                    }
                    os.write(buf, 0, n);
                }
            }

            logger.info("[filetransfer] upload OK user={} name={} ({} octets)",
                    username, safeRelative, written);

            ObjectNode result = mapper.createObjectNode();
            result.put("name", safeRelative);
            result.put("status", STATUS_PENDING);
            return Response.ok(result.toString()).build();

        } catch (WebApplicationException e) {
            throw e;
        } catch (IOException e) {
            logger.error("[filetransfer] Erreur upload user={} name={}", username, safeRelative, e);
            return errorResponse("Erreur lors de l'upload : " + e.getMessage());
        }
    }

    // ═════════════════════════════════════════════
    // Statut d'un fichier
    // ═════════════════════════════════════════════

    /**
     * Statut d'un fichier :
     *   CLEAN    si present dans drive/<user>/
     *   PENDING  sinon, si present dans staging/<user>/
     *   INFECTED sinon, si present dans quarantine/<user>/
     *   GONE     sinon
     */
    @GET
    @javax.ws.rs.Path("files/{name}/status")
    public Response status(@PathParam("name") String name) {
        String status = computeStatus(name);
        ObjectNode result = mapper.createObjectNode();
        result.put("name", name);
        result.put("status", status);
        return Response.ok(result.toString()).build();
    }

    private String computeStatus(String name) {
        Path drive = PathSafety.resolveUnderUser(config.getDriveDir(), username, name);
        if (Files.isRegularFile(drive)) {
            return STATUS_CLEAN;
        }
        Path staging = PathSafety.resolveUnderUser(config.getStagingDir(), username, name);
        if (Files.isRegularFile(staging)) {
            return STATUS_PENDING;
        }
        Path quarantine = PathSafety.resolveUnderUser(config.getQuarantineDir(), username, name);
        if (Files.isRegularFile(quarantine)) {
            return STATUS_INFECTED;
        }
        return STATUS_GONE;
    }

    // ═════════════════════════════════════════════
    // Download (depuis drive uniquement = scanne clean)
    // ═════════════════════════════════════════════

    /**
     * Telecharge un fichier depuis drive/<user>/<name> (uniquement les
     * fichiers scannes "clean"). 404 si absent du drive.
     */
    @GET
    @javax.ws.rs.Path("files/{name}/download")
    @Produces(MediaType.APPLICATION_OCTET_STREAM)
    public Response download(@PathParam("name") String name) {
        Path file = PathSafety.resolveUnderUser(config.getDriveDir(), username, name);

        if (!Files.isRegularFile(file)) {
            return Response.status(Response.Status.NOT_FOUND)
                    .type(MediaType.APPLICATION_JSON)
                    .entity("{\"error\":\"file not available (not scanned clean)\"}")
                    .build();
        }

        StreamingOutput stream = output -> {
            try {
                Files.copy(file, output);
            } catch (IOException e) {
                throw new WebApplicationException("Erreur lecture fichier", e);
            }
        };

        String downloadName = file.getFileName().toString();
        return Response.ok(stream, MediaType.APPLICATION_OCTET_STREAM)
                .header("Content-Disposition",
                        "attachment; filename=\"" + downloadName.replace("\"", "") + "\"")
                .build();
    }

    // ═════════════════════════════════════════════
    // Suppression (staging ou drive)
    // ═════════════════════════════════════════════

    /**
     * Supprime un fichier depuis staging/<user>/ ou drive/<user>/.
     */
    @DELETE
    @javax.ws.rs.Path("files/{name}")
    public Response delete(@PathParam("name") String name) {
        boolean removed = false;
        try {
            Path staging = PathSafety.resolveUnderUser(config.getStagingDir(), username, name);
            if (Files.deleteIfExists(staging)) {
                removed = true;
            }
            Path drive = PathSafety.resolveUnderUser(config.getDriveDir(), username, name);
            if (Files.deleteIfExists(drive)) {
                removed = true;
            }
        } catch (IOException e) {
            logger.error("[filetransfer] Erreur suppression user={} name={}", username, name, e);
            return errorResponse("Erreur lors de la suppression : " + e.getMessage());
        }

        if (!removed) {
            return Response.status(Response.Status.NOT_FOUND)
                    .type(MediaType.APPLICATION_JSON)
                    .entity("{\"error\":\"file not found\"}")
                    .build();
        }

        ObjectNode result = mapper.createObjectNode();
        result.put("name", name);
        result.put("deleted", true);
        return Response.ok(result.toString()).build();
    }

    // ═════════════════════════════════════════════
    // Utilitaires
    // ═════════════════════════════════════════════

    private Response errorResponse(String message) {
        ObjectNode error = mapper.createObjectNode();
        error.put("error", message);
        return Response.status(Response.Status.INTERNAL_SERVER_ERROR)
                .entity(error.toString())
                .build();
    }
}
