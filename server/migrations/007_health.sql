CREATE TABLE delivery_health (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    checked_at timestamptz NOT NULL,
    pending bigint NOT NULL CHECK(pending>=0),
    failed bigint NOT NULL CHECK(failed BETWEEN 0 AND pending),
    oldest timestamptz
);
