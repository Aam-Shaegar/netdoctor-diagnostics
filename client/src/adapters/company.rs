use super::{endpoint, http};
use crate::domain::{Fault, Result};
use reqwest::Url;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;
use tempfile::NamedTempFile;
use uuid::Uuid;

const MAX_MANIFEST: u64 = 96 * 1024;
const MAX_DIRECTORY: u64 = 640 * 1024;
const MAX_COMPANIES: usize = 12;
const LOCAL_SERVER: &str = "http://127.0.0.1:8710";

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Site {
    format: String,
    pub organization: String,
    pub service: String,
    pub alpha: String,
    pub beta: String,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Identity {
    format: String,
    pub name: String,
    initials: String,
    palette: String,
    logo: Option<String>,
    phone: String,
    hours: String,
    #[serde(default)]
    greeting: String,
    #[serde(default)]
    support_url: String,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Company {
    format: String,
    pub installation: Uuid,
    pub site: Site,
    pub profile: Identity,
    revision: u32,
    pub report_days: u8,
    pub grant_seconds: u16,
    allowed_clients: Vec<String>,
}

fn ascii_host(host: &str) -> bool {
    let labels: Vec<_> = host.split('.').collect();
    let last = labels.last().copied().unwrap_or("");
    labels.len() >= 2
        && host.len() <= 253
        && last.len() >= 2
        && last.bytes().all(|c| c.is_ascii_lowercase())
        && !matches!(last, "local" | "localhost")
        && labels.iter().all(|label| {
            (1..=63).contains(&label.len())
                && !label.starts_with('-')
                && !label.ends_with('-')
                && label
                    .bytes()
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-')
        })
}

fn public(value: &str) -> Result<Url> {
    if value.len() > 280 || !value.starts_with("https://") || !value.is_ascii() {
        return Err(Fault::CompanyAddress);
    }
    let url = endpoint(value).map_err(|_| Fault::CompanyAddress)?;
    if url.as_str() != format!("{value}/") || !url.domain().is_some_and(ascii_host) {
        return Err(Fault::CompanyAddress);
    }
    Ok(url)
}

pub fn address(input: &str) -> Result<Url> {
    let value = input.trim().strip_suffix('/').unwrap_or(input.trim());
    if value == LOCAL_SERVER {
        return endpoint(value);
    }
    if value.contains("://") {
        public(value)
    } else {
        public(&format!("https://{value}"))
    }
}

fn display(value: &str, max: usize) -> bool {
    value.chars().count()<=max && value.trim()==value &&
        !value.chars().any(|c|c.is_control() || matches!(c,'<'|'>'|'\u{061c}'|'\u{200b}'..='\u{200f}'|'\u{2028}'..='\u{202e}'|'\u{2060}'..='\u{206f}'|'\u{feff}'))
}

fn valid_support(value: &str) -> bool {
    if value.is_empty() {
        return true;
    }
    let Some(rest) = value.strip_prefix("https://") else {
        return false;
    };
    let (host, path) = rest.split_once('/').unwrap_or((rest, ""));
    value.len() <= 240
        && ascii_host(host)
        && path
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'.' | b'_' | b'~' | b'/' | b'-'))
        && !path.split('/').any(|s| matches!(s, "." | ".."))
}

fn valid_phone(value: &str) -> bool {
    if value.is_empty() {
        return true;
    }
    let body = value.strip_prefix('+').unwrap_or(value);
    body.as_bytes().first().is_some_and(u8::is_ascii_digit)
        && body.as_bytes().last().is_some_and(u8::is_ascii_digit)
        && (5..=15).contains(&body.bytes().filter(u8::is_ascii_digit).count())
        && body
            .bytes()
            .all(|c| c.is_ascii_digit() || matches!(c, b' ' | b'(' | b')' | b'-'))
}

impl Company {
    pub fn identity(&self) -> serde_json::Value {
        serde_json::json!({"name":self.profile.name, "initials":self.profile.initials,
            "palette":self.profile.palette, "service": self.site.service,
            "installation": self.installation, "revision": self.revision})
    }

