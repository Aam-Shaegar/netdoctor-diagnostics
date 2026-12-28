mod delivery;
pub use delivery::*;
mod diagnosis;
mod statistics;

pub use diagnosis::*;
use serde::{Deserialize, Serialize};
pub use statistics::*;
use uuid::Uuid;

pub const SECOND: u64 = 1_000;
pub const HOUR: u64 = 3_600 * SECOND;
pub const LOCAL_TTL: u64 = 24 * HOUR;
pub use netdoctor_release::PROFILE_SCHEMA;
pub const RULESET: &str = "rules.v5";
pub const MAX_CONTIGUOUS_MS: u64 = 45 * SECOND;
pub const HEALTH_TTL_MS: u64 = 45 * SECOND;
pub const SLOW_MS: u32 = 250;
pub const CONFIDENCE_THRESHOLD: f32 = 0.90;
pub const FEATURE_SCHEMA: &str = "diagnose.v1";

#[derive(Debug, thiserror::Error)]
pub enum Fault {
    #[error("Проверьте параметры сеанса и порядок событий")]
    Invalid,
    #[error("Сеанс уже завершён или не найден")]
    NotFound,
    #[error("Для отправки нужны предварительный просмотр и ваше разрешение")]
    Consent,
    #[error("Код недействителен. Запросите новый код в поддержке")]
    Grant,
    #[error("Сервис временно недоступен. Данные остались на устройстве")]
    Unavailable,
    #[error("Не удалось открыть локальную историю. Проверьте права и свободное место")]
    Storage,
    #[error("Достигнут лимит трафика. Измерения остановлены")]
    Limit,
    #[error("Уже записаны 32 интервала. Завершите проверку и начните новый сеанс")]
    Intervals,
    #[error("В этом интервале уже 30 отметок. Можно начать повторную проверку")]
    Marks,
    #[error("Сбор приостановлен. Возобновите сеанс для новой отметки")]
    Paused,
    #[error(
        "Есть ожидающая отправка этого сеанса или очередь заполнена. Проверьте раздел «Приватность»"
    )]
    Queue,
    #[error("Профиль занят. Закройте уже запущенное приложение")]
    Active,
    #[error("Нет доступа к ключу отправки. Проверьте системное хранилище ключей")]
    Key,
    #[error("Не удалось подтвердить действие на сервере. Проверьте связь и повторите запрос")]
    Remote,
    #[error(
        "Не удалось подтвердить прежнего получателя. Повтор остановлен. Уточните статус у поддержки по номеру заявки"
    )]
    Recipient,
    #[error("Введите адрес кабинета компании с HTTPS, без пути и параметров")]
    CompanyAddress,
    #[error("Компания не опубликовала совместимый профиль. Проверьте адрес у поддержки")]
    CompanyProfile,
    #[error(
        "Сначала завершите проверку и дождитесь отправки или отмените её в разделе «Приватность»"
    )]
    CompanyBusy,
    #[error("Сначала удалите историю этой компании и завершите работу с её отправками")]
    CompanyInUse,
    #[error("В списке нет свободного места. Удалите ненужные подключения")]
    CompanyLimit,
    #[error("Для этой сборки издатель закрепил адреса диагностики")]
    CompanyFixed,
    #[error(
        "Не удалось открыть список компаний. Перезапустите приложение или восстановите локальный профиль из резервной копии"
    )]
    CompanyDirectory,
    #[error("Компания не принимает отчёты этой версии. Обратитесь за обновлением приложения")]
    CompanyVersion,
}

