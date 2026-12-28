use crate::domain::{Cause, FEATURE_SCHEMA, Health, Medium, Series, WindowStats};
use crate::service::{LocalPredictor, Prediction};
use ed25519_dalek::{Signature, VerifyingKey};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::io::Read;
use std::path::Path;
use tract_onnx::prelude::*;

pub const CAUSES: [Cause; 6] = [
    Cause::Device,
    Cause::Wireless,
    Cause::Load,
    Cause::Beyond,
    Cause::Dns,
    Cause::External,
];
pub use crate::domain::CONFIDENCE_THRESHOLD as THRESHOLD;
type Check<T> = Result<T, Prediction>;

#[derive(Deserialize)]
struct Descriptor {
    features: Vec<String>,
    sha256: String,
    temperature: f32,
}

#[derive(Deserialize)]
struct Variants {
    basic: Descriptor,
    radio: Descriptor,
}

#[derive(Deserialize)]
struct Manifest {
    schema: String,
    version: String,
    variants: Variants,
    origin: String,
    classes: Vec<Cause>,
    allowed_clients: Vec<String>,
    expires_ms: u64,
    threshold: f32,
    shadow: bool,
}

struct Model {
    runtime: Arc<TypedRunnableModel>,
    temperature: f32,
}

pub struct Bundle {
    pub version: String,
    pub expires_ms: u64,
    shadow: bool,
    basic: Model,
    radio: Model,
}

fn columns(radio: bool) -> Vec<String> {
    let mut order = Vec::new();
    for signal in ["gateway", "alpha", "beta", "dns"] {
        for stat in ["loss", "median_ms", "p95_ms", "spread_ms"] {
            order.push(format!("{signal}_{stat}"));
        }
    }
    order.extend(
        [
            "simultaneous",
            "wifi",
            "mobile",
            "paired",
            "cable_now",
            "change_gateway_loss",
            "change_alpha_loss",
            "change_beta_loss",
            "change_gateway_p95_ms",
            "change_alpha_p95_ms",
            "change_beta_p95_ms",
            "change_dns_p95_ms",
        ]
        .map(str::to_owned),
    );
    if radio {
        order.push("radio_dbm".to_owned());
    }
    order
}

fn series(w: &WindowStats) -> [&Series; 4] {
    [&w.gateway, &w.alpha, &w.beta, &w.dns]
}

pub fn features(first: &WindowStats, after: Option<&WindowStats>) -> Option<Vec<f32>> {
    for window in std::iter::once(first).chain(after) {
        if window.vpn == Some(true)
            || window.health.contains(&Health::Down)
            || window.medium == Medium::Offline
        {
            return None;
        }
        for item in series(window) {
            if !(5..=86400).contains(&item.attempts)
                || item.missed >= item.attempts
                || (item.loss? - f64::from(item.missed) / f64::from(item.attempts)).abs() > 1e-6
                || item.median_ms? < 0.0
                || item.median_ms? > f64::from(item.p95_ms?)
                || item.p95_ms? > 60000
                || item.spread_ms? > item.p95_ms?
            {
                return None;
            }
        }
    }
    if !(0.0..=1.0).contains(&first.simultaneous?) {
        return None;
    }
    let mut values = Vec::with_capacity(29);
    for s in series(first) {
        values.extend([
            s.loss? as f32,
            s.median_ms? as f32,
            s.p95_ms? as f32,
            s.spread_ms? as f32,
        ]);
    }
    values.extend([
        first.simultaneous? as f32,
        f32::from(first.medium == Medium::Wifi),
        f32::from(first.medium == Medium::Mobile),
        f32::from(after.is_some()),
        f32::from(after.is_some_and(|x| x.medium == Medium::Ethernet)),
    ]);
    for (a, b) in series(first)
        .into_iter()
        .zip(series(after.unwrap_or(first)))
        .take(3)
    {
        values.push((b.loss? - a.loss?) as f32);
    }
    for (a, b) in series(first)
        .into_iter()
        .zip(series(after.unwrap_or(first)))
    {
        values.push(b.p95_ms? as f32 - a.p95_ms? as f32);
    }
    if let Some(level) = first.radio_dbm {
        if first.medium != Medium::Wifi || !(-127..0).contains(&level) {
            return None;
        }
        values.push(f32::from(level));
    }
    values.iter().all(|n| n.is_finite()).then_some(values)
}

fn read(path: &Path, max: u64) -> Check<Vec<u8>> {
    let metadata = path.symlink_metadata().map_err(|_| Prediction::Failed)?;
    if !metadata.is_file() || metadata.len() > max {
        return Err(Prediction::Incompatible);
    }
    let mut bytes = Vec::new();
    let file = std::fs::File::open(path).map_err(|_| Prediction::Failed)?;
    file.take(max + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| Prediction::Failed)?;
    if bytes.len() as u64 > max {
        return Err(Prediction::Incompatible);
    }
    Ok(bytes)
}

