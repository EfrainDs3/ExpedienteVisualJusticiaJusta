\set ON_ERROR_STOP on
BEGIN;
-- Run on the target database, never on the maintenance connection.
SELECT current_database() AS target \gset
REVOKE CONNECT ON DATABASE :"target" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"target" TO expediente;
DO $$
BEGIN
    IF EXISTS (
        SELECT FROM pg_database d, LATERAL aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a
        WHERE d.datname=current_database() AND a.grantee=0 AND a.privilege_type='CONNECT'
    ) OR NOT has_database_privilege('expediente', current_database(), 'CONNECT') THEN
        RAISE EXCEPTION 'No se pudieron verificar los permisos de conexión';
    END IF;
END $$;
COMMIT;
