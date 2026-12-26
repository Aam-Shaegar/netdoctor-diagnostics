use super::SystemInterface;
use crate::domain::*;
use crate::service::{LOAD_BYTES, MeasurementSource, RecordObservation};
use reqwest::{Url, blocking::Client, redirect::Policy};
use std::io::Read;
use std::net::ToSocketAddrs;
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

const LIGHT_TIMEOUT: Duration = Duration::from_millis(1500);

pub fn endpoint(value: &str) -> Result<Url> {
    let url = Url::parse(value).map_err(|_| Fault::Invalid)?;
    let local = matches!(url.host_str(), Some("127.0.0.1" | "localhost" | "[::1]"));
    if !(url.scheme() == "https" || (local && url.scheme() == "http"))
        || !url.username().is_empty()
        || url.password().is_some()
        || url.path() != "/"
        || url.query().is_some()
        || url.fragment().is_some()
    {
        return Err(Fault::Invalid);
    }
    Ok(url)
}

pub fn http(timeout: Duration) -> Result<Client> {
    Client::builder()
        .no_proxy()
        .redirect(Policy::none())
        .connect_timeout(LIGHT_TIMEOUT)
        .timeout(timeout)
        .build()
        .map_err(|_| Fault::Unavailable)
}

pub struct Probes {
    network: SystemInterface,
    client: Client,
    points: [Url; 2],
    resolver: Option<mpsc::Receiver<Probe>>,
}

fn elapsed(started: Instant) -> Probe {
    Probe::Hit(started.elapsed().as_millis().min(u128::from(u32::MAX)) as u32)
}

const UNKNOWN: [Health; 2] = [Health::Unknown; 2];

fn status(headers: &reqwest::header::HeaderMap, now: u64) -> [Health; 2] {
    let get = |name| headers.get::<&str>(name).and_then(|v| v.to_str().ok());
    let until = get("x-nd-until")
        .and_then(|v| v.parse::<u64>().ok())
        .unwrap_or_default();
    if until <= now || until > now.saturating_add(45) {
        return UNKNOWN;
    }
    ["x-nd-alpha", "x-nd-beta"].map(|name| match get(name) {
        Some("up") => Health::Up,
        Some("down") => Health::Down,
        _ => Health::Unknown,
    })
}

fn check(client: &Client, url: &Url) -> (Probe, [Health; 2]) {
    let started = Instant::now();
    match client.head(url.as_str()).send() {
        Ok(response) if response.status().as_u16() == 204 => {
            let now = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map_or(0, |d| d.as_secs());
            (elapsed(started), status(response.headers(), now))
        }
        Err(error) if error.is_timeout() => (Probe::Timeout, UNKNOWN),
        _ => (Probe::Absent(Missing::Instrument), UNKNOWN),
    }
}

fn merge(left: Health, right: Health) -> Health {
    match (left, right) {
        (Health::Unknown, signal) | (signal, Health::Unknown) => signal,
        (a, b) if a == b => a,
        _ => Health::Unknown,
    }
}

impl Probes {
    pub fn configured(network: &SystemInterface) -> Result<Self> {
        let mut points = [
            endpoint(option_env!("ND_ALPHA").unwrap_or("http://localhost:8711"))?,
            endpoint(option_env!("ND_BETA").unwrap_or("http://127.0.0.1:8712"))?,
        ];
        if points[0] == points[1] {
            return Err(Fault::Invalid);
        }
        for point in &mut points {
            point.set_path("v1/ping");
        }
        Ok(Self {
            network: network.clone(),
            client: http(LIGHT_TIMEOUT)?,
            points,
            resolver: None,
        })
    }

    pub fn local_only(&self) -> bool {
        self.points
            .iter()
            .any(|url| matches!(url.host_str(), Some("127.0.0.1" | "localhost" | "[::1]")))
    }

    fn dns(&mut self) -> Probe {
        if let Some(rx) = self.resolver.take()
            && matches!(rx.try_recv(), Err(mpsc::TryRecvError::Empty))
        {
            self.resolver = Some(rx);
            return Probe::Absent(Missing::Skipped);
        }
        let Some(host) = self.points[0].domain().map(str::to_owned) else {
            return Probe::Absent(Missing::Unsupported);
        };
        let (tx, rx) = mpsc::sync_channel(1);
        thread::spawn(move || {
            let start = Instant::now();
            let result = match (host.as_str(), 443).to_socket_addrs() {
                Ok(addresses) if addresses.len() > 0 => elapsed(start),
                _ => Probe::Absent(Missing::Instrument),
            };
            let _ = tx.send(result);
        });
        match rx.recv_timeout(LIGHT_TIMEOUT) {
            Ok(probe) => probe,
            Err(mpsc::RecvTimeoutError::Timeout) => {
                self.resolver = Some(rx);
                Probe::Timeout
            }
            Err(_) => Probe::Absent(Missing::Instrument),
        }
    }

    fn load(&self) -> Result<u32> {
        let mut url = self.points[0].clone();
        url.set_path("v1/load");
        let body = self
            .client
            .get(url)
            .timeout(Duration::from_secs(8))
            .send()
            .and_then(|r| r.error_for_status())
            .map_err(|_| Fault::Unavailable)?;
        let mut limited = body.take(u64::from(LOAD_BYTES));
        let n =
            std::io::copy(&mut limited, &mut std::io::sink()).map_err(|_| Fault::Unavailable)?;
        Ok(n as u32)
    }
}

impl MeasurementSource for Probes {
    fn measure(&mut self, request: RecordObservation) -> Result<Sample> {
        let points = self.points.clone();
        let client = self.client.clone();
        let interface = self.network.clone();
        let (gateway, alpha, beta, dns) = thread::scope(|scope| {
            let a = scope.spawn(|| check(&client, &points[0]));
            let b = scope.spawn(|| check(&client, &points[1]));
            let g = scope.spawn(|| {
                if !request.gateway {
                    Probe::Absent(Missing::Denied)
                } else if request.link.vpn == Some(true) {
                    Probe::Absent(Missing::Skipped)
                } else {
                    interface.probe_gateway()
                }
            });
            let dns = self.dns();
            let missing = Probe::Absent(Missing::Instrument);
            (
                g.join().unwrap_or(missing),
                a.join().unwrap_or((missing, UNKNOWN)),
                b.join().unwrap_or((missing, UNKNOWN)),
                dns,
            )
        });
        Ok(Sample {
            at_ms: request.at_ms,
            gateway,
            alpha: alpha.0,
            beta: beta.0,
            dns,
            health: [0, 1].map(|i| merge(alpha.1[i], beta.1[i])),
            load_bytes: if request.load { self.load()? } else { 0 },
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nd03_expiry_conflict_and_healthy_peer() {
        let mut h = reqwest::header::HeaderMap::new();
        h.insert("x-nd-until", "120".parse().unwrap());
        h.insert("x-nd-alpha", "down".parse().unwrap());
        h.insert("x-nd-beta", "up".parse().unwrap());
        assert_eq!(status(&h, 90), [Health::Down, Health::Up]);
        assert_eq!(status(&h, 120), UNKNOWN);
        assert_eq!(status(&h, 0), UNKNOWN);
        assert_eq!(merge(Health::Up, Health::Down), Health::Unknown);
        assert_eq!(merge(Health::Down, Health::Unknown), Health::Down);
    }
}
