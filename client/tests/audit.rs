use netdoctor::app::Desktop;
use netdoctor::domain::*;
use netdoctor::example::replay_e8;
use netdoctor::ports::{DecisionStore, EpisodeStore};
use netdoctor::repository::LocalDb;
use netdoctor::transport::Request;
use tempfile::tempdir;
use uuid::Uuid;

#[test]
fn same_decision_is_idempotent_until_recommendations_change() {
    let dir = tempdir().unwrap();
    let mut device = Desktop::portable(dir.path()).unwrap();
    let original = device.execute(Request::Replay).unwrap();
    let now = original["session"]["utc_ms"].as_u64().unwrap();
    let id: Uuid = serde_json::from_value(original["session"]["id"].clone()).unwrap();
    device.execute(Request::Open { id }).unwrap();
    let folder = dir.path().join("models");
    std::fs::create_dir(&folder).unwrap();
    let flag = folder.join("recommendations.off");
    std::fs::write(&flag, []).unwrap();
    device.execute(Request::Open { id }).unwrap();
    std::fs::remove_file(flag).unwrap();
    device.execute(Request::Open { id }).unwrap();
    drop(device);
    let mut db = LocalDb::open(&dir.path().join("history.sqlite")).unwrap();
    let trail = db.decisions(now + 1, None).unwrap();
    assert_eq!(trail.len(), 3);
    assert_eq!(trail[0].result, trail[2].result);
    assert_ne!(trail[0].result.first, trail[1].result.first);
    assert_eq!(trail[0].result.input_sha256, trail[1].result.input_sha256);
    assert!(db.decisions(now + LOCAL_TTL, None).unwrap().is_empty());
    assert_eq!(db.purge(now + LOCAL_TTL).unwrap(), 1);
    assert!(db.decisions(now, None).unwrap().is_empty());
}

#[test]
fn audit_stays_bounded_preserves_first_and_cascades() {
    let dir = tempdir().unwrap();
    let mut db = LocalDb::open(&dir.path().join("history")).unwrap();
    let sample = replay_e8(1).unwrap();
    let mut decision = Decision {
        session: sample.id,
        synthetic: true,
        input_sha256: "input".into(),
        client: "0.1.0".into(),
        schema: FEATURE_SCHEMA.into(),
        rules: RULESET.into(),
        model: None,
        first: diagnose(&WindowStats::from(&sample.intervals[0]), None),
        refined: None,
        predictions: vec![Prediction::Insufficient],
    };
    assert!(db.record(10, &decision).is_err());
    db.save(&sample).unwrap();
    for n in 1..=90 {
        decision.model = Some(format!("gb1-{n:016x}"));
        db.record(n, &decision).unwrap();
    }
    let history = db.decisions(100, None).unwrap();
    assert_eq!(history.len(), 64);
    assert_eq!(history.first().unwrap().evaluated_ms, 1);
    assert_eq!(history.last().unwrap().evaluated_ms, 90);
    assert_eq!(
        db.decisions(100, decision.model.as_deref()).unwrap().len(),
        1
    );
    db.delete(sample.id).unwrap();
    assert!(db.decisions(100, None).unwrap().is_empty());
    assert!(db.record(101, &decision).is_err());
}

#[test]
fn upgrading_profile_two_does_not_extend_old_records() {
    let dir = tempdir().unwrap();
    let file = dir.path().join("history");
    let sample = replay_e8(1).unwrap();
    let db = rusqlite::Connection::open(&file).unwrap();
    db.execute_batch(include_str!("../migrations/001_local.sql"))
        .unwrap();
    db.execute_batch(include_str!("../migrations/002_queue.sql"))
        .unwrap();
    db.execute(
        "INSERT INTO episodes VALUES(?1,1,100,1,?2)",
        rusqlite::params![
            sample.id.to_string(),
            serde_json::to_string(&sample).unwrap()
        ],
    )
    .unwrap();
    drop(db);
    let db = LocalDb::open(&file).unwrap();
    assert!(db.find(sample.id, 99).is_ok());
    assert!(db.find(sample.id, 100).is_err());
    assert!(db.decisions(99, None).unwrap().is_empty());
}
