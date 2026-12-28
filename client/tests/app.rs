use netdoctor::app::Desktop;
use netdoctor::domain::{Fault, Symptom};
use netdoctor::service::BeginSession;
use netdoctor::transport::Request;
use tempfile::tempdir;
use uuid::Uuid;

#[test]
fn replay_offline_restart_delete() {
    let dir = tempdir().unwrap();
    let mut device = Desktop::open(dir.path()).unwrap();
    let demo = device.execute(Request::Replay).unwrap();
    let id: Uuid = serde_json::from_value(demo["session"]["id"].clone()).unwrap();
    assert_eq!(demo["summary"]["refined"]["action"], "move_near");
    assert_eq!(demo["summary"]["intervals"][0]["alpha"]["missed"], 19);
    assert!(!demo["summary"].to_string().contains("samples"));
    assert!(!demo["summary"].to_string().contains("generation"));
    drop(device);
    let mut device = Desktop::open(dir.path()).unwrap();
    assert_eq!(device.execute(Request::Open { id }).unwrap(), demo);
    device.execute(Request::Delete { id }).unwrap();
    let mut fresh = Desktop::open(dir.path()).unwrap();
    assert!(matches!(
        fresh.execute(Request::Open { id }),
        Err(Fault::NotFound)
    ));
}

#[test]
fn pause_and_stop_do_not_collect() {
    let dir = tempdir().unwrap();
    let mut device = Desktop::open(dir.path()).unwrap();
    let settings = BeginSession {
        symptom: Symptom::Call,
        background: false,
        duration_secs: 180,
        budget_kb: 5000,
        radio: false,
        gateway: false,
    };
    assert_eq!(device.execute(Request::State).unwrap()["lab"], true);
    device.execute(Request::Begin { settings }).unwrap();
    assert!(device.execute(Request::Begin { settings }).is_err());
    device.tick();
    device.execute(Request::Mark).unwrap();
    let paused = device.execute(Request::Pause).unwrap();
    device.tick();
    assert_eq!(
        paused["active"]["session"],
        device.execute(Request::State).unwrap()["active"]["session"]
    );
    let state = device.execute(Request::Stop).unwrap();
    device.tick();
    assert_eq!(device.execute(Request::State).unwrap(), state);
    assert_eq!(device.execute(Request::History).unwrap()[0]["marks"], 1);
    assert!(device.execute(Request::Mark).is_err());
}

#[test]
fn recommendation_switch_leaves_evidence_not_advice() {
    let dir = tempdir().unwrap();
    let mut device = Desktop::open(dir.path()).unwrap();
    let demo = device.execute(Request::Replay).unwrap();
    let id: Uuid = serde_json::from_value(demo["session"]["id"].clone()).unwrap();
    std::fs::create_dir(dir.path().join("models")).unwrap();
    std::fs::write(dir.path().join("models/recommendations.off"), b"").unwrap();
    let safe = device.execute(Request::Open { id }).unwrap();
    assert!(safe["summary"]["refined"]["cause"].is_null());
    assert_eq!(safe["summary"]["refined"]["evidence"], "disabled");
    assert_eq!(safe["summary"]["intervals"], demo["summary"]["intervals"]);
}

