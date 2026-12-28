pub mod company;
mod network;
mod power;
pub mod profile;
pub mod support;
mod system;

pub use network::*;
use std::time::{Instant, SystemTime, UNIX_EPOCH};
pub use system::*;

use crate::service::Clock;

pub struct DeviceClock(Instant);

impl Default for DeviceClock {
    fn default() -> Self {
        Self(Instant::now())
    }
}

impl Clock for DeviceClock {
    fn mono_ms(&self) -> u64 {
        self.0.elapsed().as_millis() as u64
    }

    fn suspended_ms(&self) -> Option<u64> {
        power::suspended_ms()
    }

    fn utc_ms(&self) -> u64 {
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_or(0, |d| d.as_millis() as u64)
    }
}
pub mod model;
pub mod registry;

pub use netdoctor_release as distribution;
pub mod seal;
