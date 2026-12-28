mod company;
use crate::adapters::company::Companies;
use crate::adapters::registry::{Control, Registry};
use crate::adapters::seal::LocalKey;
use crate::adapters::support::Support;
use crate::adapters::{DeviceClock, Probes, SystemInterface};
use crate::domain::*;
use crate::example::replay_e8;
use crate::ports::{DecisionStore, DeliveryStore};
use crate::repository::LocalDb;
use crate::service::*;
use crate::transport::Request;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::path::Path;
use uuid::Uuid;

pub struct Desktop {
    home: std::path::PathBuf,
    companies: Companies,
    directory_error: bool,
    offer: Option<company::Offer>,
    support: Support,
    key: LocalKey,
    preview: Option<(Uuid, u64, Summary)>,
    retry_ms: Option<u64>,
    registry: std::path::PathBuf,
    clock: DeviceClock,
    interface: SystemInterface,
    probes: Probes,
    db: LocalDb,
    active: Option<Recorder>,
    last: Option<Uuid>,
    problem: Option<String>,
    revision: u32,
    due_ms: u64,
    maintenance_ms: u64,
}

impl Desktop {
    pub fn open(path: &Path) -> Result<Self> {
        Self::with_key(path, LocalKey::platform(path.join("queue.key")))
    }

    pub fn portable(path: &Path) -> Result<Self> {
        Self::with_key(path, LocalKey::PrivateFile(path.join("queue.key")))
    }

    fn with_key(path: &Path, key: LocalKey) -> Result<Self> {
        std::fs::create_dir_all(path).map_err(|_| Fault::Storage)?;
        let clock = DeviceClock::default();
        let interface = SystemInterface::default();
        let load = || {
            let companies = if Probes::fixed() {
                Companies::default()
            } else {
                Companies::read(path)?
            };
            let (probes, support) = Probes::connect(&interface, companies.current())?;
            let db = LocalDb::open(&Companies::history(path, companies.active())?)?;
            Ok::<_, Fault>((companies, probes, support, db, false))
        };
        let (companies, probes, support, mut db, directory_error) = match load() {
            Ok(loaded) => loaded,
            Err(error) if Probes::fixed() => return Err(error),
            Err(_) => {
                let (probes, support) = Probes::connect(&interface, None)?;
                (
                    Companies::default(),
                    probes,
                    support,
                    LocalDb::open(&Companies::history(path, None)?)?,
                    true,
                )
            }
        };
        let recovered = db.recover(clock.utc_ms())?;
        Ok(Self {
            home: path.to_path_buf(),
            companies,
            directory_error,
            offer: None,
            support,
            key,
            preview: None,
            retry_ms: (!directory_error).then_some(0),
            registry: path.join("models"),
            clock,
            probes,
            interface,
            db,
            active: None,
            last: None,
            problem: (recovered > 0).then(|| "Прерванная запись сохранена в истории".to_owned()),
            revision: 1,
            due_ms: 0,
            maintenance_ms: 0,
        })
    }

    pub fn seed(&mut self, input: &[(&str, &[u8])]) {
        let install = || -> std::io::Result<()> {
            let temporary = tempfile::tempdir()?;
            for (name, data) in input {
                if !matches!(
                    *name,
                    "manifest.json" | "manifest.sig" | "basic.onnx" | "radio.onnx"
                ) {
                    return Err(std::io::ErrorKind::InvalidInput.into());
                }
                std::fs::write(temporary.path().join(name), data)?;
            }
            Registry {
                root: &self.registry,
                trusted: option_env!("ND_MODEL_PUBLIC_KEY").unwrap_or(""),
                now: self.clock.utc_ms(),
            }
            .install(temporary.path())
            .map_err(|_| std::io::ErrorKind::InvalidData)?;
            Ok(())
        };
        if install().is_err() {
            self.problem =
                Some("Модель недоступна. Сохраняем измерения и используем правила.".into());
        }
    }

