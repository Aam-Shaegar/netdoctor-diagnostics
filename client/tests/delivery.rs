use netdoctor::adapters::seal::LocalKey;
use netdoctor::domain::*;
use netdoctor::example::replay_e8;
use netdoctor::ports::{DeliveryStore, EpisodeStore, QueueSeal};
use netdoctor::repository::LocalDb;
use netdoctor::service::*;
use std::cell::{Cell, RefCell};
use tempfile::tempdir;
use uuid::Uuid;

#[derive(Default)]
struct Interrupt {
    online: Cell<bool>,
    changed: Cell<bool>,
    replacement: RefCell<Option<Receipt>>,
    operations: RefCell<Vec<Vec<u8>>>,
}

impl ReportSender for Interrupt {
    fn origin(&self) -> &str {
        if self.changed.get() {
            "https://other.example.org/"
        } else {
            "https://service.example.org/"
        }
    }

    fn send(&self, body: &Envelope) -> Result<Receipt> {
        self.operations
            .borrow_mut()
            .push(serde_json::to_vec(body).unwrap());
        self.locate(body.key, &body.revoke_key)
    }
    fn locate(&self, id: Uuid, _: &str) -> Result<Receipt> {
        if let Some(value) = self.replacement.borrow().clone() {
            Ok(value)
        } else if self.online.get() {
            Ok(Receipt {
                id,
                status: "linked".into(),
                expires_ms: 14 * LOCAL_TTL,
            })
        } else {
            Err(Fault::Unavailable)
        }
    }
    fn abort(&self, _: Uuid, _: &str) -> Result<()> {
        if self.online.get() {
            Ok(())
        } else {
            Err(Fault::Unavailable)
        }
    }
    fn revoke(&self, id: Uuid, key: &str, _: bool) -> Result<()> {
        self.abort(id, key)
    }
}

fn sample(db: &mut LocalDb) -> Summary {
    let mut session = replay_e8(100).unwrap();
    session.synthetic = false;
    db.save(&session).unwrap();
    ExplainEpisode {
        predictor: None,
        utc_ms: 100,
        recommendations: true,
    }
    .run(&session)
    .unwrap()
    .summary
}

fn code() -> String {
    "N".repeat(12)
}

#[test]
fn nd07_expiry_offline_and_new_consent() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("history");
    let key = LocalKey::PrivateFile(dir.path().join("key"));
    let sender = Interrupt::default();
    let mut db = LocalDb::open(&path).unwrap();
    let summary = sample(&mut db);
    let mut queue = Delivery {
        store: &mut db,
        seal: &key,
        sender: &sender,
        now: 100,
    };
    assert!(matches!(
        queue.enqueue(summary.clone(), code(), false, true),
        Err(Fault::Consent)
    ));
    assert!(sender.operations.borrow().is_empty());
    let t = queue.enqueue(summary.clone(), code(), true, false).unwrap();
    assert_eq!(t.state, DeliveryState::Queued);
    assert!(matches!(
        queue.enqueue(summary.clone(), code(), true, true),
        Err(Fault::Queue)
    ));
    drop(db);
    let raw = std::fs::read(&path).unwrap();
    assert!(!raw.windows(12).any(|s| s == code().as_bytes()));
    let mut db = LocalDb::open(&path).unwrap();
    sender.online.set(true);
    let mut queue = Delivery {
        store: &mut db,
        seal: &key,
        sender: &sender,
        now: 660_100,
    };
    assert!(queue.resume().unwrap().is_none());
    assert_eq!(sender.operations.borrow().len(), 1);
    let old = db.parcel(t.id).unwrap();
    assert!(old.payload.is_none() && old.proof.is_some());
    assert_eq!(old.details.state, DeliveryState::Unconfirmed);
    assert!(db.find(summary.session, 660_100).is_ok());
    let mut queue = Delivery {
        store: &mut db,
        seal: &key,
        sender: &sender,
        now: 660_100,
    };
    let fresh = queue.enqueue(summary, "Z".repeat(12), true, false).unwrap();
    assert_eq!(fresh.state, DeliveryState::Linked);
    assert_ne!(fresh.id, t.id);
}

