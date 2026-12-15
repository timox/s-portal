package org.apache.guacamole.filetransfer.config;

import org.apache.guacamole.GuacamoleException;
import org.apache.guacamole.environment.Environment;
import org.apache.guacamole.environment.LocalEnvironment;
import org.apache.guacamole.properties.LongGuacamoleProperty;
import org.apache.guacamole.properties.StringGuacamoleProperty;

/**
 * Configuration de l'extension Secure File Transfer.
 *
 * Proprietes lues dans guacamole.properties :
 *   filetransfer-staging-dir    = repertoire de depot (upload) scanne par AV
 *                                 (defaut /staging)
 *   filetransfer-drive-dir      = repertoire des fichiers scannes "clean",
 *                                 mis a disposition (defaut /drive)
 *   filetransfer-quarantine-dir = repertoire des fichiers infectes isoles
 *                                 (defaut /quarantine)
 *   filetransfer-max-size       = taille max d'un upload en octets
 *                                 (defaut 2147483648 = 2 Gio)
 *
 * L'extension n'ecrit QUE sous staging/<user>/, lit sous drive/<user>/, et
 * peut supprimer sous les deux. Le pipeline de scan (externe) deplace
 * staging -> drive (clean) ou staging -> quarantine (infecte).
 */
public class FileTransferConfig {

    private static final StringGuacamoleProperty STAGING_DIR =
        new StringGuacamoleProperty() {
            @Override
            public String getName() {
                return "filetransfer-staging-dir";
            }
        };

    private static final StringGuacamoleProperty DRIVE_DIR =
        new StringGuacamoleProperty() {
            @Override
            public String getName() {
                return "filetransfer-drive-dir";
            }
        };

    private static final StringGuacamoleProperty QUARANTINE_DIR =
        new StringGuacamoleProperty() {
            @Override
            public String getName() {
                return "filetransfer-quarantine-dir";
            }
        };

    private static final LongGuacamoleProperty MAX_SIZE =
        new LongGuacamoleProperty() {
            @Override
            public String getName() {
                return "filetransfer-max-size";
            }
        };

    private static final String DEFAULT_STAGING_DIR = "/staging";
    private static final String DEFAULT_DRIVE_DIR = "/drive";
    private static final String DEFAULT_QUARANTINE_DIR = "/quarantine";
    private static final long DEFAULT_MAX_SIZE = 2147483648L;

    private final String stagingDir;
    private final String driveDir;
    private final String quarantineDir;
    private final long maxSize;

    public FileTransferConfig() throws GuacamoleException {
        Environment environment = LocalEnvironment.getInstance();
        this.stagingDir = environment.getProperty(STAGING_DIR, DEFAULT_STAGING_DIR);
        this.driveDir = environment.getProperty(DRIVE_DIR, DEFAULT_DRIVE_DIR);
        this.quarantineDir = environment.getProperty(QUARANTINE_DIR, DEFAULT_QUARANTINE_DIR);
        this.maxSize = environment.getProperty(MAX_SIZE, DEFAULT_MAX_SIZE);
    }

    /**
     * Construit une instance en lisant guacamole.properties.
     */
    public static FileTransferConfig getInstance() throws GuacamoleException {
        return new FileTransferConfig();
    }

    /** Repertoire de depot (upload) scanne par antivirus. */
    public String getStagingDir() {
        return stagingDir;
    }

    /** Repertoire des fichiers scannes "clean", mis a disposition. */
    public String getDriveDir() {
        return driveDir;
    }

    /** Repertoire des fichiers infectes isoles. */
    public String getQuarantineDir() {
        return quarantineDir;
    }

    /** Taille max d'un upload en octets. */
    public long getMaxSize() {
        return maxSize;
    }
}
