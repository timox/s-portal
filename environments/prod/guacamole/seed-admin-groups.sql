-- =============================================================================
-- Guacamole — Seed des groupes admin mappes sur Keycloak
-- =============================================================================
-- Cree les user_groups Guacamole qui correspondent aux groupes Keycloak
-- (claim 'groups' du token OIDC), avec les memes permissions systeme que
-- l'utilisateur 'guacadmin' par defaut.
--
-- Mapping :
--   example-admin-guacamole   -> admin complet (memes droits que guacadmin)
--   example-user-guacamole    -> utilisateur standard (aucune perm systeme)
--
-- Idempotent : les INSERT utilisent ON CONFLICT DO NOTHING.
-- =============================================================================

-- 1. Creer les entity pour les groupes s'ils n'existent pas
INSERT INTO guacamole_entity (name, type)
VALUES
  ('example-admin-guacamole', 'USER_GROUP'),
  ('example-user-guacamole',  'USER_GROUP'),
  ('example-admin-portail',   'USER_GROUP')
ON CONFLICT (name, type) DO NOTHING;

-- 2. Creer les user_group lies
INSERT INTO guacamole_user_group (entity_id, disabled)
SELECT entity_id, FALSE FROM guacamole_entity
WHERE type = 'USER_GROUP'
  AND name IN ('example-admin-guacamole', 'example-user-guacamole', 'example-admin-portail')
  AND entity_id NOT IN (SELECT entity_id FROM guacamole_user_group);

-- 3. Grant TOUTES les permissions systeme aux groupes admin
--    (memes droits que guacadmin : ADMINISTER + create tous types)
INSERT INTO guacamole_system_permission (entity_id, permission)
SELECT e.entity_id, p.permission
FROM guacamole_entity e
CROSS JOIN (VALUES
  ('ADMINISTER'::guacamole_system_permission_type),
  ('CREATE_USER'::guacamole_system_permission_type),
  ('CREATE_USER_GROUP'::guacamole_system_permission_type),
  ('CREATE_CONNECTION'::guacamole_system_permission_type),
  ('CREATE_CONNECTION_GROUP'::guacamole_system_permission_type),
  ('CREATE_SHARING_PROFILE'::guacamole_system_permission_type)
) p(permission)
WHERE e.type = 'USER_GROUP'
  AND e.name IN ('example-admin-guacamole', 'example-admin-portail')
ON CONFLICT (entity_id, permission) DO NOTHING;

-- 4. Log confirmation (visible dans les logs postgres/Ansible)
DO $$
BEGIN
  RAISE NOTICE 'Guacamole seed : % group(s), % system permission(s)',
    (SELECT COUNT(*) FROM guacamole_user_group),
    (SELECT COUNT(*) FROM guacamole_system_permission);
END $$;