#[test]
fn changing_recipient_blocks_retries_lookups_and_withdrawals() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("history");
    let key = LocalKey::PrivateFile(dir.path().join("key"));
    let sender = Interrupt::default();
    let mut db = LocalDb::open(&path).unwrap();
    let a = sample(&mut db);
    let b = sample(&mut db);
    let mut queue = Delivery {
        store: &mut db,
        seal: &key,
        sender: &sender,
        now: 100,
    };
    sender.online.set(true);
    let confirmed = queue.enqueue(a, code(), true, false).unwrap();
    sender.online.set(false);
    let pending = queue.enqueue(b, code(), true, false).unwrap();
    drop(db);
    let disk = std::fs::read(&path).unwrap();
    assert!(
        !disk
            .windows(sender.origin().len())
            .any(|s| s == sender.origin().as_bytes())
    );
    let mut db = LocalDb::open(&path).unwrap();
    sender.changed.set(true);
    sender.online.set(true);
    let mut next = Delivery {
        store: &mut db,
        seal: &key,
        sender: &sender,
        now: 5101,
    };
    assert!(matches!(next.resume(), Err(Fault::Recipient)));
    assert_eq!(sender.operations.borrow().len(), 2);
    assert!(matches!(next.locate(pending.id), Err(Fault::Recipient)));
    assert!(matches!(
        next.withdraw(pending.id, true),
        Err(Fault::Recipient)
    ));
    assert!(matches!(
        next.withdraw(confirmed.id, false),
        Err(Fault::Recipient)
    ));
    assert!(matches!(
        next.withdraw(confirmed.id, true),
        Err(Fault::Recipient)
    ));
    assert!(next.resume().unwrap().is_none());
    sender.changed.set(false);
    assert_eq!(
        next.locate(pending.id).unwrap().state,
        DeliveryState::Linked
    );
    assert_eq!(
        next.withdraw(confirmed.id, true).unwrap().state,
        DeliveryState::Erased
    );
}

#[test]
fn nd08_restart_replays_identical_body_and_erases() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("history");
    let key = LocalKey::PrivateFile(dir.path().join("key"));
    let sender = Interrupt::default();
    let mut db = LocalDb::open(&path).unwrap();
    let summary = sample(&mut db);
    let mut queue = Delivery {
        store: &mut db,
        seal: &key,
        sender: &sender,
        now: 100,
    };
    let t = queue.enqueue(summary, code(), true, false).unwrap();
    drop(db);
    let mut db = LocalDb::open(&path).unwrap();
    let mut queue = Delivery {
        store: &mut db,
        seal: &key,
        sender: &sender,
        now: 5099,
    };
    assert!(queue.resume().unwrap().is_none());
    queue.now = 5100;
    sender.online.set(true);
    let linked = queue.resume().unwrap().unwrap();
    assert!(!linked.training);
    assert_eq!(linked.state, DeliveryState::Linked);
    assert_eq!(linked.attempts, 2);
    assert_eq!(sender.operations.borrow()[0], sender.operations.borrow()[1]);
    let revoked = queue.withdraw(t.id, false).unwrap();
    assert_eq!(revoked.state, DeliveryState::Revoked);
    assert_eq!(
        queue.withdraw(t.id, true).unwrap().state,
        DeliveryState::Erased
    );
    let stored = db.parcel(t.id).unwrap();
    assert!(stored.proof.is_none() && stored.payload.is_none());
    db.expire(LOCAL_TTL + 5100).unwrap();
    assert!(db.transfers().unwrap().is_empty());
}

#[test]
fn cancellation_and_history_delete_stop_delivery() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("history");
    let key = LocalKey::PrivateFile(dir.path().join("key"));
    let sender = Interrupt::default();
    let mut db = LocalDb::open(&path).unwrap();
    for delete in [false, true] {
        sender.online.set(false);
        let summary = sample(&mut db);
        let mut queue = Delivery {
            store: &mut db,
            seal: &key,
            sender: &sender,
            now: 100,
        };
        let t = queue.enqueue(summary, code(), true, true).unwrap();
        if delete {
            db.delete(t.session).unwrap();
        } else {
            assert!(matches!(queue.withdraw(t.id, true), Err(Fault::Remote)));
        }
        assert!(db.parcel(t.id).unwrap().payload.is_none());
        sender.online.set(true);
        let mut queue = Delivery {
            store: &mut db,
            seal: &key,
            sender: &sender,
            now: 12_000,
        };
        assert!(queue.resume().unwrap().is_none());
        assert_eq!(
            queue.withdraw(t.id, true).unwrap().state,
            DeliveryState::Erased
        );
    }
    assert_eq!(sender.operations.borrow().len(), 2);
}

