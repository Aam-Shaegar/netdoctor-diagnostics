use super::Receipt;
use serde::{Deserialize, Serialize};
use uuid::Uuid;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DeliveryState {
    Queued,
    Linked,
    Unconfirmed,
    Rejected,
    Revoked,
    Erased,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Transfer {
    pub id: Uuid,
    pub session: Uuid,
    pub created_ms: u64,
    pub deadline_ms: u64,
    pub expires_ms: u64,
    pub next_ms: u64,
    pub attempts: u32,
    pub training: bool,
    pub state: DeliveryState,
    pub receipt: Option<Receipt>,
}

pub struct Parcel {
    pub details: Transfer,
    pub proof: Option<Vec<u8>>,
    pub payload: Option<Vec<u8>>,
}

impl Parcel {
    pub fn stop(&mut self, state: DeliveryState) {
        self.payload = None;
        self.details.state = state;
        if matches!(state, DeliveryState::Erased | DeliveryState::Rejected) {
            self.proof = None;
        }
    }

    pub fn confirm(&mut self, receipt: Receipt) {
        self.stop(if receipt.status == "revoked" {
            DeliveryState::Revoked
        } else {
            DeliveryState::Linked
        });
        self.details.expires_ms = receipt.expires_ms;
        self.details.receipt = Some(receipt);
    }
}
