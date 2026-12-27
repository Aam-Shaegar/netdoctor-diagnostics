use netdoctor::{domain::*, example::replay_e8, service::*};
use std::cell::Cell;
use uuid::Uuid;

struct Time(u64);

impl Clock for Time {
    fn mono_ms(&self) -> u64 {
        self.0
    }
    fn utc_ms(&self) -> u64 {
        HOUR + self.0
    }
}

struct Link(Medium);
impl InterfaceSource for Link {
    fn connection(&mut self, radio: bool) -> Connection {
        Connection {
            medium: self.0,
            generation: 1,
            vpn: Some(false),
            radio_dbm: if radio { Ok(-61) } else { Err(Missing::Denied) },
        }
    }
}

struct Source;
impl MeasurementSource for Source {
    fn measure(&mut self, request: RecordObservation) -> Result<Sample> {
        Ok(Sample {
            at_ms: request.at_ms,
            gateway: Probe::Absent(Missing::Skipped),
            alpha: Probe::Hit(16),
            beta: Probe::Hit(19),
            dns: Probe::Hit(5),
            tcp: Probe::Hit(8),
            load_missing: None,
            health: [Health::Up; 2],
            load_bytes: if request.load { LOAD_BYTES } else { 0 },
        })
    }
}

struct Offline;
impl LocalPredictor for Offline {
    fn predict(&self, _: &WindowStats, _: Option<&WindowStats>, _: u64) -> Prediction {
        Prediction::Expired
    }
}

#[derive(Default)]
struct Memory(Vec<Session>);
impl EpisodeStore for Memory {
    fn save(&mut self, session: &Session) -> Result<()> {
        self.delete(session.id)?;
        self.0.push(session.clone());
        Ok(())
    }
    fn list(&self, now: u64) -> Result<Vec<Session>> {
        Ok(self
            .0
            .iter()
            .filter(|s| s.expires_ms().is_ok_and(|at| at > now))
            .cloned()
            .collect())
    }
    fn find(&self, id: Uuid, now: u64) -> Result<Session> {
        self.list(now)?
            .into_iter()
            .find(|s| s.id == id)
            .ok_or(Fault::NotFound)
    }
    fn delete(&mut self, id: Uuid) -> Result<()> {
        self.0.retain(|s| s.id != id);
        Ok(())
    }
    fn purge(&mut self, now: u64) -> Result<usize> {
        let n = self.0.len();
        self.0 = self.list(now)?;
        Ok(n - self.0.len())
    }
}

struct Sender(Cell<u32>);
impl ReportSender for Sender {
    fn origin(&self) -> &str {
        "https://service.example.org/"
    }

    fn send(&self, _: &Envelope) -> Result<Receipt> {
        self.0.set(self.0.get() + 1);
        Err(Fault::Unavailable)
    }
    fn locate(&self, _: Uuid, _: &str) -> Result<Receipt> {
        Err(Fault::Unavailable)
    }
    fn abort(&self, _: Uuid, _: &str) -> Result<()> {
        Err(Fault::Unavailable)
    }
    fn revoke(&self, _: Uuid, _: &str, _: bool) -> Result<()> {
        Err(Fault::Unavailable)
    }
}

fn settings() -> BeginSession {
    BeginSession {
        symptom: Symptom::Slow,
        background: false,
        duration_secs: 180,
        budget_kb: 3200,
        radio: false,
        gateway: false,
    }
}

fn start() -> Recorder {
    Recorder::begin(
        settings(),
        &Time(0),
        &mut Link(Medium::Wifi),
        &mut Memory::default(),
    )
    .unwrap()
}

fn explain(session: &Session) -> Explanation {
    ExplainEpisode {
        predictor: Some(&Offline),
        utc_ms: HOUR,
        recommendations: true,
    }
    .run(session)
    .unwrap()
}

