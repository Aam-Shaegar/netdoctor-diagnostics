ALTER TABLE organizations
    ADD COLUMN require_otp boolean NOT NULL DEFAULT false,
    ADD COLUMN access_revision integer NOT NULL DEFAULT 1 CHECK (access_revision>0);

CREATE TABLE invitations (
    org uuid NOT NULL REFERENCES organizations,
    id uuid NOT NULL,
    issuer uuid,
    issuer_revision integer,
    login text NOT NULL CHECK (login ~ '^[a-z0-9_-]{2,40}$'),
    role text NOT NULL CHECK (role IN ('agent','engineer','supervisor','admin')),
    nodes text[] NOT NULL CHECK (nodes <@ ARRAY['alpha','beta'] AND cardinality(nodes)<=2),
    digest bytea NOT NULL CHECK (octet_length(digest)=32),
    factor bytea,
    issued_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (org,id),
    UNIQUE (org,login),
    UNIQUE (org,digest),
    FOREIGN KEY (org,issuer) REFERENCES staff,
    CHECK ((issuer IS NULL)=(issuer_revision IS NULL)),
    CHECK (issuer IS NOT NULL OR role='admin'),
    CHECK (expires_at>issued_at AND expires_at<=issued_at+interval '24 hours')
);
CREATE INDEX invitation_expiry ON invitations(expires_at);
CREATE INDEX invitation_issuer ON invitations(org,issuer);
ALTER TABLE invitations ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON invitations
    USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid)
    WITH CHECK (org=nullif(current_setting('netdoctor.org',true),'')::uuid AND
      (issuer IS NOT NULL OR factor IS NOT NULL));

CREATE FUNCTION activate_invitation(company uuid, selected uuid, expected bytea, moment timestamptz)
RETURNS uuid
LANGUAGE SQL VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp
BEGIN ATOMIC
    WITH claimed AS (
        DELETE FROM invitations i USING organizations o
        WHERE i.org=company AND i.org=nullif(current_setting('netdoctor.org',true),'')::uuid
          AND o.id=i.org AND o.enabled AND i.id=selected AND i.digest=expected
          AND i.factor IS NOT NULL AND i.expires_at>moment AND i.expires_at>clock_timestamp()
          AND (
            (i.issuer IS NULL AND i.role='admin' AND NOT EXISTS (SELECT 1 FROM staff s WHERE s.org=company))
            OR EXISTS (SELECT 1 FROM staff s WHERE s.org=i.org AND s.id=i.issuer
                       AND s.revision=i.issuer_revision AND s.enabled AND s.role='admin')
          )
        RETURNING i.org,i.id,i.login,i.role,i.nodes,i.digest,i.factor
    )
    INSERT INTO staff(org,id,login,role,nodes,credential,factor)
    SELECT c.org,c.id,c.login,c.role,c.nodes,c.digest,c.factor FROM claimed c
    ON CONFLICT DO NOTHING RETURNING id;
END;
REVOKE ALL ON FUNCTION activate_invitation(uuid,uuid,bytea,timestamptz) FROM PUBLIC;

CREATE FUNCTION purge_invitations() RETURNS void
LANGUAGE SQL VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp
BEGIN ATOMIC
    DELETE FROM invitations WHERE expires_at<=clock_timestamp();
END;
REVOKE ALL ON FUNCTION purge_invitations() FROM PUBLIC;