    fn validate(&self) -> Result<()> {
        let config = &self.site;
        let badge = &self.profile;
        if self.format != "company.v1"
            || config.format != "site.v1"
            || badge.format != "profile.v1"
            || self.revision == 0
            || self.installation.get_version_num() != 4
            || self.installation.get_variant() != uuid::Variant::RFC4122
            || !(2..=40).contains(&config.organization.len())
            || !config
                .organization
                .bytes()
                .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || matches!(c, b'-' | b'_'))
            || !(1..=14).contains(&self.report_days)
            || !(30..=600).contains(&self.grant_seconds)
            || badge.name.chars().count() < 2
            || !display(&badge.name, 56)
            || badge.initials.is_empty()
            || !display(&badge.initials, 3)
            || !badge
                .initials
                .chars()
                .all(|c| matches!(c,'А'..='Я'|'Ё'|'A'..='Z'|'0'..='9'))
            || badge.logo.as_ref().is_some_and(|s| {
                s.len() != 49_152
                    || !s
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'+' | b'/'))
            })
            || !matches!(
                badge.palette.as_str(),
                "teal" | "blue" | "violet" | "berry" | "forest" | "amber"
            )
            || !display(&badge.phone, 26)
            || !valid_phone(&badge.phone)
            || !display(&badge.hours, 80)
            || !display(&badge.greeting, 160)
            || !valid_support(&badge.support_url)
            || !(1..=20).contains(&self.allowed_clients.len())
            || self.allowed_clients.iter().any(|v| {
                v.split('.').count() != 3
                    || v.split('.').any(|part| {
                        !(1..=3).contains(&part.len()) || !part.bytes().all(|b| b.is_ascii_digit())
                    })
            })
        {
            return Err(Fault::CompanyProfile);
        }
        if config.service == LOCAL_SERVER {
            if !matches!(
                config.alpha.as_str(),
                "http://127.0.0.1:8711" | "http://localhost:8711"
            ) || config.beta != "http://127.0.0.1:8712"
            {
                return Err(Fault::CompanyProfile);
            }
        } else {
            let service = public(&config.service)?;
            let a = public(&config.alpha)?;
            let b = public(&config.beta)?;
            if a.host() == b.host() || a.host() == service.host() || b.host() == service.host() {
                return Err(Fault::CompanyProfile);
            }
        }
        Ok(())
    }

    pub fn compatible(&self) -> bool {
        self.allowed_clients
            .iter()
            .any(|v| v == env!("CARGO_PKG_VERSION"))
    }

    pub fn fetch(input: &str) -> Result<Self> {
        let origin = address(input)?;
        let mut url = origin.clone();
        url.set_path("/install/company.json");
        let response = http(Duration::from_secs(5))?
            .get(url)
            .header("Accept", "application/json")
            .send()
            .map_err(|_| Fault::Unavailable)?;
        if response.status().is_server_error() || response.status().as_u16() == 429 {
            return Err(Fault::Unavailable);
        }
        if response.status().as_u16() != 200
            || !response
                .headers()
                .get("content-type")
                .and_then(|h| h.to_str().ok())
                .is_some_and(|v| v.split(';').next() == Some("application/json"))
            || response
                .content_length()
                .is_some_and(|length| length > MAX_MANIFEST)
        {
            return Err(Fault::CompanyProfile);
        }
        let mut bytes = Vec::new();
        response
            .take(MAX_MANIFEST + 1)
            .read_to_end(&mut bytes)
            .map_err(|_| Fault::Unavailable)?;
        if bytes.len() as u64 > MAX_MANIFEST {
            return Err(Fault::CompanyProfile);
        }
        Self::decode(&origin, &bytes)
    }

    fn decode(origin: &Url, bytes: &[u8]) -> Result<Self> {
        let company: Self = serde_json::from_slice(bytes).map_err(|_| Fault::CompanyProfile)?;
        company.validate()?;
        if format!("{}/", company.site.service) != origin.as_str() {
            return Err(Fault::Recipient);
        }
        Ok(company)
    }

    pub fn verify(&self, upload: bool) -> Result<()> {
        let live = Self::fetch(&self.site.service).map_err(|e| {
            if matches!(e, Fault::Unavailable) {
                e
            } else {
                Fault::Recipient
            }
        })?;
        if self.installation != live.installation
            || self.site.organization != live.site.organization
            || (upload
                && (self.site != live.site
                    || self.profile.name != live.profile.name
                    || !live.compatible()))
        {
            return Err(Fault::Recipient);
        }
        Ok(())
    }

    pub fn id(&self) -> String {
        let key = format!(
            "{}\n{}\n{}",
            self.site.service, self.site.organization, self.installation
        );
        hex::encode(Sha256::digest(key.as_bytes()))
    }
}

