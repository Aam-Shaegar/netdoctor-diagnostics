mod recording;
mod sharing;

use crate::domain::*;
pub use recording::*;
use serde::{Deserialize, Serialize};
pub use sharing::*;
use uuid::Uuid;

pub trait Clock {
    fn mono_ms(&self) -> u64;
    fn utc_ms(&self) -> u64;
}

pub trait InterfaceSource {
    fn connection(&mut self, radio: bool) -> Connection;
}

pub trait MeasurementSource {
    fn measure(&mut self, request: RecordObservation) -> Result<Sample>;
}

pub trait EpisodeStore {
    fn save(&mut self, session: &Session) -> Result<()>;
    fn find(&self, id: Uuid, now: u64) -> Result<Session>;
    fn list(&self, now: u64) -> Result<Vec<Session>>;
    fn delete(&mut self, id: Uuid) -> Result<()>;
    fn purge(&mut self, now: u64) -> Result<usize>;
}

pub trait LocalPredictor {
    fn predict(&self, stats: &WindowStats, before: Option<&WindowStats>, utc_ms: u64)
    -> Prediction;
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
pub struct Explanation {
    pub summary: Summary,
    pub predictions: Vec<Prediction>,
}

pub struct ExplainEpisode<'a> {
    pub predictor: &'a dyn LocalPredictor,
    pub utc_ms: u64,
    pub recommendations: bool,
}

impl ExplainEpisode<'_> {
    fn assess(&self, window: &WindowStats, before: Option<&WindowStats>) -> (Advice, Prediction) {
        let mut advice = diagnose(window, before);
        let prediction = self.predictor.predict(window, before, self.utc_ms);
        if !self.recommendations {
            advice.cause = None;
            advice.action = Action::Observe;
        } else if let Prediction::Scored {
            version,
            cause,
            confidence,
            shadow: false,
        } = &prediction
            && advice.cause == Some(*cause)
            && (0.90..=1.0).contains(confidence)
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
        let (initial, estimate) = self.assess(first, None);
        let mut predictions = vec![estimate];
        let refined = if intervals.len() > 1 {
            let last = intervals.last().ok_or(Fault::Invalid)?;
            let previous = intervals[..intervals.len() - 1]
                .iter()
                .rev()
                .find(|i| i.medium == Medium::Wifi && i.gateway.attempts > 0)
                .unwrap_or(first);
            let (advice, prediction) = self.assess(last, Some(previous));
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
                intervals,
                first: initial,
                refined,
            },
            predictions,
        })
    }
}
