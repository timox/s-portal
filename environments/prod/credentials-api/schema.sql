-- Schema credentials-api v2
-- A executer dans guacamole_db apres que guacamole-postgres soit up
-- Supporte multi-connexions par utilisateur

CREATE TABLE IF NOT EXISTS user_connection_credentials (
    id SERIAL PRIMARY KEY,
    username VARCHAR(255) NOT NULL,
    connection_id INTEGER NOT NULL,
    ad_login VARCHAR(255),
    encrypted_password TEXT,
    encryption_iv VARCHAR(32),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    expires_in_hours INTEGER DEFAULT 8,
    is_active BOOLEAN DEFAULT TRUE,
    CONSTRAINT unique_user_connection UNIQUE (username, connection_id)
);

CREATE INDEX IF NOT EXISTS idx_ucc_username ON user_connection_credentials(username);
CREATE INDEX IF NOT EXISTS idx_ucc_connection ON user_connection_credentials(connection_id);
CREATE INDEX IF NOT EXISTS idx_ucc_active ON user_connection_credentials(is_active);

-- Trigger updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ language 'plpgsql';

DROP TRIGGER IF EXISTS update_ucc_updated_at ON user_connection_credentials;
CREATE TRIGGER update_ucc_updated_at
    BEFORE UPDATE ON user_connection_credentials
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- Support credential par defaut (connection_id NULL, is_default TRUE)
ALTER TABLE user_connection_credentials
    ALTER COLUMN connection_id DROP NOT NULL;

ALTER TABLE user_connection_credentials
    ADD COLUMN IF NOT EXISTS is_default BOOLEAN DEFAULT FALSE;

-- Un seul credential par defaut par utilisateur
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_default_per_user
    ON user_connection_credentials (username) WHERE is_default = TRUE AND is_active = TRUE;

-- NOTE : ce fichier n'est PAS rejoue en prod (credentials_api_init_schema:
-- false, force par deploy-core.yml). Source reelle du schema : db.py::
-- ensure_schema(), appelee au demarrage de l'app. Les tables ci-dessous sont
-- dupliquees ici par cohesion documentaire uniquement.

CREATE TABLE IF NOT EXISTS pomeguac_anomaly_report (
    id SERIAL PRIMARY KEY,
    reported_by TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    window_from TIMESTAMP NOT NULL,
    window_to TIMESTAMP NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMP,
    resolved_by TEXT,
    CONSTRAINT chk_anomaly_status CHECK (status IN ('open', 'resolved'))
);
CREATE INDEX IF NOT EXISTS idx_par_reported_by ON pomeguac_anomaly_report(reported_by);
CREATE INDEX IF NOT EXISTS idx_par_status ON pomeguac_anomaly_report(status);
CREATE INDEX IF NOT EXISTS idx_par_created_at ON pomeguac_anomaly_report(created_at DESC);
