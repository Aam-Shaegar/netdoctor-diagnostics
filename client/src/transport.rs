use crate::domain::Change;
use crate::service::BeginSession;
use serde::Deserialize;
use uuid::Uuid;

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
pub enum Request {
    State,
    Watch {
        session: Uuid,
        revision: u32,
    },
    History,
    Companies,
    CompanyProfile,
    InspectCompany {
        address: String,
    },
    ConnectCompany {
        proposal: Uuid,
    },
    SelectCompany {
        id: Option<String>,
    },
    ForgetCompany {
        id: String,
    },
    Begin {
        settings: BeginSession,
    },
    Replay,
    Mark,
    Pause,
    Resume,
    Stop,
    AuthorizeLoad,
    Compare {
        change: Change,
    },
    Open {
        id: Uuid,
    },
    Delete {
        id: Uuid,
    },
    Preview {
        id: Uuid,
    },
    Share {
        preview: Uuid,
        code: String,
        support: bool,
        training: bool,
    },
    Transfers,
    Locate {
        id: Uuid,
    },
    Withdraw {
        id: Uuid,
        erase: bool,
    },
}
