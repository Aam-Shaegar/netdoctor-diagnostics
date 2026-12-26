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

pub struct Installed(Check<Bundle>);

impl LocalPredictor for Installed {
    fn predict(&self, current: &WindowStats, before: Option<&WindowStats>, now: u64) -> Prediction {
        match &self.0 {
            Ok(bundle) => bundle.predict(current, before, now),
            Err(state) => state.clone(),
        }
    }
}

impl Registry<'_> {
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
        if path.join("revoked").exists() {
            return Err(Prediction::Disabled);
        }
        let model = Bundle::load(&path, self.trusted, self.now)?;
        if model.version != id {
            return Err(Prediction::Incompatible);
        }
        Ok(model)
    }

    fn selection(&self) -> Check<Option<Selection>> {
        match fs::read(self.root.join("selection.json")) {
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
        Ok(())
    }

    pub fn install(&self, source: &Path) -> Check<String> {
        let version = Bundle::load(source, self.trusted, self.now)?.version;
        let old = self.selection()?;
        let target = self.directory(&version)?;
        if !target.exists() {
            fs::create_dir_all(self.root).map_err(|_| Prediction::Failed)?;
            let temp = tempfile::TempDir::new_in(self.root).map_err(|_| Prediction::Failed)?;
            for name in ["basic.onnx", "radio.onnx", "manifest.json", "manifest.sig"] {
                fs::copy(source.join(name), temp.path().join(name))
                    .map_err(|_| Prediction::Failed)?;
            }
            Bundle::load(temp.path(), self.trusted, self.now)?;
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
        let current = self.selection()?.ok_or(Prediction::Disabled)?;
        let previous = current.previous.ok_or(Prediction::Incompatible)?;
        self.select(&previous, Some(current.current))?;
        Ok(previous)
    }

    fn active(&self) -> Check<Bundle> {
        if self.root.join("disabled").exists() || self.trusted.is_empty() {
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