#[derive(Clone, Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Companies {
    selected: Option<String>,
    entries: BTreeMap<String, Company>,
}

impl Companies {
    pub fn read(root: &Path) -> Result<Self> {
        let dir = root.join("companies");
        let path = dir.join("index.json");
        if dir.is_symlink() || path.is_symlink() {
            return Err(Fault::Storage);
        }
        if !path.try_exists().map_err(|_| Fault::Storage)? {
            return Ok(Self::default());
        }
        if !path.is_file() {
            return Err(Fault::Storage);
        }
        let mut content = Vec::new();
        File::open(path)
            .map_err(|_| Fault::Storage)?
            .take(MAX_DIRECTORY + 1)
            .read_to_end(&mut content)
            .map_err(|_| Fault::Storage)?;
        if content.len() as u64 > MAX_DIRECTORY {
            return Err(Fault::Storage);
        }
        let result: Self = serde_json::from_slice(&content).map_err(|_| Fault::Storage)?;
        if result.entries.len() > MAX_COMPANIES
            || (result.selected.is_some() && result.current().is_none())
        {
            return Err(Fault::Storage);
        }
        for (key, value) in &result.entries {
            value.validate()?;
            if *key != value.id() {
                return Err(Fault::Storage);
            }
        }
        Ok(result)
    }

    pub fn current(&self) -> Option<&Company> {
        self.selected.as_ref().and_then(|id| self.entries.get(id))
    }

    pub fn connect(&mut self, company: Company) -> Result<()> {
        company.validate()?;
        let key = company.id();
        if self
            .entries
            .get(&key)
            .is_some_and(|saved| saved.revision > company.revision)
        {
            return Err(Fault::CompanyProfile);
        }
        if self.entries.len() >= MAX_COMPANIES && !self.entries.contains_key(&key) {
            return Err(Fault::CompanyLimit);
        }
        self.selected = Some(key.clone());
        self.entries.insert(key, company);
        Ok(())
    }

    pub fn select(&mut self, id: Option<String>) -> Result<()> {
        if id
            .as_ref()
            .is_some_and(|key| !self.entries.contains_key(key))
        {
            return Err(Fault::NotFound);
        }
        self.selected = id;
        Ok(())
    }

    pub fn directory(&self) -> impl Iterator<Item = &str> {
        self.entries.keys().map(String::as_str)
    }

    pub fn active(&self) -> Option<&str> {
        self.selected.as_deref()
    }

    pub fn forget(&mut self, id: &str) -> Result<()> {
        if self.active() == Some(id) || self.entries.remove(id).is_none() {
            return Err(Fault::Invalid);
        }
        Ok(())
    }

    pub fn save(&self, root: &Path) -> Result<()> {
        let dir = root.join("companies");
        if dir.is_symlink() || dir.join("index.json").is_symlink() {
            return Err(Fault::Storage);
        }
        fs::create_dir_all(&dir).map_err(|_| Fault::Storage)?;
        let bytes = serde_json::to_vec(self).map_err(|_| Fault::Storage)?;
        if bytes.len() as u64 > MAX_DIRECTORY {
            return Err(Fault::CompanyLimit);
        }
        let mut temp = NamedTempFile::new_in(&dir).map_err(|_| Fault::Storage)?;
        temp.write_all(&bytes).map_err(|_| Fault::Storage)?;
        temp.as_file().sync_all().map_err(|_| Fault::Storage)?;
        temp.persist(dir.join("index.json"))
            .map_err(|_| Fault::Storage)?;
        Ok(())
    }

