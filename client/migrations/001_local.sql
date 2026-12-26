CREATE TABLE episodes (
    id TEXT PRIMARY KEY NOT NULL,
    started INTEGER NOT NULL,
    expires INTEGER NOT NULL CHECK(expires > started),
    finished INTEGER NOT NULL CHECK(finished IN (0, 1)),
    body TEXT NOT NULL CHECK(json_valid(body))
) STRICT;
CREATE INDEX episode_expiry ON episodes(expires);
PRAGMA user_version = 1;
