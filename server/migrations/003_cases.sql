ALTER TABLE organizations
    ADD COLUMN revision integer NOT NULL DEFAULT 1 CHECK(revision>0),
    ADD COLUMN pilot boolean NOT NULL DEFAULT false,
    ADD COLUMN setup_minor integer NOT NULL DEFAULT 0 CHECK(setup_minor>=0),
    ADD COLUMN line_minor integer NOT NULL DEFAULT 0 CHECK(line_minor>=0),
    ADD COLUMN minute_minor integer NOT NULL DEFAULT 0 CHECK(minute_minor>=0),
    ADD COLUMN visit_minor integer NOT NULL DEFAULT 0 CHECK(visit_minor>=0),
    ADD COLUMN allowed_clients text[] NOT NULL DEFAULT ARRAY['0.1.0'] CHECK(cardinality(allowed_clients) BETWEEN 1 AND 20),
    ADD COLUMN nodes text[] NOT NULL DEFAULT ARRAY['alpha','beta'] CHECK(nodes <@ ARRAY['alpha','beta']),
    ADD COLUMN integration boolean NOT NULL DEFAULT false;
ALTER TABLE staff
    ADD COLUMN nodes text[] NOT NULL DEFAULT ARRAY['alpha','beta'] CHECK(nodes <@ ARRAY['alpha','beta']),
    ADD COLUMN revision integer NOT NULL DEFAULT 1 CHECK(revision>0);
ALTER TABLE cases
    ADD COLUMN arm text NOT NULL DEFAULT 'standard' CHECK(arm IN ('standard','assisted','usual')),
    ADD COLUMN finished_at timestamptz;
ALTER TABLE receipts ADD COLUMN client_version text NOT NULL DEFAULT '0.1.0';

CREATE TABLE pilot_assignments (
    org uuid NOT NULL REFERENCES organizations,
    line text NOT NULL,
    arm text NOT NULL CHECK(arm IN ('assisted','usual')),
    PRIMARY KEY(org,line)
);

CREATE TABLE contracts (
    org uuid NOT NULL REFERENCES organizations,
    period date NOT NULL CHECK(extract(day from period)=1),
    cap integer NOT NULL CHECK(cap>=0),
    line_minor integer NOT NULL CHECK(line_minor>=0),
    setup_minor integer NOT NULL CHECK(setup_minor>=0),
    PRIMARY KEY(org,period)
);
CREATE UNIQUE INDEX one_setup ON contracts(org) WHERE setup_minor>0;

CREATE TABLE service_events (
    org uuid NOT NULL,
    receipt_id uuid NOT NULL,
    case_id uuid NOT NULL,
    period date NOT NULL,
    line text NOT NULL,
    received_at timestamptz NOT NULL,
    cancelled_at timestamptz,
    PRIMARY KEY(org,receipt_id),
    FOREIGN KEY(org,case_id) REFERENCES cases,
    FOREIGN KEY(org,period) REFERENCES contracts
);
CREATE INDEX events_by_line ON service_events(org,period,line) WHERE cancelled_at IS NULL;
CREATE INDEX events_by_case ON service_events(org,case_id);
CREATE VIEW active_lines WITH (security_invoker=true) AS
    SELECT org,period,line,min(received_at) AS first_service
    FROM service_events WHERE cancelled_at IS NULL GROUP BY org,period,line;