#[test]
fn old_or_external_sessions_cannot_be_submitted_to_the_lab() {
    use netdoctor::example::replay_e8;
    use netdoctor::ports::EpisodeStore;
    use netdoctor::repository::LocalDb;
    use std::time::{SystemTime, UNIX_EPOCH};
    let root = tempdir().unwrap();
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_millis() as u64;
    let mut device = Desktop::open(root.path()).unwrap();
    let mut db = LocalDb::open(&root.path().join("history.sqlite")).unwrap();
    for controls in [None, Some("local"), Some("external")] {
        let mut fixture = replay_e8(now - 360_000).unwrap();
        fixture.synthetic = false;
        let id = fixture.id;
        let mut serialized = serde_json::to_value(fixture).unwrap();
        serialized.as_object_mut().unwrap().remove("controls");
        if let Some(value) = controls {
            serialized["controls"] = value.into();
        }
        let session = serde_json::from_value(serialized).unwrap();
        db.save(&session).unwrap();
        let data = device.execute(Request::Open { id }).unwrap();
        assert_eq!(data["summary"]["intervals"][0]["alpha"]["missed"], 19);
        if controls != Some("external") {
            assert!(data["summary"]["first"]["cause"].is_null());
            assert!(data["summary"]["refined"]["cause"].is_null());
        }
        let preview = device.execute(Request::Preview { id });
        if controls == Some("local") {
            assert!(preview.is_ok());
        } else {
            assert!(matches!(preview, Err(Fault::Recipient)));
        }
        assert_eq!(
            device
                .execute(Request::Transfers)
                .unwrap()
                .as_array()
                .unwrap()
                .len(),
            0
        );
    }
}

#[test]
fn timer_reuses_only_an_unchanged_live_session() {
    let dir = tempdir().unwrap();
    let mut device = Desktop::portable(dir.path()).unwrap();
    assert!(matches!(device.finished_session(), Err(Fault::NotFound)));
    let settings = BeginSession {
        symptom: Symptom::Call,
        background: true,
        duration_secs: 3600,
        budget_kb: 5000,
        radio: false,
        gateway: false,
    };
    let start = device.execute(Request::Begin { settings }).unwrap();
    let session = serde_json::from_value(start["active"]["session"]["id"].clone()).unwrap();
    let revision = |s: &serde_json::Value| serde_json::from_value(s["revision"].clone()).unwrap();
    let watch = |s: &serde_json::Value| Request::Watch {
        session,
        revision: revision(s),
    };
    assert_eq!(device.finished_session().unwrap(), None);
    assert!(device.execute(watch(&start)).unwrap()["elapsed_ms"].is_u64());
    device.tick();
    let measured = device.execute(watch(&start)).unwrap();
    assert_ne!(measured["revision"], start["revision"]);
    assert_eq!(
        measured["active"]["session"]["id"],
        start["active"]["session"]["id"]
    );
    let brief = device.execute(watch(&measured)).unwrap();
    assert_eq!(brief.as_object().unwrap().len(), 2);
    assert_eq!(brief["revision"], measured["revision"]);
    assert!(brief["elapsed_ms"].is_u64());
    assert!(brief.to_string().len() < 60);
    assert!(measured.to_string().len() > 10 * brief.to_string().len());
    let wrong = device
        .execute(Request::Watch {
            session: Uuid::nil(),
            revision: revision(&measured),
        })
        .unwrap();
    assert_eq!(wrong["active"]["session"], measured["active"]["session"]);
    let marked = device.execute(Request::Mark).unwrap();
    assert_ne!(marked["revision"], measured["revision"]);
    assert_eq!(
        device.execute(watch(&measured)).unwrap()["active"]["session"],
        marked["active"]["session"]
    );
    let paused = device.execute(Request::Pause).unwrap();
    assert_eq!(
        device.execute(watch(&marked)).unwrap()["active"]["paused"],
        true
    );
    assert_eq!(device.tick(), 1000);
    assert!(device.execute(watch(&paused)).unwrap()["elapsed_ms"].is_u64());
    let resumed = device.execute(Request::Resume).unwrap();
    assert_eq!(
        device.execute(watch(&paused)).unwrap()["active"]["paused"],
        false
    );
    let stopped = device.execute(Request::Stop).unwrap();
    assert_eq!(device.finished_session().unwrap(), Some(session));
    assert_eq!(device.execute(watch(&resumed)).unwrap(), stopped);
    assert!(stopped.get("active").unwrap().is_null());
    let next = device.execute(Request::Begin { settings }).unwrap();
    let stale = device.execute(watch(&next)).unwrap();
    assert_ne!(
        stale["active"]["session"]["id"],
        start["active"]["session"]["id"]
    );
    assert_eq!(stale["active"]["session"], next["active"]["session"]);
}
