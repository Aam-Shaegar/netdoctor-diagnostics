use ed25519_dalek::{Signer, SigningKey};
use netdoctor::adapters::distribution::{Distribution, UpdateError};
use netdoctor::adapters::profile::Profile;
use netdoctor::adapters::seal::LocalKey;
use netdoctor::app::Desktop;
use netdoctor::domain::Fault;
use serde_json::json;
use sha2::{Digest, Sha256};
use std::fs;
use std::path::Path;
use tempfile::{TempDir, tempdir};
use uuid::Uuid;

struct Lab {
    key: SigningKey,
    public: String,
    root: TempDir,
}

impl Lab {
    fn new() -> Self {
        let key = SigningKey::from_bytes(&Sha256::digest(Uuid::new_v4().as_bytes()).into());
        Self {
            public: hex::encode(key.verifying_key().as_bytes()),
            key,
            root: tempdir().unwrap(),
        }
    }

    fn package(&self, revision: u32, percent: u8) -> TempDir {
        let work = tempdir().unwrap();
        let data = format!("version {revision}");
        fs::create_dir(work.path().join("payload")).unwrap();
        fs::write(work.path().join("payload/client"), &data).unwrap();
        self.sign(
            work.path(),
            serde_json::json!({
                "schema":"application.v1", "target":"lab","channel":"test","revision":revision,
                "percent":percent,"version":"0.1.0","profile_schema":netdoctor::domain::PROFILE_SCHEMA,
                "files":{"payload/client":hex::encode(Sha256::digest(data.as_bytes()))}
            }),
        );
        work
    }

    fn sign(&self, path: &Path, content: serde_json::Value) {
        let raw = serde_json::to_vec(&content).unwrap();
        fs::write(path.join("manifest.sig"), self.key.sign(&raw).to_bytes()).unwrap();
        fs::write(path.join("manifest.json"), raw).unwrap();
    }
    fn distribution(&self) -> Distribution<'_> {
        Distribution {
            root: self.root.path(),
            target: "lab",
            public: &self.public,
            executable: "payload/client",
            probe: |path| Ok(path.is_file()),
        }
    }
}

#[test]
fn nd10_controlled_uninstall_and_unsuccessful_launch() {
    let lab = Lab::new();
    let mut manager = lab.distribution();
    manager.install(lab.package(1, 100).path(), true).unwrap();
    manager.probe = |_| Ok(false);
    assert!(matches!(
        manager.install(lab.package(2, 100).path(), true),
        Err(UpdateError::Invalid)
    ));
    assert_eq!(manager.active().unwrap().0.revision, 1);
    fs::write(manager.root.join("unrelated"), b"keep").unwrap();
    manager.uninstall().unwrap();
    assert!(manager.active().is_err());
    assert!(!manager.root.join("release-1").exists());
    assert!(!manager.root.join("release-2").exists());
    assert!(manager.root.join("unrelated").exists());
}

#[test]
fn nd10_stable_cohort_rejects_test_and_reuses_group() {
    let lab = Lab::new();
    let manager = lab.distribution();
    let old = lab.package(1, 100);
    assert!(matches!(
        manager.install(old.path(), false),
        Err(UpdateError::Rollout)
    ));
    let cohort = fs::read(manager.root.join("group")).unwrap()[0];
    assert!(cohort < 100);
    let next = lab.package(2, cohort);
    assert!(matches!(
        manager.install(next.path(), true),
        Err(UpdateError::Rollout)
    ));
    assert!(manager.active().is_err());
    let included = lab.package(2, cohort + 1);
    manager.install(included.path(), true).unwrap();
    assert_eq!(manager.active().unwrap().0.revision, 2);
    assert_eq!(fs::read(manager.root.join("group")).unwrap(), [cohort]);
}

#[test]
fn nd10_interrupted_candidate_and_rollback_preserve_working_version() {
    let lab = Lab::new();
    let manager = lab.distribution();
    let old = lab.package(1, 100);
    let newer = lab.package(2, 100);
    manager.install(old.path(), true).unwrap();
    fs::create_dir(manager.root.join("partial")).unwrap();
    fs::write(manager.root.join("partial/manifest.json"), b"{").unwrap();
    assert!(
        manager
            .install(&manager.root.join("partial"), true)
            .is_err()
    );
    assert_eq!(manager.active().unwrap().0.revision, 1);
    fs::rename(newer.path(), manager.root.join("release-2")).unwrap();
    assert_eq!(manager.active().unwrap().0.revision, 1);
    let retry = lab.package(2, 100);
    for _ in 0..2 {
        manager.install(retry.path(), true).unwrap();
        assert_eq!(manager.active().unwrap().0.revision, 2);
    }
    assert!(matches!(
        manager.install(old.path(), true),
        Err(UpdateError::Revoked)
    ));
    assert_eq!(manager.rollback().unwrap().revision, 1);
    assert!(matches!(
        manager.install(retry.path(), true),
        Err(UpdateError::Revoked)
    ));
    assert_eq!(manager.active().unwrap().0.revision, 1);
    assert!(matches!(manager.rollback(), Err(UpdateError::NoPrevious)));
}

