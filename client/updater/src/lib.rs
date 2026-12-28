use ed25519_dalek::{Signature, VerifyingKey};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Component, Path, PathBuf};
use tempfile::{NamedTempFile, TempDir};
use uuid::Uuid;

pub const PROFILE_SCHEMA: u32 = 3;

type Check<T> = Result<T, UpdateError>;

#[derive(Debug, thiserror::Error)]
pub enum UpdateError {
    #[error("Не удалось прочитать или сохранить комплект приложения")]
    Storage(#[from] std::io::Error),
    #[error("Состав, версия или подпись пакета не прошли проверку")]
    Invalid,
    #[error("Сборка отозвана или уже была заменена")]
    Revoked,
    #[error("Выпуск пока недоступен для этой группы")]
    Rollout,
    #[error("Нет предыдущего совместимого выпуска")]
    NoPrevious,
    #[error("Параллельное обновление уже выполняется")]
    Locked,
}

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Release {
    pub version: String,
    pub revision: u32,
    schema: String,
    target: String,
    channel: String,
    percent: u8,
    profile_schema: u32,
    files: BTreeMap<String, String>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Selection {
    current: u32,
    previous: Option<u32>,
    highest: u32,
    cohort: u8,
}

pub struct Distribution<'a> {
    pub root: &'a Path,
    pub public: &'a str,
    pub target: &'a str,
    pub executable: &'a str,
    pub probe: fn(&Path) -> std::io::Result<bool>,
}

fn regular(path: &Path, limit: u64) -> Check<File> {
    let metadata = path.symlink_metadata()?;
    if !metadata.is_file() || metadata.len() > limit {
        return Err(UpdateError::Invalid);
    }
    Ok(File::open(path)?)
}

fn bounded(path: &Path, limit: u64) -> Check<Vec<u8>> {
    let mut buffer = Vec::new();
    regular(path, limit)?
        .take(limit + 1)
        .read_to_end(&mut buffer)?;
    if buffer.len() as u64 > limit {
        return Err(UpdateError::Invalid);
    }
    Ok(buffer)
}

fn inventory(
    base: &Path,
    here: &Path,
    found: &mut BTreeMap<String, String>,
    depth: u8,
) -> Check<()> {
    if depth > 16 || !here.symlink_metadata()?.is_dir() {
        return Err(UpdateError::Invalid);
    }
    for entry in here.read_dir()? {
        let entry = entry?;
        let path = entry.path();
        if entry.file_type()?.is_dir() {
            inventory(base, &path, found, depth + 1)?;
            continue;
        }
        let name = path.strip_prefix(base).map_err(|_| UpdateError::Invalid)?;
        if !name.components().all(|c| matches!(c, Component::Normal(_))) || found.len() >= 1024 {
            return Err(UpdateError::Invalid);
        }
        let text = name
            .to_str()
            .ok_or(UpdateError::Invalid)?
            .replace(std::path::MAIN_SEPARATOR, "/");
        if text.contains([':', '\\'])
            || (depth == 0 && !matches!(text.as_str(), "manifest.json" | "manifest.sig"))
        {
            return Err(UpdateError::Invalid);
        }
        if depth == 0 {
            continue;
        }
        let mut file = regular(&path, 256 * 1024 * 1024)?;
        let mut hash = Sha256::new();
        std::io::copy(&mut file, &mut hash)?;
        if found.insert(text, hex::encode(hash.finalize())).is_some() {
            return Err(UpdateError::Invalid);
        }
    }
    Ok(())
}

impl Distribution<'_> {
    pub fn verify(&self, path: &Path) -> Check<Release> {
        let public: [u8; 32] = hex::decode(self.public.trim())
            .map_err(|_| UpdateError::Invalid)?
            .try_into()
            .map_err(|_| UpdateError::Invalid)?;
        let key = VerifyingKey::from_bytes(&public).map_err(|_| UpdateError::Invalid)?;
        let raw = bounded(&path.join("manifest.json"), 256 * 1024)?;
        let signature = Signature::from_slice(&bounded(&path.join("manifest.sig"), 64)?)
            .map_err(|_| UpdateError::Invalid)?;
        key.verify_strict(&raw, &signature)
            .map_err(|_| UpdateError::Invalid)?;
        let value: Release = serde_json::from_slice(&raw).map_err(|_| UpdateError::Invalid)?;
        if value.target != self.target
            || value.schema != "application.v1"
            || value.profile_schema != PROFILE_SCHEMA
            || value.revision == 0
            || value.percent > 100
            || !matches!(value.channel.as_str(), "test" | "stable")
            || value.version.is_empty()
            || !value.files.contains_key(self.executable)
        {
            return Err(UpdateError::Invalid);
        }
        let mut files = BTreeMap::new();
        inventory(path, path, &mut files, 0)?;
        if value.files != files {
            return Err(UpdateError::Invalid);
        }
        Ok(value)
    }

    fn lock(&self) -> Check<File> {
        std::fs::create_dir_all(self.root)?;
        if self.root.is_symlink() || self.root.join("updating.lock").is_symlink() {
            return Err(UpdateError::Invalid);
        }
        let file = OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(self.root.join("updating.lock"))?;
        file.try_lock().map_err(|_| UpdateError::Locked)?;
        Ok(file)
    }

    fn directory(&self, revision: u32) -> PathBuf {
        self.root.join(format!("release-{revision}"))
    }

