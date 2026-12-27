use super::{
    Change, HEALTH_TTL_MS, Health, Interval, MAX_CONTIGUOUS_MS, Medium, Missing, Probe, SLOW_MS,
    Sample,
};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Series {
    pub attempts: u32,
    pub missed: u32,
    pub loss: Option<f64>,
    pub median_ms: Option<f64>,
    pub p95_ms: Option<u32>,
    pub spread_ms: Option<u32>,
    pub missing: BTreeMap<String, u32>,
}

fn series(samples: &[Sample], probe: fn(&Sample) -> Probe) -> Series {
    let mut hits = Vec::new();
    let mut missed = 0;
    let mut missing = BTreeMap::new();
    for sample in samples {
        match probe(sample) {
            Probe::Hit(ms) => hits.push(ms),
            Probe::Timeout => missed += 1,
            Probe::Absent(reason) => {
                *missing.entry(reason.code().to_owned()).or_default() += 1;
            }
        }
    }
    hits.sort_unstable();
    let n = hits.len();
    let attempts = n as u32 + missed;
    let quantile = |percent: usize| (n > 0).then(|| hits[(n * percent).div_ceil(100) - 1]);
    let median_ms = (n > 0).then(|| (f64::from(hits[(n - 1) / 2]) + f64::from(hits[n / 2])) / 2.0);
    Series {
        attempts,
        missed,
        loss: (attempts > 0).then(|| f64::from(missed) / f64::from(attempts)),
        median_ms,
        p95_ms: quantile(95),
        spread_ms: quantile(95).zip(quantile(5)).map(|(hi, lo)| hi - lo),
        missing,
    }
}

impl Missing {
    pub fn code(self) -> &'static str {
        match self {
            Self::Denied => "denied",
            Self::Unsupported => "unsupported",
            Self::NoRoute => "no_route",
            Self::Instrument => "instrument",
            Self::Skipped => "skipped",
            Self::Budget => "budget",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct WindowStats {
    pub start_ms: u64,
    pub duration_ms: u64,
    pub medium: Medium,
    pub vpn: Option<bool>,
    pub radio_dbm: Option<i16>,
    pub radio_missing: Option<Missing>,
    pub change: Change,
    pub marks_ms: Vec<u64>,
    pub gateway: Series,
    pub alpha: Series,
    pub beta: Series,
    pub dns: Series,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tcp: Option<Series>,
    #[serde(default, skip_serializing_if = "zero")]
    pub load_failures: u32,
    pub health: [Health; 2],
    pub simultaneous: Option<f64>,
    pub load_bytes: u64,
    pub deviation_ms: Option<u64>,
}

fn zero(value: &u32) -> bool {
    *value == 0
}

fn health_during(interval: &Interval) -> [Health; 2] {
    let at = match interval.marks_ms.last() {
        Some(mark) => interval
            .samples
            .iter()
            .rev()
            .find(|s| s.at_ms <= *mark)
            .filter(|s| mark - s.at_ms < HEALTH_TTL_MS),
        None => interval.samples.last(),
    };
    let mut health = at.map_or([Health::Unknown; 2], |s| s.health);
    for sample in &interval.samples {
        for (i, probe) in [sample.alpha, sample.beta].into_iter().enumerate() {
            if matches!(probe, Probe::Timeout | Probe::Absent(Missing::Instrument))
                || matches!(probe, Probe::Hit(ms) if ms > SLOW_MS)
            {
                health[i] = match (health[i], sample.health[i]) {
                    (Health::Down, _) | (_, Health::Down) => Health::Down,
                    (Health::Unknown, _) | (_, Health::Unknown) => Health::Unknown,
                    _ => Health::Up,
                };
            }
        }
    }
    health
}

impl From<&Interval> for WindowStats {
    fn from(interval: &Interval) -> Self {
        let samples = &interval.samples;
        let mut comparable = 0;
        let mut shared = 0;
        for s in samples {
            if !matches!(s.gateway, Probe::Absent(_)) && !matches!(s.alpha, Probe::Absent(_)) {
                comparable += 1;
                if s.gateway == Probe::Timeout && s.alpha == Probe::Timeout {
                    shared += 1;
                }
            }
        }
        let deviation_ms = samples.windows(12).find_map(|window| {
            if window
                .windows(2)
                .any(|p| p[1].at_ms.saturating_sub(p[0].at_ms) > MAX_CONTIGUOUS_MS)
            {
                return None;
            }
            let baseline = series(&window[..9], |s| s.alpha);
            if baseline.attempts - baseline.missed < 5 {
                return None;
            }
            let normal = baseline.median_ms?;
            window[9..]
                .iter()
                .all(|s| match s.alpha {
                    Probe::Hit(ms) => f64::from(ms) > (normal * 3.0).max(100.0),
                    Probe::Timeout => true,
                    Probe::Absent(_) => false,
                })
                .then_some(window[9].at_ms)
        });
        Self {
            start_ms: interval.start_ms,
            duration_ms: interval.end_ms.unwrap_or_else(|| interval.latest()) - interval.start_ms,
            medium: interval.link.medium,
            vpn: interval.link.vpn,
            radio_dbm: interval.link.radio_dbm.ok(),
            radio_missing: interval.link.radio_dbm.err(),
            change: interval.change,
            marks_ms: interval.marks_ms.clone(),
            gateway: series(samples, |s| s.gateway),
            alpha: series(samples, |s| s.alpha),
            beta: series(samples, |s| s.beta),
            dns: series(samples, |s| s.dns),
            tcp: Some(series(samples, |s| s.tcp)),
            load_failures: samples.iter().filter(|s| s.load_missing.is_some()).count() as u32,
            health: health_during(interval),
            simultaneous: (comparable > 0).then(|| f64::from(shared) / f64::from(comparable)),
            load_bytes: samples.iter().map(|s| u64::from(s.load_bytes)).sum(),
            deviation_ms,
        }
    }
}
