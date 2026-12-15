-- ============================================================================
-- Migration données v2 → v3
-- ============================================================================
-- Convertit user_connection_credentials vers le nouveau modèle :
--   - credential_account (credentials indépendants)
--   - credential_binding (associations)
--   - connection_ownership (clones modifiables)
--
-- À exécuter APRÈS création des tables schema-v3.sql
-- À exécuter PENDANT INTERRUPTION DE SERVICE (M1)
-- Voir STABILISATION-FONCTIONNELLE.md phase M2

BEGIN;

-- ============================================================================
-- PHASE 1 : Credenziale account — Créer depuis credentials legacy
-- ============================================================================
-- Migration strategy :
--   - is_default = TRUE → label = 'AD principal' (par convention)
--   - cred_name IS NOT NULL → label = cred_name
--   - Sinon → label = 'connection-{connection_id}' (temporaire, utilisateur va renommer)

INSERT INTO pomeguac_credential_account (owner_username, label, login, encrypted_password, encryption_nonce, expires_in_hours, is_active, created_at, updated_at)
SELECT DISTINCT
    ucc.username,
    CASE
        WHEN ucc.is_default = TRUE THEN 'AD principal'
        WHEN ucc.cred_name IS NOT NULL THEN ucc.cred_name
        WHEN ucc.connection_id IS NOT NULL THEN 'connection-' || ucc.connection_id::text
        ELSE 'imported-' || ucc.id::text
    END as label,
    COALESCE(ucc.ad_login, 'imported-user'),
    COALESCE(ucc.encrypted_password, ''),
    COALESCE(ucc.encryption_iv, ''),
    COALESCE(ucc.expires_in_hours, 8),
    COALESCE(ucc.is_active, TRUE),
    COALESCE(ucc.created_at, CURRENT_TIMESTAMP),
    COALESCE(ucc.updated_at, CURRENT_TIMESTAMP)
FROM user_connection_credentials ucc
WHERE ucc.is_active = TRUE
ON CONFLICT (owner_username, label) DO NOTHING;

-- ============================================================================
-- PHASE 2 : Credential binding — Créer depuis associations legacy
-- ============================================================================
-- Pour chaque (username, connection_id) legacy, chercher/créer le credential correspondant
-- et créer une binding vers celui-ci.

INSERT INTO pomeguac_credential_binding (owner_username, source, connection_id, credential_account_id, binding_type, created_at, updated_at)
SELECT
    ucc.username,
    'local' as source,  -- nom de la source locale (db.py get_all_db_sources)
    ucc.connection_id,
    pca.id,
    'explicit' as binding_type,
    COALESCE(ucc.created_at, CURRENT_TIMESTAMP),
    COALESCE(ucc.updated_at, CURRENT_TIMESTAMP)
FROM user_connection_credentials ucc
LEFT JOIN pomeguac_credential_account pca ON
    pca.owner_username = ucc.username AND
    pca.label = CASE
        WHEN ucc.is_default = TRUE THEN 'AD principal'
        WHEN ucc.cred_name IS NOT NULL THEN ucc.cred_name
        WHEN ucc.connection_id IS NOT NULL THEN 'connection-' || ucc.connection_id::text
        ELSE 'imported-' || ucc.id::text
    END
WHERE ucc.is_active = TRUE AND pca.id IS NOT NULL AND ucc.connection_id IS NOT NULL
ON CONFLICT (owner_username, source, connection_id) DO NOTHING;

-- ============================================================================
-- PHASE 3 : Connection ownership — Identifier et créer pour clones personnels
-- ============================================================================
-- Heuristique : Une connexion est probablement un clone personnel si :
--   1. Nommée "username - <desc>" (convention d'arborescence Guacamole)
--   2. Propriétaire unique par rapport à d'autres utilisateurs
--   3. NOT dans un groupe "Templates", "Shared", "Admin", "Legacy"
--
-- Note : Cette heuristique peut échouer. En cas de doute → non modifiable (sûr).
--
-- À implémenter : Query sur guacamole_connection_group + guacamole_connection
-- Pour l'MVP, laisser cette table vide ou la remplir manuellement.
-- credentials-api refusera TOUTE modification sans ownership.

-- (À remplir manuellement après migration, voir rapport M2.4)

-- ============================================================================
-- RAPPORT DE MIGRATION
-- ============================================================================
-- Afficher statistiques

DO $$
DECLARE
    v_cred_account INT;
    v_cred_binding INT;
    v_ownership INT;
    v_legacy_active INT;
BEGIN
    SELECT COUNT(*) INTO v_cred_account FROM pomeguac_credential_account;
    SELECT COUNT(*) INTO v_cred_binding FROM pomeguac_credential_binding;
    SELECT COUNT(*) INTO v_ownership FROM pomeguac_connection_ownership;
    SELECT COUNT(*) INTO v_legacy_active FROM user_connection_credentials WHERE is_active = TRUE;

    RAISE NOTICE '==== RAPPORT MIGRATION V2 -> V3 ====';
    RAISE NOTICE 'credential_account crees : %', v_cred_account;
    RAISE NOTICE 'credential_binding crees : %', v_cred_binding;
    RAISE NOTICE 'connection_ownership     : % (a remplir : clones personnels, M2.4)', v_ownership;
    RAISE NOTICE 'legacy (v2) actifs       : %', v_legacy_active;
    RAISE NOTICE 'NB: sans ownership, credentials-api refuse toute modification (defaut sur).';
END $$;

COMMIT;