    fn pointer(&self) -> Check<Option<Selection>> {
        let path = self.root.join("active.json");
        if !path.try_exists()? {
            return Ok(None);
        }
        let selection =
            serde_json::from_slice(&bounded(&path, 1024)?).map_err(|_| UpdateError::Invalid)?;
        Ok(Some(selection))
    }

    fn select(&self, selection: &Selection) -> Check<()> {
        self.check(selection.current)?;
        let mut file = NamedTempFile::new_in(self.root)?;
        file.write_all(&serde_json::to_vec(selection).map_err(|_| UpdateError::Invalid)?)?;
        file.as_file().sync_all()?;
        file.persist(self.root.join("active.json"))
            .map_err(|e| e.error)?;
        #[cfg(unix)]
        File::open(self.root)?.sync_all()?;
        Ok(())
    }

    fn allowed(&self, revision: u32) -> Check<()> {
        if self.root.join(format!("blocked-{revision}")).try_exists()? {
            return Err(UpdateError::Revoked);
        }
        Ok(())
    }

    fn check(&self, revision: u32) -> Check<Release> {
        self.allowed(revision)?;
        let release = self.verify(&self.directory(revision))?;
        if release.revision != revision {
            return Err(UpdateError::Invalid);
        }
        Ok(release)
    }

    pub fn install(&self, source: &Path, tester: bool) -> Check<Release> {
        let _lock = self.lock()?;
        let release = self.verify(source)?;
        let old = self.pointer()?;
        let rev = release.revision;
        self.allowed(rev)?;
        if old
            .as_ref()
            .is_some_and(|p| rev < p.highest || (rev == p.highest && p.current != rev))
        {
            return Err(UpdateError::Revoked);
        }
        let cohort = match old.as_ref() {
            Some(p) => p.cohort,
            None => {
                let file = self.root.join("group");
                if !file.try_exists()? {
                    let mut group = File::create_new(&file)?;
                    group.write_all(&[(Uuid::new_v4().as_u128() % 100) as u8])?;
                    group.sync_all()?;
                }
                *bounded(&file, 1)?.first().ok_or(UpdateError::Invalid)?
            }
        };
        if (release.channel == "test" && !tester) || cohort >= release.percent {
            return Err(UpdateError::Rollout);
        }
        let target = self.directory(rev);
        if !target.try_exists()? {
            let tmp = TempDir::new_in(self.root)?;
            for item in release
                .files
                .keys()
                .map(String::as_str)
                .chain(["manifest.json", "manifest.sig"])
            {
                let dest = tmp.path().join(item);
                std::fs::create_dir_all(dest.parent().ok_or(UpdateError::Invalid)?)?;
                std::fs::copy(source.join(item), &dest)?;
                #[cfg(windows)]
                OpenOptions::new().write(true).open(&dest)?.sync_all()?;
                #[cfg(not(windows))]
                File::open(&dest)?.sync_all()?;
            }
            self.verify(tmp.path())?;
            std::fs::rename(tmp.path(), &target)?;
        }
        if bounded(&source.join("manifest.json"), 256 * 1024)?
            != bounded(&target.join("manifest.json"), 256 * 1024)?
        {
            return Err(UpdateError::Invalid);
        }
        self.check(rev)?;
        if !(self.probe)(&target.join(self.executable))? {
            return Err(UpdateError::Invalid);
        }
        if old.as_ref().is_some_and(|p| p.current == rev) {
            return self.check(rev);
        }
        let previous = old.and_then(|p| {
            if self.check(p.current).is_ok() {
                Some(p.current)
            } else {
                p.previous
            }
        });
        self.select(&Selection {
            current: rev,
            previous,
            highest: rev,
            cohort,
        })?;
        Ok(release)
    }

    pub fn rollback(&self) -> Check<Release> {
        let _lock = self.lock()?;
        let mut current = self.pointer()?.ok_or(UpdateError::NoPrevious)?;
        let previous = current.previous.ok_or(UpdateError::NoPrevious)?;
        let trusted = self.check(previous)?;
        current.current = previous;
        current.previous = None;
        self.select(&current)?;
        Ok(trusted)
    }

    pub fn block(&self, revision: u32) -> Check<()> {
        let _lock = self.lock()?;
        let path = self.root.join(format!("blocked-{revision}"));
        if !path.try_exists()? {
            File::create_new(path)?.sync_all()?;
            #[cfg(unix)]
            File::open(self.root)?.sync_all()?;
        }
        Ok(())
    }

    pub fn uninstall(&self) -> Check<()> {
        let _lock = self.lock()?;
        let mut releases = Vec::new();
        for entry in self.root.read_dir()? {
            let item = entry?;
            let name = item.file_name();
            if let Some(revision) = name
                .to_str()
                .and_then(|s| s.strip_prefix("release-"))
                .and_then(|n| n.parse::<u32>().ok())
            {
                let path = self.directory(revision);
                if item.path() != path || self.verify(&path)?.revision != revision {
                    return Err(UpdateError::Invalid);
                }
                releases.push(path);
            }
        }
        for directory in releases {
            std::fs::remove_dir_all(directory)?;
        }
        for file in ["group", "active.json"] {
            let path = self.root.join(file);
            if path.try_exists()? {
                std::fs::remove_file(path)?;
            }
        }
        Ok(())
    }

    pub fn active(&self) -> Check<(Release, PathBuf)> {
        let state = self.pointer()?.ok_or(UpdateError::NoPrevious)?;
        let release = self
            .check(state.current)
            .or_else(|err| match state.previous {
                Some(p) => self.check(p),
                None => Err(err),
            })?;
        let executable = self.directory(release.revision).join(self.executable);
        Ok((release, executable))
    }
}