#[test]
fn nd04_nd05_sleep_cancels_load() {
    let mut r = start();
    r.observe(&Time(0), &mut Link(Medium::Wifi), &mut Source)
        .unwrap();
    r.authorize_load().unwrap();
    r.observe(&Time(30_000), &mut Link(Medium::Mobile), &mut Source)
        .unwrap();
    r.stop(&Time(31_000)).unwrap();
    let result = explain(&r.session);
    let spans = result.summary.intervals;
    assert_eq!(spans.len(), 2);
    assert_eq!(spans[0].duration_ms, 0);
    assert_eq!(spans[0].radio_missing, Some(Missing::Denied));
    assert_eq!(spans[1].change, Change::Wake);
    assert_eq!(spans[1].load_bytes, 0);
    assert_eq!(spans[1].alpha.missed, 0);
    assert_eq!(spans[1].alpha.attempts, 1);
}

#[test]
fn nd06_stable_replay_offline() {
    let mut r = start();
    let mut s = r.clone();
    for run in [&mut r, &mut s] {
        run.observe(&Time(0), &mut Link(Medium::Wifi), &mut Source)
            .unwrap();
        run.mark(&Time(25)).unwrap();
        run.stop(&Time(125)).unwrap();
    }
    let one = explain(&r.session);
    assert_eq!(one, explain(&s.session));
    assert_eq!(one.summary.intervals[0].marks_ms, vec![25]);
    assert!(one.summary.first.model.is_none());
    assert_eq!(one.predictions, [Prediction::Expired]);
}

#[test]
fn nd07_no_consent_or_expired_no_send() {
    let sender = Sender(Cell::new(0));
    let service = ShareReport {
        sender: &sender,
        utc_ms: 660_000,
    };
    let mut body = Envelope {
        key: Uuid::new_v4(),
        code: "X".repeat(12),
        permission: Permission {
            support: false,
            training: true,
            expires_ms: 600_000,
        },
        summary: explain(&replay_e8(0).unwrap()).summary,
        revoke_key: Uuid::new_v4().simple().to_string(),
    };
    assert!(matches!(service.run(&body), Err(Fault::Consent)));
    body.permission.support = true;
    assert!(matches!(service.run(&body), Err(Fault::Grant)));
    assert_eq!(sender.0.get(), 0);
    body.permission.expires_ms = 680_000;
    assert!(matches!(service.run(&body), Err(Fault::Unavailable)));
    assert_eq!(sender.0.get(), 1);
}

#[test]
fn pause_repeat_duration_and_call_guard() {
    let mut r = start();
    r.pause(&Time(10)).unwrap();
    assert!(r.mark(&Time(12)).is_err());
    r.change(
        &Time(20),
        Link(Medium::Wifi).connection(false),
        Change::Resume,
    )
    .unwrap();
    assert!(r.expired(&Time(180_000)));
    r.settings.symptom = Symptom::Call;
    assert!(r.authorize_load().is_err());
    r.settings.symptom = Symptom::Slow;
    r.settings.background = true;
    assert!(r.authorize_load().is_err());
}

#[test]
fn keep_only_recent_and_marked_background_samples() {
    let mut r = start();
    r.settings.background = true;
    r.settings.duration_secs = 3600;
    for tick in 0..50 {
        let clock = Time(tick * BACKGROUND_PERIOD);
        r.observe(&clock, &mut Link(Medium::Wifi), &mut Source)
            .unwrap();
        if tick == 6 {
            r.mark(&clock).unwrap();
        }
    }
    let samples = &r.session.intervals[0].samples;
    assert_eq!(samples[0].at_ms, 4 * BACKGROUND_PERIOD);
    assert_eq!(samples[4].at_ms, 8 * BACKGROUND_PERIOD);
    assert_eq!(samples[5].at_ms, 29 * BACKGROUND_PERIOD);
    assert_eq!(samples.len(), 26);
}

#[test]
fn refuse_load_over_budget_before_request() {
    let mut r = start();
    r.settings.budget_kb = 100;
    r.authorize_load().unwrap();
    assert!(matches!(
        r.observe(&Time(0), &mut Link(Medium::Wifi), &mut Source),
        Err(Fault::Limit)
    ));
    assert_eq!(r.spent, 0);
    assert!(r.session.intervals[0].samples.is_empty());
}