#[test]
fn nd10_revocation_and_damage_fall_back_only_to_an_intact_predecessor() {
    let lab = Lab::new();
    let manager = lab.distribution();
    for revision in 1..=2 {
        manager
            .install(lab.package(revision, 100).path(), true)
            .unwrap();
    }
    fs::write(manager.active().unwrap().1, b"bad").unwrap();
    assert_eq!(manager.active().unwrap().0.revision, 1);
    manager.install(lab.package(3, 100).path(), true).unwrap();
    manager.block(3).unwrap();
    manager.block(3).unwrap();
    assert_eq!(manager.active().unwrap().0.revision, 1);
    manager.block(1).unwrap();
    assert!(manager.active().is_err());
    assert!(manager.rollback().is_err());
}

#[test]
fn nd10_integrity_platform_and_profile_are_checked_before_selection() {
    let lab = Lab::new();
    let manager = lab.distribution();
    let other = Lab::new();
    let candidate = lab.package(1, 100);
    assert!(other.distribution().verify(candidate.path()).is_err());
    let raw = fs::read(candidate.path().join("manifest.json")).unwrap();
    for (field, value) in [
        ("profile_schema", json!(2)),
        ("target", json!("different")),
        ("schema", json!("application.v2")),
        ("percent", json!(101)),
        ("channel", json!("all")),
    ] {
        let mut content: serde_json::Value = serde_json::from_slice(&raw).unwrap();
        content[field] = value;
        lab.sign(candidate.path(), content);
        assert!(manager.install(candidate.path(), true).is_err());
    }
    for file in [
        "manifest.sig",
        "manifest.json",
        "payload/client",
        "payload/extra",
        "other",
    ] {
        let work = lab.package(1, 100);
        fs::write(work.path().join(file), b"bad").unwrap();
        assert!(manager.install(work.path(), true).is_err());
    }
    assert!(manager.active().is_err());
}

#[test]
fn nd10_erasure_honors_the_lease_and_removes_only_managed_profile_files() {
    let home = tempdir().unwrap();
    let path = home.path();
    let key = LocalKey::PrivateFile(path.join("queue.key"));
    let profile = Profile::acquire(path).unwrap();
    assert!(matches!(Profile::acquire(path), Err(Fault::Active)));
    let mut client = Desktop::portable(path).unwrap();
    client
        .execute(netdoctor::transport::Request::Replay)
        .unwrap();
    drop(client);
    fs::create_dir_all(path.join("models/v1")).unwrap();
    fs::create_dir_all(path.join("companies")).unwrap();
    for name in [
        "queue.key",
        "models/v1/mock",
        "companies/index.json",
        "unrelated",
        "history.sqlite-wal",
        "history.sqlite-shm",
        "history.sqlite-journal",
    ] {
        fs::write(path.join(name), b"example").unwrap();
    }
    profile.clear(&key).unwrap();
    for name in [
        "queue.key",
        "models",
        "companies",
        "history.sqlite",
        "history.sqlite-wal",
        "history.sqlite-shm",
        "history.sqlite-journal",
    ] {
        assert!(!path.join(name).exists());
    }
    assert!(path.join("unrelated").exists());
    Profile::acquire(path).unwrap().clear(&key).unwrap();
}

#[cfg(unix)]
#[test]
fn nd10_does_not_follow_links_to_external_files() {
    use std::os::unix::fs::symlink;
    let lab = Lab::new();
    let candidate = lab.package(1, 100);
    let file = candidate.path().join("payload/client");
    let other = lab.root.path().join("source");
    fs::rename(&file, &other).unwrap();
    symlink(&other, &file).unwrap();
    assert!(lab.distribution().verify(candidate.path()).is_err());
    symlink(&other, lab.root.path().join("history.sqlite")).unwrap();
    assert!(Profile::acquire(lab.root.path()).is_err());
    assert!(other.exists());
}