#[test]
fn legacy_queue_without_recipient_cannot_leave_the_device() {
    let dir = tempdir().unwrap();
    let mut db = LocalDb::open(&dir.path().join("history")).unwrap();
    let key = LocalKey::PrivateFile(dir.path().join("key"));
    let sender = Interrupt::default();
    let summary = sample(&mut db);
    let initial = Delivery {
        store: &mut db,
        seal: &key,
        sender: &sender,
        now: 100,
    }
    .enqueue(summary, code(), true, false)
    .unwrap();
    let mut old = db.parcel(initial.id).unwrap();
    let body = sender.operations.borrow()[0].clone();
    let message: Envelope = serde_json::from_slice(&body).unwrap();
    old.proof = Some(key.seal(initial.id, message.revoke_key.as_bytes()).unwrap());
    old.payload = Some(key.seal(initial.id, &body).unwrap());
    db.update(&old, &initial).unwrap();
    sender.online.set(true);
    let mut queue = Delivery {
        store: &mut db,
        seal: &key,
        sender: &sender,
        now: 5100,
    };
    assert!(matches!(queue.resume(), Err(Fault::Recipient)));
    assert!(matches!(queue.locate(initial.id), Err(Fault::Recipient)));
    assert!(matches!(
        queue.withdraw(initial.id, true),
        Err(Fault::Recipient)
    ));
    assert_eq!(sender.operations.borrow().len(), 1);
    let remaining = db.parcel(initial.id).unwrap();
    assert!(remaining.payload.is_none() && remaining.proof.is_some());
    assert_eq!(remaining.details.state, DeliveryState::Unconfirmed);
}

#[test]
fn invalid_receipts_cannot_extend_access_or_confirm_a_transfer() {
    let dir = tempdir().unwrap();
    let mut db = LocalDb::open(&dir.path().join("history")).unwrap();
    let key = LocalKey::PrivateFile(dir.path().join("key"));
    let sender = Interrupt::default();
    let id = Uuid::new_v4();
    for (response_id, expires_ms, status, expected) in [
        (id, 100, "linked", DeliveryState::Queued),
        (id, 15 * LOCAL_TTL, "linked", DeliveryState::Queued),
        (Uuid::nil(), LOCAL_TTL, "linked", DeliveryState::Queued),
        (id, LOCAL_TTL, "unknown", DeliveryState::Queued),
        (
            id,
            14 * LOCAL_TTL + 100 + CODE_LIFETIME,
            "revoked",
            DeliveryState::Revoked,
        ),
    ] {
        let summary = sample(&mut db);
        sender.replacement.replace(Some(Receipt {
            id: response_id,
            expires_ms,
            status: status.to_owned(),
        }));
        let outcome = Delivery {
            store: &mut db,
            seal: &key,
            sender: &sender,
            now: 100,
        }
        .enqueue(summary, code(), true, false)
        .unwrap();
        assert_eq!(outcome.state, expected);
        assert_eq!(
            outcome.receipt.is_some(),
            expected == DeliveryState::Revoked
        );
    }
}

#[test]
fn queue_migration_bound_and_key_integrity() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("history");
    let legacy = rusqlite::Connection::open(&path).unwrap();
    legacy
        .execute_batch(include_str!("../migrations/001_local.sql"))
        .unwrap();
    let example = replay_e8(1).unwrap();
    legacy
        .execute(
            "INSERT INTO episodes VALUES(?1,1,?2,1,?3)",
            rusqlite::params![
                example.id.to_string(),
                i64::try_from(LOCAL_TTL + 1).unwrap(),
                serde_json::to_string(&example).unwrap()
            ],
        )
        .unwrap();
    drop(legacy);
    let mut db = LocalDb::open(&path).unwrap();
    assert!(db.find(example.id, 2).unwrap().synthetic);
    let key = LocalKey::PrivateFile(dir.path().join("key"));
    let sender = Interrupt::default();
    for i in 0..6 {
        let summary = sample(&mut db);
        let result = Delivery {
            store: &mut db,
            seal: &key,
            sender: &sender,
            now: 100,
        }
        .enqueue(summary, code(), true, false);
        assert_eq!(result.is_ok(), i < 5);
    }
    assert_eq!(db.transfers().unwrap().len(), 5);
    let item = db.parcel(db.transfers().unwrap()[0].id).unwrap();
    let raw = item.proof.unwrap();
    assert!(key.open(Uuid::new_v4(), &raw).is_err());
    assert!(key.open(item.details.id, &raw[..raw.len() - 1]).is_err());
    key.forget().unwrap();
    assert!(key.open(item.details.id, &raw).is_err());
}

#[test]
fn legacy_report_omits_the_absent_rules_field_on_resend() {
    let dir = tempdir().unwrap();
    let mut db = LocalDb::open(&dir.path().join("history")).unwrap();
    let mut original = serde_json::to_value(sample(&mut db)).unwrap();
    assert_eq!(original["rules"], RULESET);
    original.as_object_mut().unwrap().remove("rules");
    let previous: Summary = serde_json::from_value(original.clone()).unwrap();
    assert!(previous.rules.is_none());
    assert_eq!(serde_json::to_value(previous).unwrap(), original);
}
