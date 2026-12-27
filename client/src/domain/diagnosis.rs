use super::{Change, Health, Medium, Series, WindowStats};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Cause {
    Device,
    Wireless,
    Load,
    Beyond,
    Dns,
    External,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Action {
    Connect,
    Compare,
    MoveNear,
    Repeat,
    CheckLine,
    CheckName,
    PauseLoad,
    Observe,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Evidence {
    Disabled,
    Offline,
    InstrumentDown,
    GatewaySilent,
    CableStable,
    LocalLoss,
    NameSlow,
    MultipleSlow,
    OneSlow,
    Vpn,
    Insufficient,
    NoDeviation,
    Load,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Advice {
    pub cause: Option<Cause>,
    pub action: Action,
    pub evidence: Evidence,
    pub model: Option<String>,
    pub confidence: Option<f32>,
}

impl Series {
    pub fn impaired(&self) -> bool {
        self.attempts >= 5
            && (self.loss.is_some_and(|x| x >= 0.05) || self.p95_ms.is_some_and(|ms| ms > 250))
    }

    pub fn steady(&self) -> bool {
        self.attempts >= 5 && self.missed == 0 && self.p95_ms.is_some_and(|ms| ms <= 250)
    }
}

pub fn diagnose(current: &WindowStats, before: Option<&WindowStats>) -> Advice {
    use Action::*;
    use Evidence::*;
    let advice = |cause, action, evidence| Advice {
        cause,
        action,
        evidence,
        model: None,
        confidence: None,
    };
    if current.medium == Medium::Offline {
        return advice(None, Connect, Offline);
    }
    if current.health.contains(&Health::Down) {
        return advice(None, Repeat, InstrumentDown);
    }
    let g = &current.gateway;
    let a = &current.alpha;
    let b = &current.beta;
    if g.attempts > 0 && g.missed == g.attempts && (a.attempts > a.missed || b.attempts > b.missed)
    {
        return advice(None, Observe, GatewaySilent);
    }
    if current.vpn == Some(true) {
        return advice(None, Repeat, Vpn);
    }
    if current.change == Change::Cable
        && current.medium == Medium::Ethernet
        && g.steady()
        && a.steady()
        && b.steady()
        && current.load_failures == 0
        && before.is_some_and(|prev| {
            prev.medium == Medium::Wifi
                && prev.gateway.impaired()
                && prev.gateway.missed < prev.gateway.attempts
                && prev.alpha.impaired()
                && !prev.health.contains(&Health::Down)
                && prev.vpn == current.vpn
                && prev.load_failures == 0
                && prev.load_bytes == current.load_bytes
        })
    {
        return advice(Some(Cause::Wireless), MoveNear, CableStable);
    }
    if [g, a, b]
        .into_iter()
        .all(|series| series.impaired() && series.missed == 0)
    {
        return advice(None, PauseLoad, Load);
    }
    if current.medium == Medium::Wifi
        && g.impaired()
        && g.missed < g.attempts
        && (a.impaired() || b.impaired())
    {
        return advice(Some(Cause::Wireless), Compare, LocalLoss);
    }
    if current.dns.impaired() && g.steady() && (a.steady() || b.steady()) {
        return advice(Some(Cause::Dns), CheckName, NameSlow);
    }
    if g.steady()
        && a.impaired()
        && b.impaired()
        && current.health == [Health::Up; 2]
        && current.vpn == Some(false)
    {
        return advice(Some(Cause::Beyond), CheckLine, MultipleSlow);
    }
    if g.steady() && ((a.impaired() && b.steady()) || (b.impaired() && a.steady())) {
        return advice(None, Repeat, OneSlow);
    }
    if g.steady() && a.steady() && b.steady() {
        return advice(None, Observe, NoDeviation);
    }
    advice(None, Repeat, Insufficient)
}
