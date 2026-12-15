-- ============================================================================
-- Credentials API v4 Schema — Packs de connexions (distribution + provenance)
-- ============================================================================
-- Un pack N'EST PAS un objet portail : c'est un sous-groupe de connexions prepare
-- dans Guacamole sous TEMPLATES/PACKS/PACK-* (sa composition = le contenu du
-- groupe, dans Guacamole). La base portail ne stocke que ce que Guacamole ne
-- modelise pas :
--   - la DISTRIBUTION : quel groupe/utilisateur recoit quel pack, en quel mode
--     (obligatoire = copie d'emblee ; facultatif = opt-in utilisateur) ;
--   - la PROVENANCE : quelle connexion materialisee vient de quel pack.
-- Le pack est designe par (pack_source, pack_name) -- ex. ('local','PACK-OFFICE')
-- -- stable meme si le groupe Guacamole est supprime/recree.
--
-- Contrat complet : docs/03-architecture/CONNECTION-PACKS-CONTRAT.md
-- Migration additive : migrate-v4-packs.sql   |   Rollback : rollback-v4-packs.sql
--
-- Applique reellement au BOOT par db.ensure_schema(is_local=True) (idempotent).
-- Ce fichier est le miroir de reference (audit / rollback manuel depuis la VM).

-- ============================================================================
-- 1. pomeguac_connection_pack_assignment : distribution pack -> sujet + mode
-- ============================================================================
-- subject_type='user' (exception nominative) ou 'group' (claim Keycloak groups).
-- mode obligatoire (mandatory, provisionne d'emblee sur appartenance au groupe)
-- ou facultatif (optional, mis a disposition, opt-in explicite). Une affectation
-- par sujet et par pack.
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

-- ============================================================================
-- 2. pomeguac_connection_pack_selection : opt-in utilisateur (packs facultatifs)
-- ============================================================================
-- Absence de ligne = non selectionne. Un pack obligatoire ignore la selection.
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

-- ============================================================================
-- 3. Extension de provenance sur pomeguac_connection_ownership (table v3)
-- ============================================================================
-- Une connexion copiee depuis un pack : ownership_type='pack_managed' + le pack
-- d'origine (pack_source, pack_name). Pas de table d'instances concurrente ;
-- ownership reste la source de verite du grain (source, connection_id). Le
-- reconciliateur (P1.4) ne retire que des lignes pack_managed non personnalisees.
ALTER TABLE pomeguac_connection_ownership ADD COLUMN IF NOT EXISTS pack_source VARCHAR(100);
ALTER TABLE pomeguac_connection_ownership ADD COLUMN IF NOT EXISTS pack_name VARCHAR(150);
CREATE INDEX IF NOT EXISTS idx_pco_pack ON pomeguac_connection_ownership(pack_source, pack_name);

-- ============================================================================
-- VERSION DE SCHEMA
-- ============================================================================
INSERT INTO pomeguac_schema_version (version, description)
SELECT 4, 'Packs de connexions (distribution + provenance, packs sous TEMPLATES/PACKS) - 2026-07-25'
WHERE NOT EXISTS (SELECT 1 FROM pomeguac_schema_version WHERE version = 4);
