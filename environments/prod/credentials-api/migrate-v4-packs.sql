-- ============================================================================
-- Migration v3 -> v4 : Packs de connexions (distribution + provenance)
-- ============================================================================
-- PUREMENT ADDITIVE : ne touche AUCUNE donnee existante (v2/v3). Cree 2 tables
-- (affectations + selections) + 2 colonnes de provenance sur
-- pomeguac_connection_ownership. Idempotente et re-executable
-- (IF NOT EXISTS / ADD COLUMN IF NOT EXISTS).
--
-- Un pack = un sous-groupe Guacamole TEMPLATES/PACKS/PACK-* (composition dans
-- Guacamole). La base portail ne stocke que la distribution + la provenance.
--
-- En prod, ce DDL est aussi applique au boot par db.ensure_schema(is_local=True).
-- Ce fichier sert d'artefact d'audit / migration manuelle depuis la VM.
-- Rollback : rollback-v4-packs.sql  (reversible : v4 n'altere aucune donnee v3).

BEGIN;

CREATE TABLE IF NOT EXISTS pomeguac_connection_pack_assignment (
    id SERIAL PRIMARY KEY,
    pack_source VARCHAR(100) NOT NULL,
    pack_name VARCHAR(150) NOT NULL,
    subject_type VARCHAR(16) NOT NULL,
    subject_id VARCHAR(255) NOT NULL,
    mode VARCHAR(16) NOT NULL DEFAULT 'optional',
    created_by VARCHAR(255),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT unique_pack_subject UNIQUE (pack_source, pack_name, subject_type, subject_id),
    CONSTRAINT chk_pack_subject_type CHECK (subject_type IN ('user','group')),
    CONSTRAINT chk_pack_mode CHECK (mode IN ('mandatory','optional'))
);
CREATE INDEX IF NOT EXISTS idx_pcpa_subject ON pomeguac_connection_pack_assignment(subject_type, subject_id);
CREATE INDEX IF NOT EXISTS idx_pcpa_pack ON pomeguac_connection_pack_assignment(pack_source, pack_name);

CREATE TABLE IF NOT EXISTS pomeguac_connection_pack_selection (
    id SERIAL PRIMARY KEY,
    owner_username VARCHAR(255) NOT NULL,
    pack_source VARCHAR(100) NOT NULL,
    pack_name VARCHAR(150) NOT NULL,
    selected BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT unique_owner_pack UNIQUE (owner_username, pack_source, pack_name)
);
CREATE INDEX IF NOT EXISTS idx_pcps_owner ON pomeguac_connection_pack_selection(owner_username);

ALTER TABLE pomeguac_connection_ownership ADD COLUMN IF NOT EXISTS pack_source VARCHAR(100);
ALTER TABLE pomeguac_connection_ownership ADD COLUMN IF NOT EXISTS pack_name VARCHAR(150);
CREATE INDEX IF NOT EXISTS idx_pco_pack ON pomeguac_connection_ownership(pack_source, pack_name);

INSERT INTO pomeguac_schema_version (version, description)
SELECT 4, 'Packs de connexions (distribution + provenance, packs sous TEMPLATES/PACKS) - 2026-07-25'
WHERE NOT EXISTS (SELECT 1 FROM pomeguac_schema_version WHERE version = 4);

COMMIT;
