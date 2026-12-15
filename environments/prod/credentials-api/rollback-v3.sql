-- ============================================================================
-- Rollback v3 → v2
-- ============================================================================
-- À exécuter UNIQUEMENT si validation post-migration échoue (phase M5 KO).
-- Voir STABILISATION-FONCTIONNELLE.md mitigation des risques (p. 479).

BEGIN;

-- ============================================================================
-- DROP les tables v3
-- ============================================================================
DROP TABLE IF EXISTS pomeguac_credential_binding CASCADE;
DROP TABLE IF EXISTS pomeguac_connection_ownership CASCADE;
DROP TABLE IF EXISTS pomeguac_credential_account CASCADE;
DROP TABLE IF EXISTS pomeguac_schema_version CASCADE;

-- ============================================================================
-- Vérifier que user_connection_credentials (v2) existe encore
-- ============================================================================
-- Si elle a été renommée vers _v2_legacy, la renommer de retour
ALTER TABLE IF EXISTS user_connection_credentials_v2_legacy
    RENAME TO user_connection_credentials;

-- ============================================================================
-- Redéployer code v2
-- ============================================================================
-- (Hors scope SQL : voir STABILISATION-FONCTIONNELLE.md phase M5.1)
-- Instructions :
--   1. Retirer image credentials-api:v3 du docker-compose.yml
--   2. Restaurer la version v2
--   3. Relancer : docker-compose up -d credentials-api
--   4. Vérifier health : curl /health

COMMIT;

-- ============================================================================
-- Rapport rollback
-- ============================================================================
DO $$
BEGIN
    RAISE NOTICE '
╔════════════════════════════════════════════════════════════════════╗
║                       ROLLBACK V3 → V2                             ║
╠════════════════════════════════════════════════════════════════════╣
║                                                                      ║
║ ✓ Tables v3 supprimées (credential_account, binding, ownership)    ║
║ ✓ Table v2 user_connection_credentials restaurée (si existante)    ║
║                                                                      ║
║ ⚠️  Données perdues :                                               ║
║    - Modifications à pomeguac_credential_binding pendant v3        ║
║    - pomeguac_connection_ownership (usage v3 uniquement)           ║
║                                                                      ║
║ 📋 Checklist à compléter MANUELLEMENT :                             ║
║    1. ✓ Supprimer image v3 du registry (optionnel)                  ║
║    2. ⚬ Restaurer credentials-api:v2 dans docker-compose.yml       ║
║    3. ⚬ docker-compose down && docker-compose up -d                ║
║    4. ⚬ Vérifier curl https://portail/api/credentials/health      ║
║    5. ⚬ Signaler l'incident (voir logs, rapport de validation)     ║
║╚════════════════════════════════════════════════════════════════════╝
    ';
END $$;