pub type Result<T> = std::result::Result<T, Fault>;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Medium {
    Wifi,
    Ethernet,
    Mobile,
    Offline,
    Other,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Missing {
    Denied,
    Unsupported,
    NoRoute,
    Instrument,
    Skipped,
    Budget,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Probe {
    Hit(u32),
    Timeout,
    Absent(Missing),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Health {
    Up,
    Down,
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct Connection {
    pub medium: Medium,
    pub vpn: Option<bool>,
    pub radio_dbm: std::result::Result<i16, Missing>,
    pub generation: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Change {
    Start,
    Route,
    Wake,
    Resume,
    Cable,
    Near,
    Retest,
    AfterFix,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Symptom {
    Call,
    Slow,
    Disconnect,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct Sample {
    pub at_ms: u64,
    pub gateway: Probe,
    pub alpha: Probe,
    pub beta: Probe,
    pub dns: Probe,
    #[serde(default = "unmeasured")]
    pub tcp: Probe,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub load_missing: Option<Missing>,
    pub health: [Health; 2],
    pub load_bytes: u32,
}

fn unmeasured() -> Probe {
    Probe::Absent(Missing::Skipped)
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Interval {
    pub start_ms: u64,
    pub end_ms: Option<u64>,
    pub link: Connection,
    pub change: Change,
    pub samples: Vec<Sample>,
    pub marks_ms: Vec<u64>,
}

#[derive(Debug, Default, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Controls {
    #[default]
    Unknown,
    Local,
    External,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Session {
    #[serde(default)]
    pub controls: Controls,
    pub id: Uuid,
    pub utc_ms: u64,
    pub symptom: Symptom,
    pub intervals: Vec<Interval>,
    pub finished: bool,
    pub synthetic: bool,
}

impl Session {
    pub fn new(id: Uuid, utc_ms: u64, symptom: Symptom) -> Self {
        Self {
            id,
            utc_ms,
            symptom,
            intervals: Vec::new(),
            finished: false,
            synthetic: false,
            controls: Controls::Unknown,
        }
    }

    pub fn can_diagnose(&self) -> bool {
        self.synthetic || self.controls == Controls::External
    }

    pub fn expires_ms(&self) -> Result<u64> {
        let offset = if self.synthetic {
            0
        } else {
            self.intervals
                .last()
                .map_or(0, |span| span.end_ms.unwrap_or_else(|| span.latest()))
                .min(LOCAL_TTL)
        };
        self.utc_ms
            .checked_add(offset)
            .and_then(|end| end.checked_add(LOCAL_TTL))
            .ok_or(Fault::Invalid)
    }

    pub fn start(&mut self, now: u64, link: Connection, change: Change) -> Result<()> {
        if self.finished || self.intervals.is_empty() != (change == Change::Start) {
            return Err(Fault::Invalid);
        }
        if let Some(last) = self.intervals.last_mut() {
            last.close(now)?;
        }
        self.intervals.push(Interval {
            start_ms: now,
            end_ms: None,
            link,
            change,
            samples: Vec::new(),
            marks_ms: Vec::new(),
        });
        Ok(())
    }

    pub fn current(&mut self) -> Result<&mut Interval> {
        self.intervals
            .last_mut()
            .filter(|i| i.end_ms.is_none())
            .ok_or(Fault::NotFound)
    }

    pub fn finish(&mut self, now: u64) -> Result<()> {
        self.current()?.close(now)?;
        self.finished = true;
        Ok(())
    }
}

impl Interval {
    fn latest(&self) -> u64 {
        self.samples
            .last()
            .map_or(self.start_ms, |s| s.at_ms)
            .max(*self.marks_ms.last().unwrap_or(&self.start_ms))
    }

    pub fn close(&mut self, now: u64) -> Result<()> {
        if now < self.end_ms.unwrap_or(self.latest()) {
            return Err(Fault::Invalid);
        }
        self.end_ms.get_or_insert(now);
        Ok(())
    }

    pub fn record(&mut self, sample: Sample) -> Result<()> {
        if self.end_ms.is_some()
            || sample.at_ms < self.latest()
            || self
                .samples
                .last()
                .is_some_and(|last| last.at_ms == sample.at_ms)
        {
            return Err(Fault::Invalid);
        }
        self.samples.push(sample);
        Ok(())
    }

    pub fn mark(&mut self, now: u64) -> Result<()> {
        if self.end_ms.is_some() || now < self.latest() {
            return Err(Fault::Invalid);
        }
        if self.marks_ms.last() != Some(&now) {
            self.marks_ms.push(now);
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Summary {
    pub session: Uuid,
    pub hour_utc: u64,
    pub symptom: Symptom,
    pub schema: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rules: Option<String>,
    pub intervals: Vec<WindowStats>,
    pub first: Advice,
    pub refined: Option<Advice>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case", tag = "status")]
pub enum Prediction {
    Disabled,
    Expired,
    Incompatible,
    Insufficient,
    Failed,
    Scored {
        version: String,
        cause: Cause,
        confidence: f32,
        shadow: bool,
    },
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Decision {
    pub session: Uuid,
    pub synthetic: bool,
    pub input_sha256: String,
    pub client: String,
    pub schema: String,
    pub rules: String,
    pub model: Option<String>,
    pub first: Advice,
    pub refined: Option<Advice>,
    pub predictions: Vec<Prediction>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct RecordedDecision {
    pub evaluated_ms: u64,
    pub result: Decision,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Permission {
    pub support: bool,
    pub training: bool,
    pub expires_ms: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Receipt {
    pub id: Uuid,
    pub expires_ms: u64,
    pub status: String,
}
