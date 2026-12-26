CREATE TABLE incidents (
    org uuid NOT NULL REFERENCES organizations,
    id uuid NOT NULL,
    node text NOT NULL CHECK(node IN ('alpha','beta')),
    hour_utc integer NOT NULL CHECK(hour_utc>=0),
    opened_at timestamptz NOT NULL,
    owner_id uuid NOT NULL,
    version integer NOT NULL DEFAULT 1 CHECK(version>0),
    restored_at timestamptz,
    restored_by uuid,
    PRIMARY KEY(org,id),
    UNIQUE(org,node,hour_utc),
    FOREIGN KEY(org,owner_id) REFERENCES staff,
    FOREIGN KEY(org,restored_by) REFERENCES staff
);
CREATE TABLE incident_scope (
    org uuid NOT NULL,
    incident_id uuid NOT NULL,
    receipt_id uuid NOT NULL,
    PRIMARY KEY(org,incident_id,receipt_id),
    FOREIGN KEY(org,incident_id) REFERENCES incidents,
    FOREIGN KEY(org,receipt_id) REFERENCES observations ON DELETE CASCADE
);
ALTER TABLE incidents ENABLE ROW LEVEL SECURITY;
ALTER TABLE incident_scope ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON incidents USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);
CREATE POLICY tenant ON incident_scope USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);

CREATE VIEW node_signals WITH (security_invoker=true) AS
    SELECT o.org,o.case_id,o.receipt_id,c.line,o.hour_utc,n.node,n.quality,r.received_at,r.expires_at
    FROM observations o
    JOIN cases c ON (c.org,c.id)=(o.org,o.case_id)
    JOIN receipts r ON (r.org,r.id)=(o.org,o.receipt_id)
    CROSS JOIN LATERAL (VALUES ('alpha',o.alpha),('beta',o.beta)) AS n(node,quality)
    WHERE c.status<>'cancelled' AND r.revoked_at IS NULL AND r.erased_at IS NULL;
