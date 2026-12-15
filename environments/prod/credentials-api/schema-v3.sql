-- ============================================================================
-- Credentials API v3 Schema — Séparation credential/binding/ownership
-- ============================================================================
-- REFONTE MAJEURE : séparation des concepts
--   - credential_account : identité indépendante (login + password chiffré)
--   - credential_binding : association credential → connexion (préférence utilisateur)
--   - connection_ownership : preuve qu'une connexion est un clone personnel modifiable
--
-- Migration depuis v2 : voir migrate-v3-data.sql
-- Rollback vers v2 : voir rollback-v3.sql

-- ============================================================================
-- 1. pomeguac_credential_account : Identités indépendantes
-- ============================================================================
-- Un credential représente un login/password chiffré détenu par un utilisateur.
-- Indépendant de toute connexion spécifique.

CREATE TABLE IF NOT EXISTS pomeguac_credential_account (
    id SERIAL PRIMARY KEY,
    owner_username VARCHAR(255) NOT NULL,
    label VARCHAR(100) NOT NULL,
    login VARCHAR(255) NOT NULL,
    encrypted_password TEXT NOT NULL,
    encryption_nonce TEXT NOT NULL,
    expires_in_hours INTEGER NOT NULL DEFAULT 8,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Un utilisateur ne peut avoir qu'un credential avec ce label
    CONSTRAINT unique_owner_label UNIQUE (owner_username, label)
);

CREATE INDEX IF NOT EXISTS idx_pca_owner ON pomeguac_credential_account(owner_username);
CREATE INDEX IF NOT EXISTS idx_pca_active ON pomeguac_credential_account(is_active);
CREATE INDEX IF NOT EXISTS idx_pca_owner_active ON pomeguac_credential_account(owner_username, is_active);

-- Trigger pour updated_at
CREATE OR REPLACE FUNCTION update_pca_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_pca_updated_at ON pomeguac_credential_account;
CREATE TRIGGER trigger_pca_updated_at
    BEFORE UPDATE ON pomeguac_credential_account
    FOR EACH ROW
    EXECUTE FUNCTION update_pca_updated_at();

-- ============================================================================
-- 2. pomeguac_credential_binding : Associations credential ↔ connexion
-- ============================================================================
-- Un binding associe un credential à une connexion pour un utilisateur.
-- Permet à l'utilisateur d'exprimer une préférence sans écrire dans Guacamole.
-- Type :
--   - explicit : lié explicitement par l'utilisateur
--   - default : marqué comme défaut pour cette connexion
--   - last_used : dernièrement utilisé (optionnel, pour UX)

CREATE TABLE IF NOT EXISTS pomeguac_credential_binding (
    id SERIAL PRIMARY KEY,
    owner_username VARCHAR(255) NOT NULL,
    source VARCHAR(100) NOT NULL,
    connection_id INTEGER NOT NULL,
    credential_account_id INTEGER NOT NULL REFERENCES pomeguac_credential_account(id) ON DELETE CASCADE,
    binding_type VARCHAR(32) NOT NULL DEFAULT 'explicit',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Un utilisateur n'a qu'un binding par (source, connection_id)
    CONSTRAINT unique_user_source_connection UNIQUE (owner_username, source, connection_id)
);

CREATE INDEX IF NOT EXISTS idx_pcb_owner ON pomeguac_credential_binding(owner_username);
CREATE INDEX IF NOT EXISTS idx_pcb_source_connection ON pomeguac_credential_binding(source, connection_id);
CREATE INDEX IF NOT EXISTS idx_pcb_credential ON pomeguac_credential_binding(credential_account_id);

-- Trigger pour updated_at
CREATE OR REPLACE FUNCTION update_pcb_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_pcb_updated_at ON pomeguac_credential_binding;
CREATE TRIGGER trigger_pcb_updated_at
    BEFORE UPDATE ON pomeguac_credential_binding
    FOR EACH ROW
    EXECUTE FUNCTION update_pcb_updated_at();

-- ============================================================================
-- 3. pomeguac_connection_ownership : Preuve de clone personnel modifiable
-- ============================================================================
-- Une ownership prouve qu'une connexion Guacamole est un clone personnel.
-- SANS cette entrée, credentials-api ne peut PAS modifier une connexion.
-- Cela évite les écritures accidentelles sur des connexions partagées.

CREATE TABLE IF NOT EXISTS pomeguac_connection_ownership (
    id SERIAL PRIMARY KEY,
    source VARCHAR(100) NOT NULL,
    connection_id INTEGER NOT NULL,
    owner_username VARCHAR(255) NOT NULL,
    origin_source VARCHAR(100),
    origin_template_id INTEGER,
    ownership_type VARCHAR(32) NOT NULL DEFAULT 'personal_clone',
    created_by VARCHAR(255),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Une connexion n'a qu'un propriétaire
    CONSTRAINT unique_source_connection UNIQUE (source, connection_id)
);

CREATE INDEX IF NOT EXISTS idx_pco_owner ON pomeguac_connection_ownership(owner_username);
CREATE INDEX IF NOT EXISTS idx_pco_source_connection ON pomeguac_connection_ownership(source, connection_id);

-- ============================================================================
-- LEGACY TABLE (conservée pour audit, à supprimer après validation)
-- ============================================================================
-- user_connection_credentials reste en place pour rollback.
-- Les migrations vers v3 lisent depuis cette table, n'y écrivent plus après basculement.
--
-- Après validation complète en production (M5), archiver cette table :
--   ALTER TABLE user_connection_credentials RENAME TO user_connection_credentials_v2_legacy;
--   ALTER INDEX ... RENAME ...;

-- ============================================================================
-- SEQUENCE POUR GESTION DES VERSIONS
-- ============================================================================
-- Optionnel : tracker la version du schéma pour un health check applicatif
CREATE TABLE IF NOT EXISTS pomeguac_schema_version (
    id SERIAL PRIMARY KEY,
    version INTEGER NOT NULL,
    description VARCHAR(255),
    migrated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Insérer la version actuelle (v3) si elle n'existe pas
INSERT INTO pomeguac_schema_version (version, description)
SELECT 3, 'Séparation credential/binding/ownership - 2026-06-12'
WHERE NOT EXISTS (SELECT 1 FROM pomeguac_schema_version WHERE version = 3);
