use crate::domain::Change;
use crate::service::BeginSession;
use serde::Deserialize;
use uuid::Uuid;

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
pub enum Request {
    State,
    History,
    Begin { settings: BeginSession },
    Replay,
    Mark,
    Pause,
    Resume,
    Stop,
    AuthorizeLoad,
    Compare { change: Change },
    Open { id: Uuid },
    Delete { id: Uuid },
}
