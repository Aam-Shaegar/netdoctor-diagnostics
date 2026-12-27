use super::model::Bundle;
use crate::domain::WindowStats;
use crate::service::{LocalPredictor, Prediction};
use serde::{Deserialize, Serialize};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

type Check<T> = Result<T, Prediction>;

#[derive(Serialize, Deserialize)]
struct Selection {
    current: String,
    previous: Option<String>,
    changed_ms: u64,
}

pub struct Registry<'a> {
    pub root: &'a Path,
    pub trusted: &'a str,
    pub now: u64,
}

pub enum Control {
    Recommendations,
    Model,
}

impl Control {
    fn flag(&self) -> &'static str {
        match self {
            Self::Recommendations => "recommendations.off",
            Self::Model => "disabled",
        }
    }

    pub fn enabled(&self, root: &Path) -> bool {
        !root.is_symlink()
            && root
                .join(self.flag())
                .try_exists()
                .is_ok_and(|exists| !exists)
    }
}

pub struct Installed(Check<Bundle>);

impl Installed {
    pub fn version(&self) -> Option<&str> {
        self.0.as_ref().ok().map(|b| b.version.as_str())
    }
}

impl LocalPredictor for Installed {
    fn predict(&self, current: &WindowStats, before: Option<&WindowStats>, now: u64) -> Prediction {
        match &self.0 {
            Ok(bundle) => bundle.predict(current, before, now),
            Err(state) => state.clone(),
        }
    }
}

impl Registry<'_> {
    fn lock(&self) -> Check<fs::File> {
        let file = self.root.join("changing.lock");
        if self.root.is_symlink() || file.is_symlink() {
            return Err(Prediction::Incompatible);
        }
        fs::create_dir_all(self.root).map_err(|_| Prediction::Failed)?;
        let lease = fs::OpenOptions::new()
            .create(true)
            .read(true)
            .write(true)
            .truncate(false)
            .open(file)
            .map_err(|_| Prediction::Failed)?;
        lease.try_lock().map_err(|_| Prediction::Failed)?;
        Ok(lease)
    }

    fn marker(path: &Path, present: bool, now: u64) -> Check<()> {
        if path.is_symlink() {
            return Err(Prediction::Incompatible);
        }
        if present != path.try_exists().map_err(|_| Prediction::Failed)? {
            if present {
                let mut file = fs::File::create_new(path).map_err(|_| Prediction::Failed)?;
                file.write_all(now.to_string().as_bytes())
                    .and_then(|_| file.sync_all())
                    .map_err(|_| Prediction::Failed)?;
            } else {
                fs::remove_file(path).map_err(|_| Prediction::Failed)?;
            }
        }
        Ok(())
    }

    pub fn set(&self, control: Control, enabled: bool) -> Check<String> {
        let _lease = self.lock()?;
        Self::marker(&self.root.join(control.flag()), !enabled, self.now)?;
        Ok(if enabled {
            "Включено"
        } else {
            "Приостановлено"
        }
        .to_owned())
    }

    pub fn revoke(&self, id: &str) -> Check<String> {
        let _lease = self.lock()?;
        let path = self.directory(id)?;
        if path.is_symlink() || !path.is_dir() {
            return Err(Prediction::Incompatible);
        }
        Self::marker(&path.join("revoked"), true, self.now)?;
        Ok(id.to_owned())
    }

    pub fn status(&self) -> Check<String> {
        self.active().map(|b| b.version)
    }

    fn directory(&self, id: &str) -> Check<PathBuf> {
        if id.len() != 20
            || !id.starts_with("gb1-")
            || !id[4..].bytes().all(|c| c.is_ascii_hexdigit())
        {
            return Err(Prediction::Incompatible);
        }
        Ok(self.root.join(id))
    }

    fn verify(&self, id: &str) -> Check<Bundle> {
        let path = self.directory(id)?;
        if path
            .join("revoked")
            .try_exists()
            .map_err(|_| Prediction::Failed)?
        {
            return Err(Prediction::Disabled);
        }
        let model = Bundle::load(&path, self.trusted, self.now)?;
        if model.version != id {
            return Err(Prediction::Incompatible);
        }
        Ok(model)
    }

    fn selection(&self) -> Check<Option<Selection>> {
        let path = self.root.join("selection.json");
        if self.root.is_symlink()
            || path.is_symlink()
            || path
                .metadata()
                .is_ok_and(|m| !m.is_file() || m.len() > 2048)
        {
            return Err(Prediction::Incompatible);
        }
        match fs::read(path) {
            Ok(bytes) => serde_json::from_slice(&bytes)
                .map(Some)
                .map_err(|_| Prediction::Incompatible),
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(_) => Err(Prediction::Failed),
        }
    }

    fn select(&self, current: &str, previous: Option<String>) -> Check<()> {
        self.verify(current)?;
        let mut file =
            tempfile::NamedTempFile::new_in(self.root).map_err(|_| Prediction::Failed)?;
        let data = Selection {
            current: current.to_owned(),
            previous,
            changed_ms: self.now,
        };
        let bytes = serde_json::to_vec(&data).map_err(|_| Prediction::Failed)?;
        file.write_all(&bytes)
            .and_then(|_| file.as_file().sync_all())
            .map_err(|_| Prediction::Failed)?;
        file.persist(self.root.join("selection.json"))
            .map_err(|_| Prediction::Failed)?;
        #[cfg(unix)]
        fs::File::open(self.root)
            .and_then(|f| f.sync_all())
            .map_err(|_| Prediction::Failed)?;
        Ok(())
    }

    pub fn install(&self, source: &Path) -> Check<String> {
        let _lease = self.lock()?;
        let version = Bundle::load(source, self.trusted, self.now)?.version;
        let old = self.selection()?;
        let target = self.directory(&version)?;
        if !target.exists() {
            let temp = tempfile::TempDir::new_in(self.root).map_err(|_| Prediction::Failed)?;
            for name in ["basic.onnx", "radio.onnx", "manifest.json", "manifest.sig"] {
                fs::copy(source.join(name), temp.path().join(name))
                    .map_err(|_| Prediction::Failed)?;
            }
            if Bundle::load(temp.path(), self.trusted, self.now)?.version != version {
                return Err(Prediction::Incompatible);
            }
            fs::rename(temp.path(), target).map_err(|_| Prediction::Failed)?;
        }
        let previous = old.and_then(|s| {
            if s.current != version && self.verify(&s.current).is_ok() {
                Some(s.current)
            } else {
                s.previous.filter(|p| p != &version)
            }
        });
        self.select(&version, previous)?;
        Ok(version)
    }

    pub fn rollback(&self) -> Check<String> {
        let _lease = self.lock()?;
        let current = self.selection()?.ok_or(Prediction::Disabled)?;
        let previous = current.previous.ok_or(Prediction::Incompatible)?;
        self.select(&previous, Some(current.current))?;
        Ok(previous)
    }

    fn active(&self) -> Check<Bundle> {
        if !Control::Model.enabled(self.root) || self.trusted.is_empty() {
            return Err(Prediction::Disabled);
        }
        let s = self.selection()?.ok_or(Prediction::Disabled)?;
        self.verify(&s.current).or_else(|why| match s.previous {
            Some(id) => self.verify(&id),
            None => Err(why),
        })
    }

    pub fn load(&self) -> Installed {
        Installed(self.active())
    }
}
