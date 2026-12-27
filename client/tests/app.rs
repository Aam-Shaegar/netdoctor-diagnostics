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
