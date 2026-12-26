CREATE TABLE organizations (
    id uuid PRIMARY KEY,
    slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9_-]{2,40}$'),
    enabled boolean NOT NULL DEFAULT true,
    report_days integer NOT NULL DEFAULT 14 CHECK (report_days BETWEEN 1 AND 14),
    grant_seconds integer NOT NULL DEFAULT 600 CHECK (grant_seconds BETWEEN 30 AND 600),
    monthly_cap integer NOT NULL DEFAULT 1000 CHECK (monthly_cap BETWEEN 0 AND 10000000),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE staff (
    org uuid NOT NULL REFERENCES organizations,
    id uuid NOT NULL,
    role text NOT NULL CHECK (role IN ('agent','engineer','supervisor','admin')),
    login text NOT NULL CHECK (login ~ '^[a-z0-9_-]{2,40}$'),
    enabled boolean NOT NULL DEFAULT true,
    credential bytea NOT NULL UNIQUE,
    factor bytea NOT NULL,
    last_step bigint NOT NULL DEFAULT -1,
    PRIMARY KEY (org, id),
    UNIQUE (org, login)
);

CREATE TABLE sessions (
    id uuid PRIMARY KEY,
    org uuid NOT NULL,
    staff_id uuid NOT NULL,
    token_hash bytea NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    stepped_until timestamptz,
    revoked_at timestamptz,
    FOREIGN KEY (org, staff_id) REFERENCES staff
);
CREATE INDEX session_expiry ON sessions(expires_at);

CREATE TABLE cases (
    org uuid NOT NULL,
    id uuid NOT NULL,
    owner_id uuid NOT NULL,
    reference text NOT NULL CHECK (reference ~ '^[A-Za-z0-9_-]{1,60}$'),
    line text NOT NULL CHECK (line ~ '^[A-Za-z0-9_-]{1,64}$'),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','escalated','closed','cancelled')),
    version integer NOT NULL DEFAULT 1 CHECK(version > 0),
    opened_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org, id),
    FOREIGN KEY (org, owner_id) REFERENCES staff,
    UNIQUE (org, reference)
);
CREATE INDEX case_owner ON cases(org, owner_id, opened_at DESC);
CREATE INDEX case_line ON cases(org, line, opened_at);
ALTER TABLE cases ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON cases USING (org = nullif(current_setting('netdoctor.org', true),'')::uuid);

CREATE TABLE grants (
    id uuid PRIMARY KEY,
    org uuid NOT NULL,
    case_id uuid NOT NULL,
    prefix text NOT NULL UNIQUE,
    digest bytea NOT NULL,
    expires_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 5),
    consumed_at timestamptz,
    revoked_at timestamptz,
    UNIQUE (org, case_id, id),
    FOREIGN KEY (org, case_id) REFERENCES cases
);
CREATE INDEX grant_expiry ON grants(expires_at);

CREATE TABLE receipts (
    id uuid PRIMARY KEY,
    org uuid NOT NULL,
    case_id uuid NOT NULL,
    grant_id uuid NOT NULL UNIQUE,
    session_id uuid NOT NULL,
    operation uuid NOT NULL UNIQUE,
    fingerprint bytea NOT NULL,
    revoke_hash bytea NOT NULL,
    received_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL CHECK(expires_at > received_at),
    revoked_at timestamptz,
    erased_at timestamptz,
    UNIQUE(org, case_id, id),
    FOREIGN KEY (org,case_id,grant_id) REFERENCES grants(org,case_id,id)
);
CREATE INDEX receipt_expiry ON receipts(expires_at);
CREATE INDEX receipt_case ON receipts(org,case_id,received_at);

CREATE TABLE report_bodies (
    org uuid NOT NULL,
    case_id uuid NOT NULL,
    receipt_id uuid PRIMARY KEY,
    ciphertext bytea NOT NULL,
    training boolean NOT NULL DEFAULT false,
    FOREIGN KEY (org,case_id,receipt_id) REFERENCES receipts(org,case_id,id) ON DELETE CASCADE
);
ALTER TABLE report_bodies ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON report_bodies USING (org = nullif(current_setting('netdoctor.org', true),'')::uuid);

CREATE TABLE audit_events (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org uuid NOT NULL REFERENCES organizations,
    actor uuid,
    kind text NOT NULL,
    object_id uuid NOT NULL,
    at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_owner ON audit_events(org,at);

CREATE TABLE rate_buckets (
    scope bytea NOT NULL,
    minute bigint NOT NULL,
    used integer NOT NULL CHECK(used > 0),
    PRIMARY KEY (scope,minute)
);
