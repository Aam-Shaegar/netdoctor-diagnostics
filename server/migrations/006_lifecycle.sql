ALTER TABLE organizations ADD COLUMN retired_at timestamptz;
ALTER TABLE organizations ADD CONSTRAINT retirement_closed CHECK (retired_at IS NULL OR (NOT enabled AND NOT integration));

CREATE TABLE retired_periods (
    org uuid NOT NULL REFERENCES organizations,
    period date NOT NULL,
    active bigint NOT NULL CHECK(active>=0),
    billable bigint NOT NULL CHECK(billable BETWEEN 0 AND active),
    total_minor bigint NOT NULL CHECK(total_minor>=0),
    PRIMARY KEY(org,period)
);
ALTER TABLE retired_periods ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON retired_periods USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);

ALTER VIEW label_evidence RENAME TO consented_pairs;
CREATE VIEW label_evidence WITH (security_invoker=true) AS
    SELECT p.* FROM consented_pairs p
    JOIN organizations o ON p.org=o.id AND o.enabled;
