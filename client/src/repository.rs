mod audit;
mod delivery;
use crate::domain::{Fault, Result, Session};
use crate::ports::EpisodeStore;
use rusqlite::{Connection, OptionalExtension, params};
use std::path::Path;
use std::time::Duration;
use uuid::Uuid;

pub struct LocalDb {
    db: Connection,
}

fn storage<T>(result: rusqlite::Result<T>) -> Result<T> {
    result.map_err(|_| Fault::Storage)
}

fn timestamp(value: u64) -> Result<i64> {
    i64::try_from(value).map_err(|_| Fault::Invalid)
}

fn decode(data: String) -> Result<Session> {
    serde_json::from_str(&data).map_err(|_| Fault::Storage)
}

impl LocalDb {
    pub fn inspect(path: &Path) -> Result<Self> {
        if path.is_symlink() || !path.is_file() {
            return Err(Fault::Storage);
        }
        let db = storage(Connection::open_with_flags(
            path,
            rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY,
        ))?;
        storage(db.busy_timeout(Duration::from_secs(2)))?;
        Ok(Self { db })
    }

    pub fn open(path: &Path) -> Result<Self> {
        let mut db = storage(Connection::open(path))?;
        storage(db.busy_timeout(Duration::from_secs(2)))?;
        storage(db.execute_batch(
            "PRAGMA foreign_keys=ON; PRAGMA secure_delete=ON; PRAGMA synchronous=FULL;",
        ))?;
        let tx = storage(db.transaction())?;
        let version: u32 = storage(tx.query_row("PRAGMA user_version", [], |row| row.get(0)))?;
        if version > crate::domain::PROFILE_SCHEMA {
            return Err(Fault::Storage);
        }
        if version == 0 {
            storage(tx.execute_batch(include_str!("../migrations/001_local.sql")))?
        }
        if version < 2 {
            storage(tx.execute_batch(include_str!("../migrations/002_queue.sql")))?
        }
        if version < 3 {
            storage(tx.execute_batch(include_str!("../migrations/003_decisions.sql")))?
        }
        storage(tx.commit())?;
        Ok(Self { db })
    }

    pub fn recover(&mut self, now: u64) -> Result<usize> {
        self.purge(now)?;
        let mut resumed = 0;
        for mut episode in self.list(now)? {
            if episode.finished {
                continue;
            }
            if episode
                .intervals
                .iter()
                .all(|i| i.samples.is_empty() && i.marks_ms.is_empty())
            {
                self.delete(episode.id)?;
                continue;
            }
            if let Some(last) = episode.intervals.last_mut() {
                let latest = last
                    .samples
                    .last()
                    .map_or(last.start_ms, |s| s.at_ms)
                    .max(*last.marks_ms.last().unwrap_or(&last.start_ms));
                last.end_ms.get_or_insert(latest);
            }
            episode.finished = true;
            self.save(&episode)?;
            resumed += 1;
        }
        Ok(resumed)
    }
}

impl EpisodeStore for LocalDb {
    fn save(&mut self, session: &Session) -> Result<()> {
        let tx = storage(self.db.transaction())?;
        let body = serde_json::to_string(session).map_err(|_| Fault::Storage)?;
        let expires = session.expires_ms()?;
        storage(tx.execute(
            "INSERT INTO episodes(id,started,expires,finished,body) VALUES(?1,?2,?3,?4,?5)
             ON CONFLICT(id) DO UPDATE SET finished=excluded.finished,body=excluded.body,expires=excluded.expires
             WHERE episodes.started=excluded.started AND episodes.finished=0",
            params![
                session.id.to_string(),
                timestamp(session.utc_ms)?,
                timestamp(expires)?,
                session.finished,
                body
            ],
        ))?;
        if tx.changes() != 1 {
            return Err(Fault::Invalid);
        }
        storage(tx.execute(
            "DELETE FROM episodes WHERE id IN (SELECT id FROM episodes WHERE finished=1
             ORDER BY started DESC,rowid DESC LIMIT -1 OFFSET 100)",
            [],
        ))?;
        storage(tx.commit())
    }

    fn find(&self, id: Uuid, now: u64) -> Result<Session> {
        let body = storage(
            self.db
                .query_row(
                    "SELECT body FROM episodes WHERE id=?1 AND expires>?2",
                    params![id.to_string(), timestamp(now)?],
                    |row| row.get(0),
                )
                .optional(),
        )?;
        decode(body.ok_or(Fault::NotFound)?)
    }

    fn list(&self, now: u64) -> Result<Vec<Session>> {
        let mut query = storage(self.db.prepare(
            "SELECT body FROM episodes WHERE expires>?1 ORDER BY started DESC,rowid DESC",
        ))?;
        let rows = storage(query.query_map([timestamp(now)?], |row| row.get(0)))?;
        rows.map(|row| decode(storage(row)?)).collect()
    }

    fn delete(&mut self, id: Uuid) -> Result<()> {
        storage(
            self.db
                .execute("DELETE FROM episodes WHERE id=?1", [id.to_string()]),
        )?;
        Ok(())
    }

    fn purge(&mut self, now: u64) -> Result<usize> {
        storage(
            self.db
                .execute("DELETE FROM episodes WHERE expires<=?1", [timestamp(now)?]),
        )
    }
}
