use super::seal::LocalKey;
use crate::domain::{Fault, Result};
use std::fs::{File, OpenOptions};
use std::path::{Path, PathBuf};

const DATA: [&str; 6] = [
    "companies",
    "history.sqlite",
    "history.sqlite-wal",
    "history.sqlite-shm",
    "history.sqlite-journal",
    "models",
];

pub struct Profile {
    root: PathBuf,
    _lease: File,
}

impl Profile {
    pub fn acquire(root: &Path) -> Result<Self> {
        let mut builder = std::fs::DirBuilder::new();
        builder.recursive(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            builder.mode(0o700);
        }
        builder.create(root).map_err(|_| Fault::Storage)?;
        if root.is_symlink() || DATA.iter().any(|name| root.join(name).is_symlink()) {
            return Err(Fault::Storage);
        }
        let lock = root.join("instance.lock");
        if lock.is_symlink() {
            return Err(Fault::Storage);
        }
        let lease = OpenOptions::new()
            .create(true)
            .read(true)
            .write(true)
            .truncate(false)
            .open(lock)
            .map_err(|_| Fault::Storage)?;
        lease.try_lock().map_err(|_| Fault::Active)?;
        Ok(Self {
            root: root.to_path_buf(),
            _lease: lease,
        })
    }

    pub fn clear(self, key: &LocalKey) -> Result<()> {
        for name in DATA {
            let path = self.root.join(name);
            if path.is_symlink() {
                return Err(Fault::Storage);
            }
        }
        key.forget()?;
        for name in DATA {
            let path = self.root.join(name);
            if path.try_exists().map_err(|_| Fault::Storage)? {
                if matches!(name, "models" | "companies") {
                    std::fs::remove_dir_all(path)
                } else {
                    std::fs::remove_file(path)
                }
                .map_err(|_| Fault::Storage)?;
            }
        }
        Ok(())
    }
}
