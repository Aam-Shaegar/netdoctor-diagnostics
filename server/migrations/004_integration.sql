CREATE TABLE dispatch (
    org uuid NOT NULL,
    case_id uuid NOT NULL,
    id uuid NOT NULL,
    version integer NOT NULL CHECK(version>0),
    kind text NOT NULL CHECK(kind IN ('created','linked','note','escalate','close','cancel')),
    occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    hour_utc integer,
    resolution text,
    attempts integer NOT NULL DEFAULT 0 CHECK(attempts>=0),
    ready_at timestamptz NOT NULL,
    lease_key uuid,
    lease_until timestamptz,
    delivered_at timestamptz,
    dead boolean NOT NULL DEFAULT false,
    failure text,
    PRIMARY KEY(org,id),
    UNIQUE(org,case_id,version),
    FOREIGN KEY(org,case_id) REFERENCES cases,
    CHECK((lease_until IS NULL)=(lease_key IS NULL))
);
CREATE INDEX dispatch_wait ON dispatch(org,ready_at) WHERE delivered_at IS NULL AND NOT dead;
CREATE INDEX dispatch_confirmed ON dispatch(org,delivered_at);
ALTER TABLE dispatch ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON dispatch USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);
