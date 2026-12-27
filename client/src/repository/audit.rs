use super::{LocalDb, storage, timestamp};
use crate::domain::{Decision, Fault, RecordedDecision, Result};
use crate::ports::DecisionStore;
use rusqlite::params;

impl DecisionStore for LocalDb {
    fn record(&mut self, now: u64, value: &Decision) -> Result<()> {
        let payload = serde_json::to_string(value).map_err(|_| Fault::Storage)?;
        let key = value.session.to_string();
        let tx = storage(self.db.transaction())?;
        let valid: bool = storage(tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM episodes WHERE id=?1 AND finished=1 AND expires>?2)",
            params![key, timestamp(now)?],
            |r| r.get(0),
        ))?;
        if !valid {
            return Err(Fault::NotFound);
        }
        storage(tx.execute(
            "INSERT INTO decisions(session,evaluated,snapshot)
             SELECT ?1,?2,?3 WHERE ?3 IS NOT
             (SELECT snapshot FROM decisions WHERE session=?1 ORDER BY id DESC LIMIT 1)",
            params![key, timestamp(now)?, payload],
        ))?;
        if tx.changes() > 0 {
            storage(tx.execute(
                "DELETE FROM decisions WHERE id IN
             (SELECT id FROM decisions WHERE session=?1 ORDER BY id DESC LIMIT -1 OFFSET 63)
             AND id<>(SELECT min(id) FROM decisions WHERE session=?1)",
                [key],
            ))?;
        }
        storage(tx.commit())
    }

    fn decisions(&self, now: u64, model: Option<&str>) -> Result<Vec<RecordedDecision>> {
        let mut query = storage(self.db.prepare(
            "SELECT d.evaluated,d.snapshot FROM decisions d JOIN episodes e ON d.session=e.id
             WHERE e.expires>?1 AND (?2 IS NULL OR json_extract(d.snapshot,'$.model')=?2)
             ORDER BY d.id",
        ))?;
        let rows = storage(query.query_map(params![timestamp(now)?, model], |r| {
            Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?))
        }))?;
        rows.map(|row| {
            let (evaluated_ms, body) = storage(row)?;
            let evaluated_ms = u64::try_from(evaluated_ms).map_err(|_| Fault::Storage)?;
            let result = serde_json::from_str(&body).map_err(|_| Fault::Storage)?;
            Ok(RecordedDecision {
                evaluated_ms,
                result,
            })
        })
        .collect()
    }
}
