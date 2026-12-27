use netdoctor::domain::*;
use netdoctor::example::replay_e8;
use netdoctor::repository::LocalDb;
use netdoctor::service::EpisodeStore;
use tempfile::tempdir;

#[test]
fn migrate_expire_delete_and_reopen() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("history");
    let mut db = LocalDb::open(&path).unwrap();
    assert!(matches!(db.list(u64::MAX), Err(Fault::Invalid)));
    let item = replay_e8(1).unwrap();
    db.save(&item).unwrap();
    assert!(db.save(&item).is_err());
    assert_eq!(db.find(item.id, LOCAL_TTL).unwrap().intervals.len(), 2);
    assert!(db.find(item.id, 1 + LOCAL_TTL).is_err());
    assert_eq!(db.purge(1 + LOCAL_TTL).unwrap(), 1);
    let next = replay_e8(500).unwrap();
    db.save(&next).unwrap();
    db.delete(next.id).unwrap();
    drop(db);
    let mut db = LocalDb::open(&path).unwrap();
    assert_eq!(db.recover(501).unwrap(), 0);
    assert!(db.list(501).unwrap().is_empty());
}

#[test]
fn interrupted_session_ends_at_last_real_sample() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("history");
    let mut item = replay_e8(0).unwrap();
    item.finished = false;
    item.intervals.last_mut().unwrap().end_ms = None;
    LocalDb::open(&path).unwrap().save(&item).unwrap();
    let mut db = LocalDb::open(&path).unwrap();
    assert_eq!(db.recover(HOUR).unwrap(), 1);
    let restored = db.find(item.id, HOUR).unwrap();
    assert!(restored.finished);
    assert_eq!(restored.intervals[1].end_ms, Some(359_000));
    assert_eq!(db.recover(HOUR).unwrap(), 0);
}

#[test]
fn refuse_future_schema() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("history");
    let db = rusqlite::Connection::open(&path).unwrap();
    db.execute_batch("PRAGMA user_version=999").unwrap();
    assert!(LocalDb::open(&path).is_err());
}

#[test]
fn full_day_keeps_the_final_report_for_one_day_after_capture() {
    let dir = tempdir().unwrap();
    let mut db = LocalDb::open(&dir.path().join("history")).unwrap();
    let mut item = replay_e8(1).unwrap();
    item.synthetic = false;
    item.finished = false;
    item.intervals.last_mut().unwrap().end_ms = None;
    db.save(&item).unwrap();
    item.finish(LOCAL_TTL).unwrap();
    db.save(&item).unwrap();
    assert!(db.find(item.id, 1 + LOCAL_TTL).is_ok());
    assert!(db.find(item.id, 2 * LOCAL_TTL).is_ok());
    assert_eq!(db.purge(2 * LOCAL_TTL + 1).unwrap(), 1);
    assert!(db.find(item.id, 2 * LOCAL_TTL + 1).is_err());
}