    pub fn history(root: &Path, selected: Option<&str>) -> Result<PathBuf> {
        let Some(id) = selected else {
            return checked_history(root);
        };
        let base = root.join("companies");
        if id.len() != 64 || !id.bytes().all(|b| b.is_ascii_hexdigit()) || base.is_symlink() {
            return Err(Fault::Storage);
        }
        let folder = base.join(id);
        if folder.is_symlink() {
            return Err(Fault::Storage);
        }
        fs::create_dir_all(&folder).map_err(|_| Fault::Storage)?;
        checked_history(&folder)
    }
}

fn checked_history(folder: &Path) -> Result<PathBuf> {
    if folder.is_symlink() {
        return Err(Fault::Storage);
    }
    for suffix in ["", "-wal", "-shm", "-journal"] {
        if folder.join(format!("history.sqlite{suffix}")).is_symlink() {
            return Err(Fault::Storage);
        }
    }
    Ok(folder.join("history.sqlite"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use tempfile::tempdir;

    fn sample() -> Company {
        serde_json::from_value(json!({
            "format":"company.v1","installation":Uuid::new_v4(),
            "site":{"format":"site.v1","organization":"north","service":"https://care.example.org",
                "alpha":"https://a.example.org","beta":"https://b.example.org"},
            "profile":{"format":"profile.v1","name":"Северная связь","initials":"СС","palette":"blue","phone":"+7 (000) 000-00-00","hours":"По будням"},
            "revision":1,"grant_seconds":30,"report_days":1,"allowed_clients":[env!("CARGO_PKG_VERSION")]
        })).unwrap()
    }

    #[test]
    fn only_a_canonical_origin_or_the_exact_loopback_lab_is_accepted() {
        let target = address(" https://care.example.org/ ").unwrap();
        assert_eq!(address("care.example.org").unwrap(), target);
        assert!(address(LOCAL_SERVER).is_ok());
        assert!(address("care.example.org:8443").is_ok());
        for v in [
            "",
            "http://care.example.org",
            "https://care.example.org//",
            "https://care.example.org/?org=a",
            "care.example.org/path",
            "care.example.org:0",
            "care.example.org:443",
            "https://127.0.0.1",
            "localhost",
            "a.localhost",
            "service.local",
            "http://127.0.0.1:8712",
            &format!("https://user@{}", target.host_str().unwrap()),
            "https://care.example.org#other",
            "care.example.org.",
            "https://[::1]",
            "https://care..example.org",
            "а.example.org",
        ] {
            assert!(address(v).is_err(), "{v}");
        }
    }

    #[test]
    fn cached_contact_metadata_is_validated_once_and_not_polled() {
        let mut d = sample();
        assert_eq!(d.profile.greeting, "");
        assert_eq!(d.profile.support_url, "");
        d.profile.logo = Some("A".repeat(49_152));
        d.profile.greeting = "Добрый день!".into();
        d.profile.support_url = "https://care.example.org/help/Guide_v2~1.html".into();
        let correct = address(&d.site.service).unwrap();
        let data = Company::decode(&correct, &serde_json::to_vec(&d).unwrap()).unwrap();
        assert_eq!(data.profile.support_url, d.profile.support_url);
        let id = data.identity();
        assert_eq!(id["revision"], 1);
        assert_eq!(id["installation"], d.installation.to_string());
        assert!(id.to_string().len() < 350);
        for field in ["logo", "phone", "greeting", "support_url", "hours"] {
            assert!(id.get(field).is_none());
        }
    }

    #[test]
    fn refuse_a_different_origin_invalid_values_or_untrusted_pixels() {
        let mut d = sample();
        let correct = address(&d.site.service).unwrap();
        assert!(d.compatible());
        assert!(
            Company::decode(
                &address("other.example.org").unwrap(),
                &serde_json::to_vec(&d).unwrap()
            )
            .is_err()
        );
        let mut v = serde_json::to_value(&d).unwrap();
        for (field, invalid) in [
            ("/profile/phone", json!("номер")),
            ("/profile/greeting", json!("Иное\u{202e} имя")),
            ("/profile/greeting", json!("a".repeat(161))),
            ("/profile/greeting", json!("<img>")),
            ("/profile/support_url", json!("javascript:alert(0)")),
            (
                "/profile/support_url",
                json!("https://test.example.org/../a"),
            ),
            (
                "/profile/support_url",
                json!("https://test.example.org/./a"),
            ),
            (
                "/profile/support_url",
                json!("https://test.example.org:8810"),
            ),
            (
                "/profile/support_url",
                json!("https://test.example.org/?p=1"),
            ),
            ("/profile/support_url", json!("https://localhost")),
            (
                "/profile/support_url",
                json!(format!("https://test.example.org/{}", "a".repeat(220))),
            ),
            ("/profile/name", json!("N\u{202e}ame")),
            ("/profile/initials", json!("a")),
            ("/profile/palette", json!("css")),
            ("/profile/logo", json!("_".repeat(49_152))),
            ("/site/beta", json!(d.site.alpha)),
            ("/site/alpha", json!(LOCAL_SERVER)),
            ("/allowed_clients", json!(["*"])),
            ("/revision", json!(0)),
            ("/grant_seconds", json!(29)),
            ("/report_days", json!(15)),
            ("/installation", json!(Uuid::nil())),
        ] {
            let original = v.pointer_mut(field).unwrap().take();
            *v.pointer_mut(field).unwrap() = invalid;
            assert!(
                Company::decode(&correct, &serde_json::to_vec(&v).unwrap()).is_err(),
                "{field}"
            );
            *v.pointer_mut(field).unwrap() = original;
        }
        d.profile.logo = Some("A".repeat(49_152));
        assert!(Company::decode(&correct, &serde_json::to_vec(&d).unwrap()).is_ok());
        d.allowed_clients = vec!["0.0.0".to_owned()];
        assert!(!d.compatible());
    }

    #[test]
    fn save_atomically_validate_keys_and_reject_downgrades() {
        let home = tempdir().unwrap();
        let p = home.path();
        let mut d = sample();
        let mut book = Companies::read(p).unwrap();
        let key = d.id();
        book.connect(d.clone()).unwrap();
        d.revision = 2;
        d.profile.name = "Север".to_owned();
        assert_eq!(d.id(), key);
        book.connect(d.clone()).unwrap();
        d.revision = 1;
        assert!(book.connect(d.clone()).is_err());
        book.save(p).unwrap();
        let mut read = Companies::read(p).unwrap();
        assert!(read.forget(&key).is_err());
        assert_eq!(read.current().unwrap().revision, 2);
        read.select(None).unwrap();
        read.save(p).unwrap();
        for _ in 1..MAX_COMPANIES {
            read.connect(sample()).unwrap();
        }
        assert!(matches!(read.connect(sample()), Err(Fault::CompanyLimit)));
        read.save(p).unwrap();
        read.entries.get_mut(&key).unwrap().installation = Uuid::new_v4();
        fs::write(
            p.join("companies/index.json"),
            serde_json::to_vec(&read).unwrap(),
        )
        .unwrap();
        assert!(Companies::read(p).is_err());
        assert!(Companies::history(p, Some("../a")).is_err());
        assert!(Companies::history(p, Some(&"x".repeat(64))).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn never_use_symbolic_links_for_an_inactive_history_or_index() {
        use std::os::unix::fs::symlink;
        let home = tempdir().unwrap();
        let p = home.path();
        let key = sample().id();
        let file = Companies::history(p, Some(&key)).unwrap();
        symlink(p.join("missing"), file).unwrap();
        assert!(Companies::history(p, Some(&key)).is_err());
        symlink(p.join("missing"), p.join("companies/index.json")).unwrap();
        assert!(Companies::read(p).is_err());
        assert!(Companies::default().save(p).is_err());
    }
}