CREATE TABLE case_events (
    org uuid NOT NULL,
    case_id uuid NOT NULL,
    id uuid NOT NULL,
    version integer NOT NULL CHECK(version>1),
    actor uuid NOT NULL,
    occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    decision text NOT NULL CHECK(decision IN ('note','escalate','close','cancel')),
    line_result text NOT NULL CHECK(line_result IN ('unknown','normal','fault','unavailable')),
    resolution text NOT NULL CHECK(resolution IN ('unknown','device_updated','router_moved','load_stopped','line_repaired','dns_restored','service_restored')),
    evidence text NOT NULL CHECK(evidence IN ('unknown','reported','engineer')),
    before_id uuid,
    after_id uuid,
    customer_confirmed boolean NOT NULL,
    verified boolean NOT NULL,
    minutes integer NOT NULL CHECK(minutes BETWEEN 0 AND 1440),
    visit boolean NOT NULL,
    infrastructure_minor integer NOT NULL CHECK(infrastructure_minor>=0),
    install_minor integer NOT NULL CHECK(install_minor>=0),
    total_minor bigint NOT NULL CHECK(total_minor>=0),
    PRIMARY KEY(org,case_id,version),
    UNIQUE(org,id),
    FOREIGN KEY(org,case_id) REFERENCES cases,
    FOREIGN KEY(org,actor) REFERENCES staff,
    FOREIGN KEY(org,case_id,before_id) REFERENCES receipts(org,case_id,id) ON DELETE SET NULL (before_id),
    FOREIGN KEY(org,case_id,after_id) REFERENCES receipts(org,case_id,id) ON DELETE SET NULL (after_id),
    CHECK(NOT verified OR (decision='close' AND evidence='engineer' AND customer_confirmed AND resolution<>'unknown'))
);
CREATE INDEX events_links ON case_events(org,before_id,after_id);

CREATE TABLE observations (
    org uuid NOT NULL,
    case_id uuid NOT NULL,
    receipt_id uuid NOT NULL,
    hour_utc integer NOT NULL,
    uncertain boolean NOT NULL,
    alpha text NOT NULL CHECK(alpha IN ('normal','impaired','unknown','instrument')),
    beta text NOT NULL CHECK(beta IN ('normal','impaired','unknown','instrument')),
    PRIMARY KEY(org,receipt_id),
    FOREIGN KEY(org,case_id,receipt_id) REFERENCES receipts(org,case_id,id) ON DELETE CASCADE
);
CREATE INDEX observation_hour ON observations(org,hour_utc);

CREATE VIEW label_evidence WITH (security_invoker=true) AS
    SELECT e.org,e.case_id,e.id,e.resolution,b.receipt_id,e.after_id,
        least(r.expires_at,s.expires_at) AS expires_at
    FROM case_events e
    JOIN report_bodies b ON (b.org,b.case_id,b.receipt_id)=(e.org,e.case_id,e.before_id)
    JOIN report_bodies a ON (a.org,a.case_id,a.receipt_id)=(e.org,e.case_id,e.after_id)
    JOIN receipts r ON r.id=e.before_id
    JOIN receipts s ON s.id=e.after_id
    WHERE e.verified AND b.training AND a.training AND r.revoked_at IS NULL AND s.revoked_at IS NULL
      AND r.erased_at IS NULL AND s.erased_at IS NULL;

INSERT INTO contracts(org,period,cap,line_minor,setup_minor)
    SELECT DISTINCT r.org,date_trunc('month',r.received_at AT TIME ZONE 'UTC')::date,o.monthly_cap,o.line_minor,0
    FROM receipts r JOIN organizations o ON o.id=r.org;

INSERT INTO service_events(org,receipt_id,case_id,period,line,received_at,cancelled_at)
    SELECT r.org,r.id,r.case_id,date_trunc('month',r.received_at AT TIME ZONE 'UTC')::date,c.line,r.received_at,
        CASE WHEN c.status='cancelled' THEN now() END
    FROM receipts r JOIN cases c ON (c.org,c.id)=(r.org,r.case_id);

ALTER TABLE pilot_assignments ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE contracts ENABLE ROW LEVEL SECURITY;
ALTER TABLE service_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE observations ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON pilot_assignments USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);
CREATE POLICY tenant ON case_events USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);
CREATE POLICY tenant ON contracts USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);
CREATE POLICY tenant ON service_events USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);
CREATE POLICY tenant ON observations USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);
