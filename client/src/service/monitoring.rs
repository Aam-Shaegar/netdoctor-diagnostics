use crate::domain::{HOUR, Medium, Prediction, RecordedDecision, Session};
use serde::Serialize;
use std::collections::{BTreeMap, HashMap};

#[derive(Default, Debug, Serialize)]
pub struct Period {
    pub episodes: u32,
    pub without_radio_on_wifi: u32,
    pub wifi: u32,
    pub missing_gateway: u32,
    pub abstained: u32,
    pub inference: BTreeMap<&'static str, u32>,
}

#[derive(Debug, Serialize)]
pub struct Monitoring {
    pub latest_12h: Period,
    pub preceding_12h: Period,
    pub missing_gateway_delta_pp: Option<f64>,
    pub missing_radio_delta_pp: Option<f64>,
    pub abstention_delta_pp: Option<f64>,
}

fn delta(a: u32, n: u32, b: u32, m: u32) -> Option<f64> {
    (n > 0 && m > 0).then(|| 100.0 * (f64::from(a) / f64::from(n) - f64::from(b) / f64::from(m)))
}

pub fn monitoring(now: u64, sessions: &[Session], decisions: &[RecordedDecision]) -> Monitoring {
    let mut latest = Period::default();
    let mut preceding = Period::default();
    let selected: HashMap<_, _> = decisions
        .iter()
        .filter(|d| d.evaluated_ms <= now && !d.result.synthetic)
        .map(|d| (d.result.session, &d.result))
        .collect();
    for session in sessions
        .iter()
        .filter(|s| s.finished && !s.synthetic && s.can_diagnose())
    {
        let Some(age) = now
            .checked_sub(session.utc_ms)
            .filter(|age| *age < 24 * HOUR)
        else {
            continue;
        };
        let Some(decision) = selected.get(&session.id) else {
            continue;
        };
        let Some(first) = session.intervals.first() else {
            continue;
        };
        let bucket = if age < 12 * HOUR {
            &mut latest
        } else {
            &mut preceding
        };
        bucket.episodes += 1;
        if first.link.medium == Medium::Wifi {
            bucket.wifi += 1;
            bucket.without_radio_on_wifi += u32::from(first.link.radio_dbm.is_err());
        }
        bucket.missing_gateway += u32::from(
            !first
                .samples
                .iter()
                .any(|s| !matches!(s.gateway, crate::domain::Probe::Absent(_))),
        );
        bucket.abstained += u32::from(decision.first.cause.is_none());
        let category = match decision.predictions.first() {
            Some(Prediction::Disabled) => "disabled",
            Some(Prediction::Expired) => "expired",
            Some(Prediction::Incompatible) => "incompatible",
            Some(Prediction::Insufficient) => "insufficient",
            Some(Prediction::Failed) => "failed",
            Some(Prediction::Scored { shadow: true, .. }) => "shadow",
            Some(Prediction::Scored { shadow: false, .. }) => "scored",
            None => "unrecorded",
        };
        *bucket.inference.entry(category).or_default() += 1;
    }
    Monitoring {
        missing_gateway_delta_pp: delta(
            latest.missing_gateway,
            latest.episodes,
            preceding.missing_gateway,
            preceding.episodes,
        ),
        missing_radio_delta_pp: delta(
            latest.without_radio_on_wifi,
            latest.wifi,
            preceding.without_radio_on_wifi,
            preceding.wifi,
        ),
        abstention_delta_pp: delta(
            latest.abstained,
            latest.episodes,
            preceding.abstained,
            preceding.episodes,
        ),
        latest_12h: latest,
        preceding_12h: preceding,
    }
}
