use crate::domain::{Fault, Result};
use crate::ports::QueueSeal;
use chacha20poly1305::{
    ChaCha20Poly1305, KeyInit, Nonce,
    aead::{Aead, AeadCore, OsRng, Payload, rand_core::RngCore},
};
use std::io::Write;
use std::path::PathBuf;
use uuid::Uuid;
use zeroize::Zeroizing;

pub enum LocalKey {
    #[cfg(any(target_os = "macos", windows))]
    System,
    PrivateFile(PathBuf),
}

fn random() -> Result<Zeroizing<Vec<u8>>> {
    let mut buffer = Zeroizing::new(vec![0u8; 32]);
    OsRng.try_fill_bytes(&mut buffer).map_err(|_| Fault::Key)?;
    Ok(buffer)
}

impl LocalKey {
    pub fn platform(path: PathBuf) -> Self {
        #[cfg(any(target_os = "macos", windows))]
        {
            drop(path);
            Self::System
        }
        #[cfg(not(any(target_os = "macos", windows)))]
        Self::PrivateFile(path)
    }

    #[cfg(any(target_os = "macos", windows))]
    fn entry() -> Result<keyring::Entry> {
        keyring::Entry::new("netdoctor.diagnostics.delivery.v1", "local").map_err(|_| Fault::Key)
    }

    pub fn forget(&self) -> Result<()> {
        match self {
            #[cfg(any(target_os = "macos", windows))]
            Self::System => match Self::entry()?.delete_credential() {
                Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
                Err(_) => Err(Fault::Key),
            },
            Self::PrivateFile(p) => match std::fs::remove_file(p) {
                Ok(()) => Ok(()),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
                Err(_) => Err(Fault::Key),
            },
        }
    }

    fn key(&self, create: bool) -> Result<Zeroizing<Vec<u8>>> {
        match self {
            #[cfg(any(target_os = "macos", windows))]
            Self::System => {
                let entry = Self::entry()?;
                match entry.get_secret() {
                    Ok(bytes) => Ok(Zeroizing::new(bytes)),
                    Err(keyring::Error::NoEntry) if create => {
                        let key = random()?;
                        entry.set_secret(&key).map_err(|_| Fault::Key)?;
                        Ok(key)
                    }
                    Err(_) => Err(Fault::Key),
                }
            }
            Self::PrivateFile(p) => {
                if !p.try_exists().map_err(|_| Fault::Key)? && create {
                    let parent = p.parent().ok_or(Fault::Key)?;
                    let mut file =
                        tempfile::NamedTempFile::new_in(parent).map_err(|_| Fault::Key)?;
                    let key = random()?;
                    file.write_all(&key).map_err(|_| Fault::Key)?;
                    file.as_file().sync_all().map_err(|_| Fault::Key)?;
                    file.persist_noclobber(p).map_err(|_| Fault::Key)?;
                }
                let info = p.symlink_metadata().map_err(|_| Fault::Key)?;
                if !info.is_file() || info.len() != 32 {
                    return Err(Fault::Key);
                }
                #[cfg(unix)]
                {
                    use std::os::unix::fs::PermissionsExt;
                    if info.permissions().mode() & 0o077 != 0 {
                        return Err(Fault::Key);
                    }
                }
                Ok(Zeroizing::new(std::fs::read(p).map_err(|_| Fault::Key)?))
            }
        }
    }

    fn cipher(&self, create: bool) -> Result<ChaCha20Poly1305> {
        ChaCha20Poly1305::new_from_slice(&self.key(create)?).map_err(|_| Fault::Key)
    }
}

impl QueueSeal for LocalKey {
    fn issue_secret(&self) -> Result<String> {
        Ok(hex::encode(&*random()?))
    }

    fn seal(&self, id: Uuid, value: &[u8]) -> Result<Vec<u8>> {
        let nonce = ChaCha20Poly1305::generate_nonce(&mut OsRng);
        let mut data = nonce.to_vec();
        data.extend(
            self.cipher(true)?
                .encrypt(
                    &nonce,
                    Payload {
                        msg: value,
                        aad: id.as_bytes(),
                    },
                )
                .map_err(|_| Fault::Key)?,
        );
        Ok(data)
    }

    fn open(&self, id: Uuid, value: &[u8]) -> Result<Vec<u8>> {
        let (nonce, payload) = value.split_at_checked(12).ok_or(Fault::Key)?;
        self.cipher(false)?
            .decrypt(
                Nonce::from_slice(nonce),
                Payload {
                    msg: payload,
                    aad: id.as_bytes(),
                },
            )
            .map_err(|_| Fault::Key)
    }
}
