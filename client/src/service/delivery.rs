use super::{CODE_LIFETIME, Envelope, ReportSender, ShareReport};
use crate::domain::*;
use crate::ports::{DeliveryStore, QueueSeal};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use uuid::Uuid;
use zeroize::Zeroizing;

const RECEIPT_LIMIT: u64 = 14 * LOCAL_TTL;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Addressed<T> {
    recipient: String,
    value: T,
}

pub struct Delivery<'a> {
    pub store: &'a mut dyn DeliveryStore,
    pub seal: &'a dyn QueueSeal,
    pub sender: &'a dyn ReportSender,
    pub now: u64,
}

impl Delivery<'_> {
    fn protect<T: Serialize>(&self, id: Uuid, value: &T) -> Result<Vec<u8>> {
        let local = Addressed {
            recipient: self.sender.origin().to_owned(),
            value,
        };
        let raw = Zeroizing::new(serde_json::to_vec(&local).map_err(|_| Fault::Invalid)?);
        self.seal.seal(id, &raw)
    }

    fn read<T: DeserializeOwned>(&self, id: Uuid, data: &[u8]) -> Result<T> {
        let bytes = Zeroizing::new(self.seal.open(id, data)?);
        let local: Addressed<T> = serde_json::from_slice(&bytes).map_err(|_| Fault::Recipient)?;
        if local.recipient != self.sender.origin() {
            return Err(Fault::Recipient);
        }
        Ok(local.value)
    }

    fn accepts(&self, receipt: &Receipt, previous: &Transfer) -> bool {
        matches!(receipt.status.as_str(), "linked" | "revoked")
            && !receipt.id.is_nil()
            && receipt.expires_ms > self.now
            && receipt.expires_ms <= previous.deadline_ms.saturating_add(RECEIPT_LIMIT)
    }

    pub fn enqueue(
        &mut self,
        summary: Summary,
        code: String,
        support: bool,
        training: bool,
    ) -> Result<Transfer> {
        if !support {
            return Err(Fault::Consent);
        }
        self.store.expire(self.now)?;
        let key = Uuid::new_v4();
        let deadline = self
            .now
            .checked_add(self.sender.lifetime().min(CODE_LIFETIME))
            .ok_or(Fault::Invalid)?;
        let envelope = Envelope {
            key,
            code,
            permission: Permission {
                support,
                training,
                expires_ms: deadline,
            },
            summary,
            revoke_key: self.seal.issue_secret()?,
        };
        ShareReport {
            sender: self.sender,
            utc_ms: self.now,
        }
        .validate(&envelope)?;
        let raw = Zeroizing::new(serde_json::to_vec(&envelope).map_err(|_| Fault::Invalid)?);
        if raw.len() > 131_072 {
            return Err(Fault::Invalid);
        }
        let item = Parcel {
            details: Transfer {
                id: key,
                session: envelope.summary.session,
                created_ms: self.now,
                deadline_ms: deadline,
                expires_ms: deadline.saturating_add(RECEIPT_LIMIT),
                next_ms: self.now,
                attempts: 0,
                training,
                state: DeliveryState::Queued,
                receipt: None,
            },
            proof: Some(self.protect(key, &envelope.revoke_key)?),
            payload: Some(self.protect(key, &envelope)?),
        };
        self.store.insert(&item)?;
        self.send(item)
    }

    fn send(&mut self, mut item: Parcel) -> Result<Transfer> {
        let previous = item.details.clone();
        let id = previous.id;
        if previous.state != DeliveryState::Queued
            || self.now < previous.created_ms
            || self.now >= previous.deadline_ms
        {
            return Err(Fault::Grant);
        }
        let body: Envelope = match self.read(id, item.payload.as_deref().ok_or(Fault::Storage)?) {
            Err(Fault::Recipient) => {
                item.stop(DeliveryState::Unconfirmed);
                self.store.update(&item, &previous)?;
                return Err(Fault::Recipient);
            }
            result => result?,
        };
        if body.key != id
            || body.summary.session != previous.session
            || body.permission.expires_ms != previous.deadline_ms
            || body.permission.training != previous.training
        {
            return Err(Fault::Storage);
        }
        item.details.attempts += 1;
        match (ShareReport {
            sender: self.sender,
            utc_ms: self.now,
        })
        .run(&body)
        {
            Ok(receipt) if self.accepts(&receipt, &previous) => item.confirm(receipt),
            Err(Fault::Grant | Fault::Consent | Fault::Invalid) => {
                item.stop(DeliveryState::Rejected);
                item.details.expires_ms = self.now + LOCAL_TTL;
            }
            Err(Fault::Recipient) => {
                item.stop(DeliveryState::Unconfirmed);
                self.store.update(&item, &previous)?;
                return Err(Fault::Recipient);
            }
            Err(Fault::Unavailable) | Ok(_) => {
                let wait = 5 * SECOND * (1u64 << previous.attempts.min(4));
                item.details.next_ms = self.now.saturating_add(wait).min(previous.deadline_ms);
            }
            Err(error) => return Err(error),
        }
        self.store.update(&item, &previous)?;
        Ok(item.details)
    }

    pub fn resume(&mut self) -> Result<Option<Transfer>> {
        self.store.expire(self.now)?;
        let Some(next) = self
            .store
            .transfers()?
            .into_iter()
            .filter(|x| x.state == DeliveryState::Queued && x.next_ms <= self.now)
            .min_by_key(|x| x.next_ms)
        else {
            return Ok(None);
        };
        let item = self.store.parcel(next.id)?;
        self.send(item).map(Some)
    }

    fn proof(&self, item: &Parcel) -> Result<Zeroizing<String>> {
        let key: String = self.read(
            item.details.id,
            item.proof.as_deref().ok_or(Fault::NotFound)?,
        )?;
        if key.len() != 64 || !key.bytes().all(|c| c.is_ascii_hexdigit()) {
            return Err(Fault::Key);
        }
        Ok(Zeroizing::new(key))
    }

    pub fn locate(&mut self, id: Uuid) -> Result<Transfer> {
        let mut item = self.store.parcel(id)?;
        let previous = item.details.clone();
        if self.now >= previous.expires_ms || previous.state != DeliveryState::Unconfirmed {
            return Err(Fault::Invalid);
        }
        let key = self.proof(&item)?;
        match self.sender.locate(id, &key) {
            Ok(receipt) if self.accepts(&receipt, &previous) => item.confirm(receipt),
            Err(Fault::NotFound) if previous.deadline_ms <= self.now => {
                item.stop(DeliveryState::Rejected);
                item.details.expires_ms = self.now + LOCAL_TTL;
            }
            Err(_) | Ok(_) => return Err(Fault::Remote),
        }
        self.store.update(&item, &previous)?;
        Ok(item.details)
    }

    pub fn withdraw(&mut self, id: Uuid, erase: bool) -> Result<Transfer> {
        let mut item = self.store.parcel(id)?;
        if self.now >= item.details.expires_ms {
            return Err(Fault::NotFound);
        }
        if item.details.state == DeliveryState::Queued {
            let previous = item.details.clone();
            item.stop(DeliveryState::Unconfirmed);
            self.store.update(&item, &previous)?;
        }
        let key = self.proof(&item)?;
        let previous = item.details.clone();
        match &previous.receipt {
            Some(receipt) => self.sender.revoke(receipt.id, &key, erase),
            None if erase => self.sender.abort(id, &key),
            None => return Err(Fault::Invalid),
        }
        .map_err(|_| Fault::Remote)?;
        item.stop(if erase {
            DeliveryState::Erased
        } else {
            DeliveryState::Revoked
        });
        if let Some(receipt) = &mut item.details.receipt {
            receipt.status = if erase { "erased" } else { "revoked" }.to_owned();
        }
        if erase {
            item.details.expires_ms = self.now + LOCAL_TTL;
        }
        self.store.update(&item, &previous)?;
        Ok(item.details)
    }
}
