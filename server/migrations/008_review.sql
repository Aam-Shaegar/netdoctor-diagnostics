CREATE TABLE review_permits (
    id uuid PRIMARY KEY,
    org uuid NOT NULL REFERENCES organizations,
    reviewer name NOT NULL,
    reviewer_id oid NOT NULL,
    digest bytea NOT NULL CHECK(octet_length(digest)=32),
    outcomes uuid[] NOT NULL CHECK(cardinality(outcomes) BETWEEN 1 AND 2000),
    issued_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL CHECK(expires_at>issued_at AND expires_at<=issued_at+interval '24 hours'),
    used_at timestamptz
);
CREATE INDEX review_expiry ON review_permits(expires_at);
CREATE INDEX review_org ON review_permits(org);

CREATE FUNCTION take_review(requested uuid, expected bytea)
RETURNS TABLE(outcome uuid, tenant uuid, line text, resolution text, received_at timestamptz, valid_until timestamptz, ciphertext bytea)
LANGUAGE SQL VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp
BEGIN ATOMIC
    WITH claimed AS (
        UPDATE review_permits AS p SET used_at=clock_timestamp()
        FROM pg_catalog.pg_roles u
        WHERE p.id=requested AND p.digest=expected AND p.used_at IS NULL
          AND p.expires_at>clock_timestamp() AND p.reviewer=session_user
          AND u.oid=p.reviewer_id AND u.rolname=session_user AND u.rolcanlogin
          AND NOT (u.rolsuper OR u.rolcreatedb OR u.rolbypassrls OR u.rolcreaterole OR u.rolreplication)
        RETURNING p.id,p.org,p.outcomes,p.expires_at
    ), logged AS (
        INSERT INTO audit_events(org,kind,object_id)
        SELECT p.org,'review.claimed',p.id FROM claimed p
        RETURNING object_id
    )
    SELECT e.id,p.org,c.line,e.resolution,r.received_at,least(e.expires_at,p.expires_at),b.ciphertext
    FROM claimed p JOIN logged l ON l.object_id=p.id
    JOIN label_evidence e ON e.org=p.org AND e.id=ANY(p.outcomes)
    JOIN cases c ON (c.org,c.id)=(e.org,e.case_id)
    JOIN receipts r ON (r.org,r.case_id,r.id)=(e.org,e.case_id,e.receipt_id)
    JOIN report_bodies b ON (b.org,b.case_id,b.receipt_id)=(e.org,e.case_id,e.receipt_id)
    WHERE c.status='closed' AND e.expires_at>clock_timestamp()
    ORDER BY e.id;
END;
REVOKE ALL ON FUNCTION take_review(uuid,bytea) FROM PUBLIC;
