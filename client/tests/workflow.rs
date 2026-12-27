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
    fn suspended_ms(&self) -> Option<u64> {
        Some(0)
    }
}

struct AfterSleep(u64, u64);
impl Clock for AfterSleep {
    fn mono_ms(&self) -> u64 {
        self.0
    }
    fn utc_ms(&self) -> u64 {
        HOUR + self.0
    }
    fn suspended_ms(&self) -> Option<u64> {
        Some(self.1)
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
        Controls::External,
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
fn short_sleep_on_the_same_route_does_not_spend_prior_permission() {
    let mut r = start();
    r.observe(&Time(0), &mut Link(Medium::Wifi), &mut Source)
        .unwrap();
    r.authorize_load().unwrap();
    r.observe(&AfterSleep(2000, 350), &mut Link(Medium::Wifi), &mut Source)
        .unwrap();
    assert_eq!(r.session.intervals.len(), 2);
    assert_eq!(r.session.intervals[1].change, Change::Wake);
    assert_eq!(r.session.intervals[0].end_ms, Some(0));
    assert_eq!(r.session.intervals[1].samples[0].load_bytes, 0);
    r.authorize_load().unwrap();
    r.observe(&AfterSleep(4000, 351), &mut Link(Medium::Wifi), &mut Source)
        .unwrap();
    assert_eq!(r.session.intervals.len(), 2);
    assert_eq!(r.session.intervals[1].samples[1].load_bytes, LOAD_BYTES);
}

#[test]
fn sleep_is_checked_before_the_next_sample_and_without_wall_time() {
    assert_eq!(detected_sleep(Some(1000), Some(1099)), Some(false));
    assert_eq!(detected_sleep(Some(1000), Some(1100)), Some(true));
    assert_eq!(detected_sleep(Some(400), Some(200)), Some(true));
    assert_eq!(detected_sleep(None, Some(0)), None);
    assert_eq!(detected_sleep(Some(0), None), None);
    let mut r = start();
    let mut interface = Link(Medium::Wifi);
    r.observe(&Time(0), &mut interface, &mut Source).unwrap();
    r.authorize_load().unwrap();
    let now = AfterSleep(2, 330);
    assert!(r.resumed(&now));
    r.observe(&now, &mut interface, &mut Source).unwrap();
    assert_eq!(r.session.intervals[1].samples[0].at_ms, 2);
    assert_eq!(r.session.intervals[1].samples[0].load_bytes, 0);
    assert!(!r.resumed(&now));
}

#[test]
fn a_full_mark_list_still_allows_measurement_and_stop() {
    let mut r = start();
    for index in 0..MAX_MARKS {
        r.mark(&Time(index as u64)).unwrap();
    }
    assert!(matches!(r.mark(&Time(500)), Err(Fault::Marks)));
    r.observe(&Time(700), &mut Link(Medium::Wifi), &mut Source)
        .unwrap();
    r.stop(&Time(702)).unwrap();
    assert!(r.session.finished);
    assert_eq!(r.session.intervals[0].marks_ms.len(), MAX_MARKS);
}

#[test]
fn last_interval_can_be_stopped_after_a_wake() {
    let mut r = start();
    let mut source = Link(Medium::Wifi);
    for index in 1..MAX_INTERVALS {
        r.change(
            &Time(index as u64),
            source.connection(false),
            Change::Retest,
        )
        .unwrap();
    }
    r.authorize_load().unwrap();
    assert!(matches!(
        r.observe(&Time(30_000), &mut source, &mut Source),
        Err(Fault::Intervals)
    ));
    r.stop(&Time(30_001)).unwrap();
    assert!(r.session.finished);
    assert!(!r.load);
    assert_eq!(r.session.intervals.len(), MAX_INTERVALS);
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

#[test]
fn sleep_during_an_attempt_never_counts_as_network_loss() {
    struct During(Cell<u64>);
    impl Clock for During {
        fn mono_ms(&self) -> u64 {
            20
        }
        fn utc_ms(&self) -> u64 {
            HOUR + 20
        }
        fn suspended_ms(&self) -> Option<u64> {
            Some(self.0.get())
        }
    }
    struct TimedOut<'a>(&'a During);
    impl MeasurementSource for TimedOut<'_> {
        fn measure(&mut self, req: RecordObservation) -> Result<Sample> {
            self.0.0.set(20_000);
            let mut sample = Source.measure(req)?;
            sample.alpha = Probe::Timeout;
            sample.beta = Probe::Timeout;
            sample.dns = Probe::Timeout;
            sample.tcp = Probe::Timeout;
            Ok(sample)
        }
    }
    let mut r = start();
    let mut links = Link(Medium::Wifi);
    let time = During(Cell::new(0));
    r.observe(&time, &mut links, &mut TimedOut(&time)).unwrap();
    let first = WindowStats::from(&r.session.intervals[0]);
    assert_eq!(first.alpha.attempts, 0);
    assert_eq!(first.alpha.missing["skipped"], 1);
    assert_eq!(first.gateway.missing["denied"], 1);
    assert_eq!(first.beta.loss, None);
    assert_eq!(first.dns.missed, 0);
    assert_eq!(first.tcp.unwrap().loss, None);
    assert_eq!(first.health, [Health::Unknown; 2]);
    assert!(r.resumed(&time));
    r.observe(&time, &mut Link(Medium::Mobile), &mut Source)
        .unwrap();
    assert_eq!(r.session.intervals[1].change, Change::Wake);
    assert_eq!(r.session.intervals[1].link.medium, Medium::Mobile);
}

#[test]
fn interrupted_load_counts_only_the_blocks_received() {
    struct Interrupted;
    impl MeasurementSource for Interrupted {
        fn measure(&mut self, req: RecordObservation) -> Result<Sample> {
            assert!(req.load);
            let mut sample = Source.measure(req)?;
            sample.load_bytes = 32768;
            sample.load_missing = Some(Missing::Skipped);
            Ok(sample)
        }
    }
    let mut r = start();
    r.authorize_load().unwrap();
    let mut links = Link(Medium::Wifi);
    r.observe(&Time(0), &mut links, &mut Interrupted).unwrap();
    r.observe(&Time(2000), &mut links, &mut Source).unwrap();
    assert!(!r.load);
    let stats = WindowStats::from(&r.session.intervals[0]);
    assert_eq!(stats.load_bytes, 32768);
    assert_eq!(stats.load_failures, 1);
    assert_eq!(r.spent, 2 * MAX_LIGHT_BYTES + u64::from(LOAD_BYTES));
}

#[test]
fn a_comparison_cannot_skip_a_resume_or_an_unrelated_route() {
    let mut session = replay_e8(0).unwrap();
    let mut crossed = session.intervals[1].clone();
    crossed.samples.clear();
    crossed.end_ms = Some(crossed.start_ms);
    crossed.change = Change::Wake;
    session.intervals.insert(1, crossed);
    let result = explain(&session).summary;
    assert_eq!(result.first.cause, Some(Cause::Wireless));
    assert_ne!(result.refined.unwrap().evidence, Evidence::CableStable);
    session.intervals[1].change = Change::Resume;
    assert_ne!(
        explain(&session).summary.refined.unwrap().cause,
        Some(Cause::Wireless)
    );
    session.intervals[1].change = Change::Route;
    assert_eq!(
        explain(&session).summary.refined.unwrap().evidence,
        Evidence::CableStable
    );
    session.intervals[1].link.medium = Medium::Mobile;
    assert_ne!(
        explain(&session).summary.refined.unwrap().evidence,
        Evidence::CableStable
    );
}
