CREATE TABLE cancelled_operations (
    operation uuid PRIMARY KEY,
    revoke_hash bytea NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX cancellation_expiry ON cancelled_operations(expires_at);