    fn delivery(&mut self) -> Delivery<'_> {
        Delivery {
            store: &mut self.db,
            seal: &self.key,
            sender: &self.support,
            now: self.clock.utc_ms(),
        }
    }

    fn schedule(&mut self) -> Result<()> {
        self.retry_ms = self
            .db
            .transfers()?
            .into_iter()
            .filter(|x| x.state == DeliveryState::Queued)
            .map(|x| x.next_ms)
            .min();
        Ok(())
    }

    fn complete(&mut self) -> Result<()> {
        let mut recorder = self.active.clone().ok_or(Fault::NotFound)?;
        recorder.stop(&self.clock)?;
        self.db.save(&recorder.session)?;
        self.last = Some(recorder.session.id);
        self.active = None;
        Ok(())
    }

    fn measure(&mut self) -> Result<()> {
        let Some(recorder) = &mut self.active else {
            return Ok(());
        };
        if recorder.expired(&self.clock) {
            return self.complete();
        }
        let now = self.clock.mono_ms();
        if recorder.paused || (now < self.due_ms && !recorder.resumed(&self.clock)) {
            return Ok(());
        }
        self.due_ms = now + recorder.period();
        self.revision = self.revision.wrapping_add(1);
        match recorder.observe(&self.clock, &mut self.interface, &mut self.probes) {
            Err(error @ (Fault::Limit | Fault::Intervals)) => {
                self.problem = Some(error.to_string());
                return self.complete();
            }
            result => result?,
        }
        self.db.save(&recorder.session)
    }

    pub fn tick(&mut self) -> u64 {
        if let Err(error) = self.measure() {
            self.revision = self.revision.wrapping_add(1);
            self.problem = Some(error.to_string());
            if let Some(record) = &mut self.active
                && !record.paused
                && let Err(failure) = record.pause(&self.clock)
            {
                self.problem = Some(failure.to_string());
            }
        }
        let now = self.clock.mono_ms();
        if now >= self.maintenance_ms {
            self.maintenance_ms = now + 60 * SECOND;
            let utc = self.clock.utc_ms();
            if let Err(error) = self
                .db
                .purge(utc)
                .and_then(|_| self.db.expire(utc))
                .and_then(|_| self.sweep(utc))
            {
                self.revision = self.revision.wrapping_add(1);
                self.problem = Some(error.to_string());
            }
        }
        let utc = self.clock.utc_ms();
        if self.active.is_none()
            && !self.directory_error
            && self.retry_ms.is_some_and(|t| utc >= t)
            && let Err(error) = self.delivery().resume().and_then(|_| self.schedule())
        {
            self.problem = Some(error.to_string());
            self.retry_ms = Some(utc.saturating_add(60 * SECOND));
        }
        if self.active.as_ref().is_some_and(|r| !r.paused) {
            self.due_ms.saturating_sub(now).clamp(200, 1_000)
        } else {
            1_000
        }
    }

    pub fn finished_session(&self) -> Result<Option<Uuid>> {
        if self.problem.is_some() {
            return Err(Fault::Unavailable);
        }
        if self.active.is_some() {
            return Ok(None);
        }
        self.last.map(Some).ok_or(Fault::NotFound)
    }

    fn watch(&self, session: Uuid, revision: u32) -> Value {
        if let Some(record) = &self.active
            && record.session.id == session
            && self.revision == revision
        {
            return json!({"revision":revision,"elapsed_ms":record.elapsed(&self.clock)});
        }
        self.state()
    }

    fn state(&self) -> Value {
        let active = self.active.as_ref().map(|r| {
            json!({
                "session": r.session,
                "settings": r.settings,
                "elapsed_ms": r.elapsed(&self.clock),
                "spent": r.spent,
                "paused": r.paused,
                "load": r.load,
            })
        });
        json!({"revision":self.revision,"lab":self.probes.local_only(),"active":active,"last":self.last,"problem":self.problem,
            "company":self.companies.current().map(|c|c.identity()),"directory_error": self.directory_error,"fixed":Probes::fixed(),"version":env!("CARGO_PKG_VERSION")})
    }

    fn present(&mut self, id: Uuid) -> Result<(Session, Explanation)> {
        let session = self.db.find(id, self.clock.utc_ms())?;
        let model = session.can_diagnose().then(|| {
            Registry {
                root: &self.registry,
                trusted: option_env!("ND_MODEL_PUBLIC_KEY").unwrap_or(""),
                now: self.clock.utc_ms(),
            }
            .load()
        });
        let explain = ExplainEpisode {
            predictor: model.as_ref().map(|value| value as &dyn LocalPredictor),
            utc_ms: self.clock.utc_ms(),
            recommendations: Control::Recommendations.enabled(&self.registry),
        }
        .run(&session)?;
        let input = serde_json::to_vec(&explain.summary.intervals).map_err(|_| Fault::Invalid)?;
        let decision = Decision {
            session: id,
            synthetic: session.synthetic,
            input_sha256: hex::encode(Sha256::digest(input)),
            client: env!("CARGO_PKG_VERSION").to_owned(),
            schema: FEATURE_SCHEMA.to_owned(),
            rules: RULESET.to_owned(),
            model: model
                .as_ref()
                .and_then(|entry| entry.version())
                .map(str::to_owned),
            first: explain.summary.first.clone(),
            refined: explain.summary.refined.clone(),
            predictions: explain.predictions.clone(),
        };
        self.db.record(self.clock.utc_ms(), &decision)?;
        Ok((session, explain))
    }

    fn view(&mut self, id: Uuid) -> Result<Value> {
        let (session, explain) = self.present(id)?;
        Ok(
            json!({"session": session, "summary": explain.summary, "predictions": explain.predictions}),
        )
    }

    pub fn execute(&mut self, input: Request) -> Result<Value> {
        if self.directory_error
            && matches!(
                input,
                Request::Preview { .. }
                    | Request::Share { .. }
                    | Request::Locate { .. }
                    | Request::Withdraw { .. }
            )
        {
            return Err(Fault::CompanyDirectory);
        }
        match input {
            Request::State => return Ok(self.state()),
            Request::Watch { session, revision } => return Ok(self.watch(session, revision)),
            Request::Companies => return Ok(json!(self.companies)),
            Request::CompanyProfile => return Ok(json!(self.companies.current())),
            Request::InspectCompany { address } => return self.inspect_company(&address),
            Request::ConnectCompany { proposal } => self.connect_company(proposal)?,
            Request::SelectCompany { id } => self.select_company(id)?,
            Request::ForgetCompany { id } => self.forget_company(&id)?,
            Request::History => {
                let items = self.db.list(self.clock.utc_ms())?.into_iter()
                    .filter(|s| s.finished)
                    .map(|s| json!({
                        "id": s.id, "utc_ms": s.utc_ms, "symptom": s.symptom, "synthetic": s.synthetic, "controls": s.controls,
                        "duration_ms": s.intervals.last().and_then(|i| i.end_ms),
                        "marks": s.intervals.iter().map(|i| i.marks_ms.len()).sum::<usize>(),
                        "medium": s.intervals.iter().map(|i| i.link.medium).collect::<Vec<_>>(),
                    })).collect::<Vec<_>>();
                return Ok(json!(items));
            }
            Request::Begin { settings } => {
                if self.active.is_some() {
                    return Err(Fault::Invalid);
                }
                self.active = Some(Recorder::begin(
                    settings,
                    self.probes.controls(),
                    &self.clock,
                    &mut self.interface,
                    &mut self.db,
                )?);
                self.due_ms = 0;
                self.problem = None;
                self.last = None;
            }
            Request::Replay => {
                if self.active.is_some() {
                    return Err(Fault::Invalid);
                }
                let session = replay_e8(self.clock.utc_ms())?;
                self.db.save(&session)?;
                self.last = Some(session.id);
                return self.view(session.id);
            }
            Request::Stop => self.complete()?,
            Request::Open { id } => return self.view(id),
            Request::Preview { id } => {
                let (session, explanation) = self.present(id)?;
                if session.synthetic {
                    return Err(Fault::Consent);
                }
                if self.companies.current().is_some_and(|c| !c.compatible()) {
                    return Err(Fault::CompanyVersion);
                }
                if session.controls != self.probes.controls() {
                    return Err(Fault::Recipient);
                }
                let preview = Uuid::new_v4();
                let result = json!({"preview":preview,"summary":explanation.summary,"recipient":self.support.display(),
                    "company":self.companies.current().map(|c|&c.profile.name),"report_days":self.companies.current().map_or(14,|c|c.report_days),
                    "grant_seconds":self.support.lifetime()/SECOND});
                self.preview = Some((preview, self.clock.mono_ms(), explanation.summary));
                return Ok(result);
            }
            Request::Share {
                preview,
                code,
                support,
                training,
            } => {
                let (expected, started, summary) = self.preview.as_ref().ok_or(Fault::Consent)?;
                if *expected != preview
                    || self.clock.mono_ms().saturating_sub(*started) > CODE_LIFETIME
                    || !support
                {
                    return Err(Fault::Consent);
                }
                self.db.find(summary.session, self.clock.utc_ms())?;
                let summary = summary.clone();
                let submitted = self.delivery().enqueue(summary, code, support, training);
                self.schedule()?;
                let item = submitted?;
                self.preview = None;
                return Ok(json!(item));
            }
            Request::Transfers => {
                self.db.expire(self.clock.utc_ms())?;
                return Ok(json!(self.db.transfers()?));
            }
            Request::Locate { id } => return Ok(json!(self.delivery().locate(id)?)),
            Request::Withdraw { id, erase } => {
                let result = self.delivery().withdraw(id, erase);
                self.schedule()?;
                return Ok(json!(result?));
            }
            Request::Delete { id } => {
                if self
                    .preview
                    .as_ref()
                    .is_some_and(|(_, _, s)| s.session == id)
                {
                    self.preview = None;
                }
                if self.active.as_ref().is_some_and(|r| r.session.id == id) {
                    return Err(Fault::Invalid);
                }
                self.db.delete(id)?;
                if self.last == Some(id) {
                    self.last = None;
                }
            }
            command => {
                let mut record = self.active.clone().ok_or(Fault::NotFound)?;
                match command {
                    Request::Mark => record.mark(&self.clock)?,
                    Request::Pause => record.pause(&self.clock)?,
                    Request::Resume => {
                        let link = self.interface.connection(record.settings.radio);
                        record.change(&self.clock, link, Change::Resume)?;
                        self.due_ms = 0;
                        self.problem = None;
                    }
                    Request::AuthorizeLoad => record.authorize_load()?,
                    Request::Compare { change }
                        if matches!(
                            change,
                            Change::Cable | Change::Near | Change::Retest | Change::AfterFix
                        ) =>
                    {
                        let link = self.interface.connection(record.settings.radio);
                        record.change(&self.clock, link, change)?;
                        self.due_ms = 0;
                    }
                    _ => return Err(Fault::Invalid),
                }
                self.db.save(&record.session)?;
                self.active = Some(record);
            }
        }
        self.revision = self.revision.wrapping_add(1);
        Ok(self.state())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn timer_reply_is_independent_of_sample_count() {
        let home = tempdir().unwrap();
        let mut desktop = Desktop::portable(home.path()).unwrap();
        let settings = BeginSession {
            symptom: Symptom::Call,
            background: false,
            duration_secs: 600,
            budget_kb: 5000,
            radio: false,
            gateway: false,
        };
        desktop.execute(Request::Begin { settings }).unwrap();
        let example = replay_e8(desktop.clock.utc_ms()).unwrap();
        let session = example.id;
        let count = example
            .intervals
            .iter()
            .map(|s| s.samples.len())
            .sum::<usize>();
        desktop.active.as_mut().unwrap().session = example;
        let full = serde_json::to_vec(&desktop.state()).unwrap().len();
        let brief = serde_json::to_vec(&desktop.watch(session, desktop.revision))
            .unwrap()
            .len();
        assert!(brief < 60 && full > brief * 100);
        println!("samples={count} state_bytes={full} timer_bytes={brief}");
    }
}
