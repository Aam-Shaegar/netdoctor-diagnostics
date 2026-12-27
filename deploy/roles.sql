DO $$
DECLARE
    group_name text;
BEGIN
    FOREACH group_name IN ARRAY ARRAY['nd_api','nd_delivery','nd_review'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=group_name) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS', group_name);
        ELSIF EXISTS (
            SELECT 1 FROM pg_roles r WHERE r.rolname=group_name AND
                (r.rolcanlogin OR r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls
                    OR EXISTS (SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid)
                    OR EXISTS (SELECT 1 FROM pg_class c WHERE c.relowner=r.oid))
        ) THEN
            RAISE EXCEPTION 'Unsafe permissions for %', group_name;
        END IF;
    END LOOP;
END $$;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO nd_api, nd_delivery, nd_review;
GRANT EXECUTE ON FUNCTION take_review(uuid,bytea) TO nd_review;
GRANT SELECT (expires_at), DELETE ON review_permits TO nd_delivery;
GRANT SELECT, INSERT, DELETE ON company_profiles TO nd_api;
GRANT SELECT, DELETE, INSERT (org,id,issuer,issuer_revision,login,role,nodes,digest,issued_at,expires_at), UPDATE (digest,factor,expires_at) ON invitations TO nd_api;
GRANT UPDATE (require_otp,access_revision) ON organizations TO nd_api;
GRANT EXECUTE ON FUNCTION activate_invitation(uuid,uuid,bytea,timestamptz) TO nd_api;
GRANT EXECUTE ON FUNCTION purge_invitations() TO nd_delivery;
GRANT SELECT ON schema_versions TO nd_api, nd_delivery;
GRANT SELECT ON delivery_health TO nd_api;
GRANT SELECT, INSERT, UPDATE ON delivery_health TO nd_delivery;
GRANT INSERT ON audit_events TO nd_api, nd_delivery;
DO $$
BEGIN
    IF to_regclass('account_activity') IS NOT NULL THEN
        GRANT SELECT ON account_activity TO nd_api;
    END IF;
    IF to_regclass('accounting_units') IS NOT NULL THEN
        GRANT SELECT, INSERT (org,code,digits) ON accounting_units TO nd_api;
    END IF;
END $$;
GRANT SELECT, UPDATE (revision,report_days,grant_seconds,monthly_cap,pilot,setup_minor,line_minor,minute_minor,visit_minor,allowed_clients,nodes,integration) ON organizations TO nd_api;
GRANT SELECT, UPDATE (last_step,role,enabled,nodes,revision) ON staff TO nd_api;
GRANT SELECT, INSERT, UPDATE ON sessions, cases, grants, receipts, rate_buckets, pilot_assignments, service_events, dispatch, incidents TO nd_api;
GRANT SELECT, INSERT ON contracts, case_events, incident_scope, cancelled_operations TO nd_api;
GRANT SELECT, INSERT, DELETE ON observations TO nd_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON report_bodies TO nd_api;
GRANT SELECT ON node_signals, active_lines TO nd_api;
GRANT SELECT (id,slug,enabled,integration) ON organizations TO nd_delivery;
GRANT SELECT (org,id,line,reference) ON cases TO nd_delivery;
GRANT SELECT, UPDATE ON dispatch TO nd_delivery;
GRANT SELECT (minute), DELETE ON rate_buckets TO nd_delivery;
GRANT SELECT (expires_at,revoked_at), DELETE ON sessions TO nd_delivery;
GRANT SELECT (id,expires_at), DELETE ON grants TO nd_delivery;
GRANT SELECT (grant_id,expires_at), DELETE ON receipts TO nd_delivery;
GRANT SELECT (expires_at), DELETE ON cancelled_operations TO nd_delivery;
