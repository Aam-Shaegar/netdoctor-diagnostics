CREATE TABLE decisions (
    id INTEGER PRIMARY KEY,
    session TEXT NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    evaluated INTEGER NOT NULL CHECK(evaluated >= 0),
    snapshot TEXT NOT NULL CHECK(json_valid(snapshot) AND json_extract(snapshot,'$.session')=session)
) STRICT;
CREATE INDEX decisions_by_session ON decisions(session, id DESC);
PRAGMA user_version=3;
