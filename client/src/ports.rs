use crate::domain::{Result, Session};
use uuid::Uuid;

pub trait EpisodeStore {
    fn save(&mut self, session: &Session) -> Result<()>;
    fn find(&self, id: Uuid, now: u64) -> Result<Session>;
    fn list(&self, now: u64) -> Result<Vec<Session>>;
    fn delete(&mut self, id: Uuid) -> Result<()>;
    fn purge(&mut self, now: u64) -> Result<usize>;
}
