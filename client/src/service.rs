mod delivery;
pub use delivery::*;
mod monitoring;
pub use monitoring::{Monitoring, monitoring};
mod recording;
mod sharing;

use crate::domain::*;
pub use recording::*;
use serde::{Deserialize, Serialize};
pub use sharing::*;

pub trait Clock {
    fn mono_ms(&self) -> u64;
    fn utc_ms(&self) -> u64;
    fn suspended_ms(&self) -> Option<u64>;
}

pub trait InterfaceSource {
    fn connection(&mut self, radio: bool) -> Connection;
}

pub trait MeasurementSource {
    fn measure(&mut self, request: RecordObservation) -> Result<Sample>;
}

pub use crate::ports::EpisodeStore;

pub trait LocalPredictor {
    fn predict(&self, stats: &WindowStats, before: Option<&WindowStats>, utc_ms: u64)
    -> Prediction;
}

pub use crate::domain::Prediction;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Explanation {
    pub summary: Summary,
    pub predictions: Vec<Prediction>,
}

pub struct ExplainEpisode<'a> {
    pub predictor: Option<&'a dyn LocalPredictor>,
    pub utc_ms: u64,
    pub recommendations: bool,
}

fn comparison(intervals: &[WindowStats]) -> Option<&WindowStats> {
    let (last, earlier) = intervals.split_last()?;
    let (prior, previous) = earlier.split_last()?;
    match last.change {
        Change::Cable if prior.change == Change::Route && prior.medium == Medium::Ethernet => {
            previous.last().filter(|w| w.medium == Medium::Wifi)
        }
        Change::Cable => (prior.medium == Medium::Wifi).then_some(prior),
        Change::Near | Change::Retest | Change::AfterFix => Some(prior),
        Change::Wake | Change::Resume | Change::Route | Change::Start => None,
    }
}

impl ExplainEpisode<'_> {
    fn assess(
        &self,
        window: &WindowStats,
        before: Option<&WindowStats>,
        permitted: bool,
    ) -> (Advice, Prediction) {
        let mut advice = diagnose(window, before);
        let prediction = if permitted {
            self.predictor.map_or(Prediction::Disabled, |model| {
                model.predict(window, before, self.utc_ms)
            })
        } else {
            Prediction::Insufficient
        };
        if !self.recommendations {
            advice.cause = None;
            advice.action = Action::Observe;
            advice.evidence = Evidence::Disabled;
        } else if !permitted {
            advice.cause = None;
            if !matches!(
                advice.evidence,
                Evidence::InstrumentDown | Evidence::Offline
            ) {
                advice.evidence = Evidence::Insufficient;
                advice.action = Action::Observe;
            }
        } else if let Prediction::Scored {
            version,
            cause,
            confidence,
            shadow: false,
        } = &prediction
            && advice.cause == Some(*cause)
            && (CONFIDENCE_THRESHOLD..=1.0).contains(confidence)
        {
            advice.model = Some(version.clone());
            advice.confidence = Some(*confidence);
        }
        (advice, prediction)
    }

    pub fn run(&self, session: &Session) -> Result<Explanation> {
        if !session.finished {
            return Err(Fault::Invalid);
        }
        let intervals = session
            .intervals
            .iter()
            .map(WindowStats::from)
            .collect::<Vec<_>>();
        let first = intervals.first().ok_or(Fault::Invalid)?;
        let (initial, estimate) = self.assess(first, None, session.can_diagnose());
        let mut predictions = vec![estimate];
        let refined = if intervals.len() > 1 {
            let last = intervals.last().ok_or(Fault::Invalid)?;
            let (advice, prediction) =
                self.assess(last, comparison(&intervals), session.can_diagnose());
            predictions.push(prediction);
            Some(advice)
        } else {
            None
        };
        Ok(Explanation {
            summary: Summary {
                session: session.id,
                hour_utc: session.utc_ms / HOUR,
                symptom: session.symptom,
                schema: FEATURE_SCHEMA.to_owned(),
                rules: Some(RULESET.to_owned()),
                intervals,
                first: initial,
                refined,
            },
            predictions,
        })
    }
}
