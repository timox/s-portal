-- ============================================================================
-- Rollback v4 -> v3 : Packs de connexions
-- ============================================================================
-- REVERSIBLE SANS PERTE DE DONNEES v3 : la migration v4 est purement additive
-- (nouvelles tables + colonnes NULL sur les lignes existantes). Le rollback
-- supprime ces ajouts et restaure l'etat v3 exact.
--
-- ATTENTION : les donnees PROPRES a v4 sont perdues (affectations, selections,
-- et le rattachement pack des connexions materialisees). Les connexions
-- Guacamole materialisees ne sont PAS supprimees ici : seule leur provenance de
-- pack disparait (elles redeviennent des lignes ownership sans pack).
--
-- A executer depuis la VM uniquement si une validation post-migration echoue.

BEGIN;

-- 1. Retirer les colonnes de provenance de pack sur l'ownership (v3 intact).
DROP INDEX IF EXISTS idx_pco_pack;
ALTER TABLE pomeguac_connection_ownership DROP COLUMN IF EXISTS pack_name;
ALTER TABLE pomeguac_connection_ownership DROP COLUMN IF EXISTS pack_source;

-- Remettre en 'personal_clone' toute connexion qui aurait ete geree par un pack
-- (elle redevient une connexion personnelle non geree, jamais supprimee).
UPDATE pomeguac_connection_ownership
   SET ownership_type = 'personal_clone'
 WHERE ownership_type = 'pack_managed';

-- 2. Supprimer les tables v4.
DROP TABLE IF EXISTS pomeguac_connection_pack_selection CASCADE;
DROP TABLE IF EXISTS pomeguac_connection_pack_assignment CASCADE;

-- 3. Retirer la ligne de version v4.
DELETE FROM pomeguac_schema_version WHERE version = 4;

COMMIT;

DO $$
BEGIN
    RAISE NOTICE 'Rollback v4 -> v3 termine : tables de distribution supprimees, provenance de pack retiree de l''ownership, connexions materialisees conservees en personal_clone.';
END $$;
