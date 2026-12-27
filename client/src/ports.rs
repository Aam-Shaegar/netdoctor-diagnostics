use crate::domain::{Decision, Parcel, RecordedDecision, Result, Session, Transfer};
use uuid::Uuid;

pub trait EpisodeStore {
    fn save(&mut self, session: &Session) -> Result<()>;
    fn find(&self, id: Uuid, now: u64) -> Result<Session>;
    fn list(&self, now: u64) -> Result<Vec<Session>>;
    fn delete(&mut self, id: Uuid) -> Result<()>;
    fn purge(&mut self, now: u64) -> Result<usize>;
}

pub trait DecisionStore {
    fn record(&mut self, now: u64, value: &Decision) -> Result<()>;
    fn decisions(&self, now: u64, model: Option<&str>) -> Result<Vec<RecordedDecision>>;
}

pub trait DeliveryStore {
    fn insert(&mut self, item: &Parcel) -> Result<()>;
    fn update(&mut self, item: &Parcel, previous: &Transfer) -> Result<()>;
    fn parcel(&self, id: Uuid) -> Result<Parcel>;
    fn transfers(&self) -> Result<Vec<Transfer>>;
    fn expire(&mut self, now: u64) -> Result<()>;
}

pub trait QueueSeal {
    fn issue_secret(&self) -> Result<String>;
    fn seal(&self, id: Uuid, value: &[u8]) -> Result<Vec<u8>>;
    fn open(&self, id: Uuid, value: &[u8]) -> Result<Vec<u8>>;
}
