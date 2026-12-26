CREATE TABLE deliveries (
    id TEXT PRIMARY KEY NOT NULL,
    details TEXT NOT NULL CHECK(json_valid(details) AND json_extract(details,'$.id')=id),
    session TEXT GENERATED ALWAYS AS (json_extract(details,'$.session')) STORED NOT NULL,
    state TEXT GENERATED ALWAYS AS (json_extract(details,'$.state')) STORED NOT NULL,
    expires INTEGER GENERATED ALWAYS AS (json_extract(details,'$.expires_ms')) STORED NOT NULL,
    proof BLOB,
    payload BLOB,
    CHECK((state='queued')=(payload IS NOT NULL))
) STRICT;
CREATE INDEX delivery_expiry ON deliveries(expires);
CREATE UNIQUE INDEX one_pending ON deliveries(session) WHERE state='queued';
CREATE TRIGGER stop_deleted AFTER DELETE ON episodes
BEGIN
    UPDATE deliveries SET details=json_set(details,'$.state','unconfirmed'),payload=NULL
    WHERE session=OLD.id AND state='queued';
END;
PRAGMA user_version=2;