impl Model {
    fn open(path: &Path, spec: &Descriptor, radio: bool) -> Check<Self> {
        if spec.features != columns(radio) || !(0.5..=4.0).contains(&spec.temperature) {
            return Err(Prediction::Incompatible);
        }
        let bytes = read(path, 8_000_000)?;
        if hex::encode(Sha256::digest(&bytes)) != spec.sha256 {
            return Err(Prediction::Incompatible);
        }
        let runtime = tract_onnx::onnx()
            .model_for_read(&mut bytes.as_slice())
            .and_then(|model| model.into_optimized())
            .and_then(|model| model.into_runnable())
            .map_err(|_| Prediction::Incompatible)?;
        let model = Self {
            runtime,
            temperature: spec.temperature,
        };
        model.run(&vec![1.0; spec.features.len()])?;
        Ok(model)
    }

    fn run(&self, x: &[f32]) -> Check<[f32; 6]> {
        let input = Tensor::from_shape(&[1, x.len()], x).map_err(|_| Prediction::Incompatible)?;
        let outputs = self
            .runtime
            .run(tvec!(input.into()))
            .map_err(|_| Prediction::Failed)?;
        if outputs.len() != 1 || outputs[0].shape() != [1, CAUSES.len()] {
            return Err(Prediction::Incompatible);
        }
        let scores = outputs[0]
            .to_plain_array_view::<f32>()
            .map_err(|_| Prediction::Failed)?;
        let top = scores.iter().copied().fold(f32::NEG_INFINITY, f32::max);
        let mut probs = [0.0; 6];
        for (prob, score) in probs.iter_mut().zip(scores.iter()) {
            *prob = ((score - top) / self.temperature).exp();
        }
        let sum: f32 = probs.iter().sum();
        if !sum.is_finite() || sum <= 0.0 {
            return Err(Prediction::Failed);
        }
        Ok(probs.map(|v| v / sum))
    }
}

impl Bundle {
    pub fn load(dir: &Path, trusted_hex: &str, now: u64) -> Check<Self> {
        if dir.is_symlink() {
            return Err(Prediction::Incompatible);
        }
        let public: [u8; 32] = hex::decode(trusted_hex.trim())
            .ok()
            .and_then(|v| v.try_into().ok())
            .ok_or(Prediction::Incompatible)?;
        let key = VerifyingKey::from_bytes(&public).map_err(|_| Prediction::Incompatible)?;
        let metadata = read(&dir.join("manifest.json"), 32_768)?;
        let signature = Signature::from_slice(&read(&dir.join("manifest.sig"), 64)?)
            .map_err(|_| Prediction::Incompatible)?;
        key.verify_strict(&metadata, &signature)
            .map_err(|_| Prediction::Incompatible)?;
        let manifest: Manifest =
            serde_json::from_slice(&metadata).map_err(|_| Prediction::Incompatible)?;
        if manifest.expires_ms <= now {
            return Err(Prediction::Expired);
        }
        if manifest.schema != FEATURE_SCHEMA
            || manifest.classes != CAUSES
            || manifest.threshold != THRESHOLD
            || !manifest
                .allowed_clients
                .iter()
                .any(|x| x == env!("CARGO_PKG_VERSION"))
            || !matches!(manifest.origin.as_str(), "synthetic" | "partner")
            || manifest.version.len() != 20
            || !manifest.version.starts_with("gb1-")
            || !manifest.version[4..].bytes().all(|c| c.is_ascii_hexdigit())
        {
            return Err(Prediction::Incompatible);
        }
        Ok(Self {
            version: manifest.version,
            expires_ms: manifest.expires_ms,
            shadow: manifest.shadow || manifest.origin != "partner",
            basic: Model::open(&dir.join("basic.onnx"), &manifest.variants.basic, false)?,
            radio: Model::open(&dir.join("radio.onnx"), &manifest.variants.radio, true)?,
        })
    }

    pub fn probabilities(
        &self,
        first: &WindowStats,
        after: Option<&WindowStats>,
        now: u64,
    ) -> Check<[f32; 6]> {
        if self.expires_ms <= now {
            return Err(Prediction::Expired);
        }
        let x = features(first, after).ok_or(Prediction::Insufficient)?;
        let model = if first.radio_dbm.is_some() {
            &self.radio
        } else {
            &self.basic
        };
        model.run(&x)
    }
}

impl LocalPredictor for Bundle {
    fn predict(&self, current: &WindowStats, before: Option<&WindowStats>, now: u64) -> Prediction {
        let first = before.unwrap_or(current);
        let after = before.map(|_| current);
        match self.probabilities(first, after, now) {
            Err(why) => why,
            Ok(probs) => {
                let (index, confidence) = probs
                    .into_iter()
                    .enumerate()
                    .max_by(|a, b| a.1.total_cmp(&b.1))
                    .unwrap_or_default();
                if confidence < THRESHOLD {
                    return Prediction::Insufficient;
                }
                Prediction::Scored {
                    version: self.version.clone(),
                    cause: CAUSES[index],
                    confidence,
                    shadow: self.shadow,
                }
            }
        }
    }
}
