use crate::domain::*;
use serde::{Deserialize, Serialize};
use uuid::Uuid;

pub const CODE_LIFETIME: u64 = 600 * SECOND;

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Envelope {
    pub key: Uuid,
    pub code: String,
    pub permission: Permission,
    pub summary: Summary,
    pub revoke_key: String,
}

pub trait ReportSender {
    fn origin(&self) -> &str;
    fn lifetime(&self) -> u64 {
        CODE_LIFETIME
    }
    fn send(&self, envelope: &Envelope) -> Result<Receipt>;
    fn locate(&self, operation: Uuid, key: &str) -> Result<Receipt>;
    fn abort(&self, operation: Uuid, key: &str) -> Result<()>;
    fn revoke(&self, receipt: Uuid, revoke_key: &str, erase: bool) -> Result<()>;
}

pub struct ShareReport<'a> {
    pub sender: &'a dyn ReportSender,
    pub utc_ms: u64,
}

impl ShareReport<'_> {
    pub fn run(&self, envelope: &Envelope) -> Result<Receipt> {
        self.validate(envelope)?;
        self.sender.send(envelope)
    }

    pub fn validate(&self, envelope: &Envelope) -> Result<()> {
        if !envelope.permission.support {
            return Err(Fault::Consent);
        }
        if envelope.permission.expires_ms <= self.utc_ms
            || envelope.permission.expires_ms > self.utc_ms.saturating_add(CODE_LIFETIME)
            || envelope.code.len() != 12
            || !envelope
                .code
                .bytes()
                .all(|x| b"23456789ABCDEFGHJKLMNPQRSTUVWXYZ".contains(&x))
        {
            return Err(Fault::Grant);
        }
        if envelope.summary.schema != FEATURE_SCHEMA || envelope.summary.intervals.is_empty() {
            return Err(Fault::Invalid);
        }
        Ok(())
    }
}
