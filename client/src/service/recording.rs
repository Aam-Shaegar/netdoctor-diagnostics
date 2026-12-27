use super::{Clock, EpisodeStore, InterfaceSource, MeasurementSource};
use crate::domain::*;
use serde::{Deserialize, Serialize};
use uuid::Uuid;

pub const MAX_INTERVALS: usize = 32;
pub const MAX_MARKS: usize = 30;
pub const SAMPLE_PERIOD: u64 = 2 * SECOND;
pub const BACKGROUND_PERIOD: u64 = 30 * SECOND;
pub const RING_MS: u64 = 10 * 60 * SECOND;
pub const MARK_RADIUS: u64 = 60 * SECOND;
pub const LOAD_BYTES: u32 = 262_144;
pub const BLOCK_BYTES: u32 = 32_768;
pub const MAX_LIGHT_BYTES: u64 = 32_000;

pub fn detected_sleep(before: Option<u64>, after: Option<u64>) -> Option<bool> {
    Some(before?.abs_diff(after?) >= 100)
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BeginSession {
    pub symptom: Symptom,
    pub background: bool,
    pub duration_secs: u64,
    pub budget_kb: u32,
    pub radio: bool,
    pub gateway: bool,
}

#[derive(Debug, Clone, Copy)]
pub struct RecordObservation {
    pub at_ms: u64,
    pub gateway: bool,
    pub load: bool,
    pub link: Connection,
    pub suspended_ms: Option<u64>,
}

#[derive(Debug, Clone)]
pub struct Recorder {
    pub session: Session,
    pub settings: BeginSession,
    pub paused: bool,
    pub spent: u64,
    pub load: bool,
    start_ms: u64,
    last_tick: u64,
    last_utc: u64,
    last_suspend: Option<u64>,
}

impl Recorder {
    pub fn begin(
        settings: BeginSession,
        controls: Controls,
        clock: &dyn Clock,
        interface: &mut dyn InterfaceSource,
        store: &mut dyn EpisodeStore,
    ) -> Result<Self> {
        if !(10..=86_400).contains(&settings.duration_secs)
            || !(100..=120_000).contains(&settings.budget_kb)
            || (!settings.background && settings.duration_secs > 600)
        {
            return Err(Fault::Invalid);
        }
        let now = clock.utc_ms();
        let mut session = Session::new(Uuid::new_v4(), now, settings.symptom);
        session.controls = controls;
        session.start(0, interface.connection(settings.radio), Change::Start)?;
        store.purge(now)?;
        store.save(&session)?;
        Ok(Self {
            session,
            settings,
            paused: false,
            spent: 0,
            load: false,
            start_ms: clock.mono_ms(),
            last_tick: 0,
            last_utc: now,
            last_suspend: clock.suspended_ms(),
        })
    }

    pub fn elapsed(&self, clock: &dyn Clock) -> u64 {
        clock.mono_ms().saturating_sub(self.start_ms)
    }

    pub fn period(&self) -> u64 {
        if self.settings.background {
            BACKGROUND_PERIOD
        } else {
            SAMPLE_PERIOD
        }
    }

    pub fn expired(&self, clock: &dyn Clock) -> bool {
        let duration = self.settings.duration_secs * SECOND;
        self.elapsed(clock) >= duration
            || clock.utc_ms().saturating_sub(self.session.utc_ms) >= duration
    }

    pub fn resumed(&self, clock: &dyn Clock) -> bool {
        detected_sleep(self.last_suspend, clock.suspended_ms()) == Some(true)
    }

    pub fn authorize_load(&mut self) -> Result<()> {
        if self.paused
            || self.settings.background
            || self.settings.symptom == Symptom::Call
            || self.session.current()?.link.medium == Medium::Offline
        {
            return Err(Fault::Invalid);
        }
        self.load = true;
        Ok(())
    }

    pub fn pause(&mut self, clock: &dyn Clock) -> Result<()> {
        let now = self.elapsed(clock);
        self.session.current()?.close(now)?;
        self.load = false;
        self.paused = true;
        Ok(())
    }

    pub fn change(&mut self, clock: &dyn Clock, link: Connection, change: Change) -> Result<()> {
        if self.session.intervals.len() >= MAX_INTERVALS {
            return Err(Fault::Intervals);
        }
        if (self.paused && change != Change::Resume)
            || (!self.paused && change == Change::Resume)
            || (change == Change::Cable && link.medium != Medium::Ethernet)
        {
            return Err(Fault::Invalid);
        }
        let now = self.elapsed(clock);
        self.session.start(now, link, change)?;
        self.paused = false;
        self.load = false;
        self.last_tick = now;
        self.last_utc = clock.utc_ms();
        self.last_suspend = clock.suspended_ms();
        Ok(())
    }

    pub fn mark(&mut self, clock: &dyn Clock) -> Result<()> {
        if self.paused {
            return Err(Fault::Paused);
        }
        let now = self.elapsed(clock);
        let current = self.session.current()?;
        if current.marks_ms.len() >= MAX_MARKS {
            return Err(Fault::Marks);
        }
        current.mark(now)
    }

    pub fn observe(
        &mut self,
        clock: &dyn Clock,
        interface: &mut dyn InterfaceSource,
        source: &mut dyn MeasurementSource,
    ) -> Result<()> {
        if self.paused {
            return Err(Fault::Paused);
        }
        if self.expired(clock) {
            return Err(Fault::Limit);
        }
        let now = self.elapsed(clock);
        let utc = clock.utc_ms();
        let period = self.period();
        let suspended = clock.suspended_ms();
        let sleep = detected_sleep(self.last_suspend, suspended);
        let wake = sleep == Some(true);
        let full = self.session.intervals.len() >= MAX_INTERVALS;
        let previous = self.session.current()?;
        if !wake
            && previous
                .samples
                .last()
                .is_some_and(|s| now < s.at_ms + period)
        {
            return Ok(());
        }
        let old = previous.link;
        let new = interface.connection(self.settings.radio);
        let gap = now
            .saturating_sub(self.last_tick)
            .max(utc.saturating_sub(self.last_utc));
        if wake || gap > 2 * period + 5 * SECOND {
            self.load = false;
            if full {
                return Err(Fault::Intervals);
            }
            let end = previous
                .marks_ms
                .last()
                .copied()
                .unwrap_or(0)
                .max(self.last_tick);
            previous.close(end)?;
            self.change(clock, new, Change::Wake)?;
        } else if old.generation != new.generation || old.medium != new.medium || old.vpn != new.vpn
        {
            self.change(clock, new, Change::Route)?;
        }
        let now = now.max(self.last_tick);
        let load = std::mem::take(&mut self.load);
        let reserve = MAX_LIGHT_BYTES + if load { u64::from(LOAD_BYTES) } else { 0 };
        if self.spent + reserve > u64::from(self.settings.budget_kb) * 1000 {
            return Err(Fault::Limit);
        }
        self.spent += reserve;
        let mut sample = source.measure(RecordObservation {
            at_ms: now,
            gateway: self.settings.gateway,
            load,
            link: new,
            suspended_ms: sleep.and(suspended),
        })?;
        if sample.at_ms != now
            || sample.load_bytes > LOAD_BYTES
            || (!load && (sample.load_bytes > 0 || sample.load_missing.is_some()))
            || (load
                && ((sample.load_bytes < LOAD_BYTES) != sample.load_missing.is_some()
                    || !sample.load_bytes.is_multiple_of(BLOCK_BYTES)))
        {
            return Err(Fault::Invalid);
        }
        if detected_sleep(suspended, clock.suspended_ms()) == Some(true) {
            let skipped = Probe::Absent(Missing::Skipped);
            sample.gateway = if self.settings.gateway {
                skipped
            } else {
                Probe::Absent(Missing::Denied)
            };
            sample.alpha = skipped;
            sample.beta = skipped;
            sample.tcp = skipped;
            sample.dns = skipped;
            sample.health = [Health::Unknown; 2];
        }
        self.session.current()?.record(sample)?;
        if self.settings.background {
            for span in &mut self.session.intervals {
                span.samples.retain(|sample| {
                    now.saturating_sub(sample.at_ms) <= RING_MS
                        || span
                            .marks_ms
                            .iter()
                            .any(|at| sample.at_ms.abs_diff(*at) <= MARK_RADIUS)
                });
            }
        }
        self.last_tick = now;
        self.last_utc = utc;
        if suspended.is_some() {
            self.last_suspend = suspended;
        }
        Ok(())
    }

    pub fn stop(&mut self, clock: &dyn Clock) -> Result<()> {
        self.load = false;
        if self.paused {
            self.session.finished = true;
            return Ok(());
        }
        self.session.finish(self.elapsed(clock))
    }
}
