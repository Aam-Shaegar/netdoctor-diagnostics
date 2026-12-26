use super::{LocalDb, storage, timestamp};
use crate::domain::{Fault, Parcel, Result, Transfer};
use crate::ports::DeliveryStore;
use rusqlite::{OptionalExtension, params};
use uuid::Uuid;

fn encode(transfer: &Transfer) -> Result<String> {
    serde_json::to_string(transfer).map_err(|_| Fault::Storage)
}

fn decode(value: String) -> Result<Transfer> {
    serde_json::from_str(&value).map_err(|_| Fault::Storage)
}

impl DeliveryStore for LocalDb {
    fn insert(&mut self, item: &Parcel) -> Result<()> {
        let n = storage(self.db.execute(
            "INSERT INTO deliveries(id,details,proof,payload) SELECT ?1,?2,?3,?4 WHERE
            (SELECT count(*) FROM deliveries WHERE state='queued')<5 AND
            (SELECT count(*) FROM deliveries)<100 ON CONFLICT DO NOTHING",
            params![
                item.details.id.to_string(),
                encode(&item.details)?,
                item.proof,
                item.payload
            ],
        ))?;
        if n != 1 {
            return Err(Fault::Queue);
        }
        Ok(())
    }

    fn update(&mut self, item: &Parcel, previous: &Transfer) -> Result<()> {
        let n = storage(self.db.execute(
            "UPDATE deliveries SET details=?2,proof=?3,payload=?4 WHERE id=?1 AND details=?5",
            params![
                item.details.id.to_string(),
                encode(&item.details)?,
                item.proof,
                item.payload,
                encode(previous)?
            ],
        ))?;
        if n != 1 {
            return Err(Fault::NotFound);
        }
        Ok(())
    }

    fn parcel(&self, id: Uuid) -> Result<Parcel> {
        let row = storage(
            self.db
                .query_row(
                    "SELECT details,proof,payload FROM deliveries WHERE id=?1",
                    [id.to_string()],
                    |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
                )
                .optional(),
        )?
        .ok_or(Fault::NotFound)?;
        Ok(Parcel {
            details: decode(row.0)?,
            proof: row.1,
            payload: row.2,
        })
    }

    fn transfers(&self) -> Result<Vec<Transfer>> {
        let mut query = storage(
            self.db
                .prepare("SELECT details FROM deliveries ORDER BY rowid DESC"),
        )?;
        let rows = storage(query.query_map([], |r| r.get(0)))?;
        rows.map(|row| decode(storage(row)?)).collect()
    }

    fn expire(&mut self, now: u64) -> Result<()> {
        let now = timestamp(now)?;
        let tx = storage(self.db.transaction())?;
        storage(tx.execute("DELETE FROM deliveries WHERE expires<=?1", [now]))?;
        storage(tx.execute("UPDATE deliveries SET details=json_set(details,'$.state','unconfirmed'),payload=NULL WHERE state='queued' AND (json_extract(details,'$.deadline_ms')<=?1 OR json_extract(details,'$.created_ms')>?1)",[now]))?;
        storage(tx.commit())
    }
}
