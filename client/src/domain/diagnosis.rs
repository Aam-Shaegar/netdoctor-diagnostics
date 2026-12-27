use super::{Change, Health, Medium, SLOW_MS, Series, WindowStats};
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
            && (self.loss.is_some_and(|x| x >= 0.05) || self.p95_ms.is_some_and(|ms| ms > SLOW_MS))
    }

    fn sustained(&self) -> bool {
        self.attempts >= 5
            && ((self.missed >= 2 && self.loss.is_some_and(|x| x >= 0.05))
                || (self.p95_ms.is_some_and(|ms| ms > SLOW_MS)
                    && (self.attempts.saturating_sub(self.missed) >= 20
                        || self.median_ms.is_some_and(|ms| ms > f64::from(SLOW_MS)))))
    }

    fn wide_delay(&self) -> bool {
        self.attempts >= 30
            && self.missed == 0
            && self.loss == Some(0.0)
            && self.p95_ms.is_some_and(|ms| ms > SLOW_MS)
            && self
                .median_ms
                .is_some_and(|ms| ms >= f64::from(SLOW_MS) / 5.0)
            && self.spread_ms.is_some_and(|ms| ms >= SLOW_MS / 2)
    }

    pub fn steady(&self) -> bool {
        self.attempts >= 5 && self.missed == 0 && self.p95_ms.is_some_and(|ms| ms <= SLOW_MS)
    }
}

fn paired(window: &WindowStats) -> bool {
    [&window.gateway, &window.alpha, &window.beta, &window.dns]
        .into_iter()
        .all(|series| series.missing.is_empty() && series.attempts == window.gateway.attempts)
}

fn possible_load(window: &WindowStats) -> bool {
    matches!(window.medium, Medium::Wifi | Medium::Ethernet)
        && window.vpn == Some(false)
        && window.health == [Health::Up; 2]
        && window.duration_ms >= 60_000
        && window.load_bytes == 0
        && window.load_failures == 0
        && paired(window)
        && window.dns.steady()
        && window.dns.loss == Some(0.0)
        && [&window.gateway, &window.alpha, &window.beta]
            .into_iter()
            .all(Series::wide_delay)
}

fn shared_loss(window: &WindowStats) -> bool {
    let g = &window.gateway;
    let a = &window.alpha;
    if g.attempts != a.attempts
        || g.attempts < 5
        || g.missed < 2
        || a.missed < 2
        || g.missed == g.attempts
        || !g.missing.is_empty()
        || !a.missing.is_empty()
    {
        return false;
    }
    let Some((gateway, alpha)) = g.loss.zip(a.loss) else {
        return false;
    };
    let overlap = gateway.min(alpha);
    overlap >= 0.05
        && window
            .simultaneous
            .is_some_and(|both| both >= overlap * 0.5 && both <= overlap)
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
        && current.health == [Health::Up; 2]
        && current.vpn == Some(false)
        && g.steady()
        && a.steady()
        && b.steady()
        && current.load_failures == 0
        && paired(current)
        && current.dns.steady()
        && before.is_some_and(|prev| {
            prev.medium == Medium::Wifi
                && shared_loss(prev)
                && paired(prev)
                && prev.dns.steady()
                && prev.health == [Health::Up; 2]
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
        return advice(
            possible_load(current).then_some(Cause::Load),
            PauseLoad,
            Load,
        );
    }
    if current.medium == Medium::Wifi
        && g.impaired()
        && g.missed < g.attempts
        && (a.impaired() || b.impaired())
    {
        if current.dns.steady()
            && current.health[0] == Health::Up
            && current.vpn == Some(false)
            && current.load_failures == 0
            && shared_loss(current)
        {
            return advice(Some(Cause::Wireless), Compare, LocalLoss);
        }
        return advice(None, Compare, Insufficient);
    }
    if current.dns.impaired() && g.steady() && (a.steady() || b.steady()) {
        return advice(
            current.dns.sustained().then_some(Cause::Dns),
            CheckName,
            NameSlow,
        );
    }
    if g.steady()
        && paired(current)
        && a.sustained()
        && b.sustained()
        && current.dns.steady()
        && current.health == [Health::Up; 2]
        && current.vpn == Some(false)
    {
        return advice(Some(Cause::Beyond), CheckLine, MultipleSlow);
    }
    if g.steady() && ((a.impaired() && b.steady()) || (b.impaired() && a.steady())) {
        let isolated = paired(current)
            && (a.sustained() || b.sustained())
            && current.health == [Health::Up; 2]
            && current.vpn == Some(false)
            && current.dns.steady();
        return advice(isolated.then_some(Cause::External), Repeat, OneSlow);
    }
    if g.steady() && a.steady() && b.steady() {
        return advice(None, Observe, NoDeviation);
    }
    advice(None, Repeat, Insufficient)
}
