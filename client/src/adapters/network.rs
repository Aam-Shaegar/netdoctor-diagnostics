use super::{SystemInterface, company::Company, support::Support};
use crate::domain::*;
use crate::service::{BLOCK_BYTES, LOAD_BYTES, MeasurementSource, RecordObservation};
use reqwest::{Url, blocking::Client, redirect::Policy};
use std::io::Read;
use std::net::{SocketAddr, TcpStream, ToSocketAddrs};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

const LIGHT_TIMEOUT: Duration = Duration::from_millis(1500);

fn local(url: &Url) -> bool {
    matches!(url.host_str(), Some("127.0.0.1" | "localhost" | "[::1]"))
}

pub fn endpoint(value: &str) -> Result<Url> {
    let url = Url::parse(value).map_err(|_| Fault::Invalid)?;
    if !(url.scheme() == "https" || (local(&url) && url.scheme() == "http"))
        || url.port() == Some(0)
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

type Resolution = (Probe, Option<SocketAddr>);

pub struct Probes {
    network: SystemInterface,
    client: Client,
    points: [Url; 2],
    resolver: Option<mpsc::Receiver<Resolution>>,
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
    if until <= now || until > now.saturating_add(HEALTH_TTL_MS / SECOND) {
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

fn destinations(alpha: &str, beta: &str, server: &str) -> Result<([Url; 2], Support)> {
    let a = endpoint(alpha)?;
    let b = endpoint(beta)?;
    let service = endpoint(server)?;
    if local(&a) != local(&b)
        || local(&a) != local(&service)
        || a == b
        || a == service
        || b == service
        || (!local(&a) && a.host() == b.host())
    {
        return Err(Fault::Invalid);
    }
    Ok(([a, b], Support::new(service)))
}

fn guarded_load(
    mut permitted: impl FnMut() -> bool,
    mut receive: impl FnMut(Duration) -> Result<()>,
) -> (u32, Option<Missing>) {
    let start = Instant::now();
    let mut total = 0;
    while total < LOAD_BYTES {
        if !permitted() {
            return (total, Some(Missing::Skipped));
        }
        let remaining = Duration::from_secs(8).saturating_sub(start.elapsed());
        if remaining.is_zero() || receive(remaining).is_err() {
            return (total, Some(Missing::Instrument));
        }
        total += BLOCK_BYTES;
    }
    (total, None)
}

impl Probes {
    pub fn fixed() -> bool {
        option_env!("ND_ALPHA").is_some()
            || option_env!("ND_BETA").is_some()
            || option_env!("ND_SERVER").is_some()
    }

    pub fn configured(network: &SystemInterface) -> Result<(Self, Support)> {
        Self::connect(network, None)
    }

    pub fn connect(
        network: &SystemInterface,
        company: Option<&Company>,
    ) -> Result<(Self, Support)> {
        let (mut points, support) = if let Some(selected) = company {
            if Self::fixed() {
                return Err(Fault::CompanyFixed);
            }
            let site = &selected.site;
            let (points, support) = destinations(&site.alpha, &site.beta, &site.service)?;
            (points, support.assigned(selected.clone()))
        } else {
            destinations(
                option_env!("ND_ALPHA").unwrap_or("http://localhost:8711"),
                option_env!("ND_BETA").unwrap_or("http://127.0.0.1:8712"),
                option_env!("ND_SERVER").unwrap_or("http://127.0.0.1:8710"),
            )?
        };
        for point in &mut points {
            point.set_path("v1/ping");
        }
        Ok((
            Self {
                network: network.clone(),
                client: http(LIGHT_TIMEOUT)?,
                points,
                resolver: None,
            },
            support,
        ))
    }

    pub fn local_only(&self) -> bool {
        self.points.iter().all(local)
    }

    pub fn controls(&self) -> Controls {
        if self.local_only() {
            Controls::Local
        } else {
            Controls::External
        }
    }

    fn resolve(&mut self) -> Resolution {
        if let Some(rx) = self.resolver.take()
            && matches!(rx.try_recv(), Err(mpsc::TryRecvError::Empty))
        {
            self.resolver = Some(rx);
            return (Probe::Absent(Missing::Skipped), None);
        }
        let point = &self.points[0];
        let Some(port) = point.port_or_known_default() else {
            return (Probe::Absent(Missing::Unsupported), None);
        };
        let Some(host) = point.domain().map(str::to_owned) else {
            let socket = point
                .host_str()
                .and_then(|value| value.trim_matches(['[', ']']).parse().ok())
                .map(|ip| SocketAddr::new(ip, port));
            return (Probe::Absent(Missing::Unsupported), socket);
        };
        let (tx, rx) = mpsc::sync_channel(1);
        thread::spawn(move || {
            let start = Instant::now();
            let socket = (host.as_str(), port)
                .to_socket_addrs()
                .ok()
                .and_then(|list| list.min_by_key(|address| !address.is_ipv4()));
            let signal = if socket.is_some() {
                elapsed(start)
            } else {
                Probe::Absent(Missing::Instrument)
            };
            let _ = tx.send((signal, socket));
        });
        match rx.recv_timeout(LIGHT_TIMEOUT) {
            Ok(resolved) => resolved,
            Err(mpsc::RecvTimeoutError::Timeout) => {
                self.resolver = Some(rx);
                (Probe::Timeout, None)
            }
            Err(_) => (Probe::Absent(Missing::Instrument), None),
        }
    }

    fn handshake(&mut self) -> (Probe, Probe) {
        let start = Instant::now();
        let (dns, addr) = self.resolve();
        let remaining = LIGHT_TIMEOUT.saturating_sub(start.elapsed());
        let Some(addr) = addr.filter(|_| remaining >= Duration::from_millis(10)) else {
            return (dns, Probe::Absent(Missing::Skipped));
        };
        let tcp = Instant::now();
        let connected = match TcpStream::connect_timeout(&addr, remaining) {
            Ok(_) => elapsed(tcp),
            Err(error) if error.kind() == std::io::ErrorKind::TimedOut => Probe::Timeout,
            Err(_) => Probe::Absent(Missing::Instrument),
        };
        (dns, connected)
    }

    fn block(&self, remaining: Duration) -> Result<()> {
        let mut url = self.points[0].clone();
        url.set_path("v1/load/part");
        let body = self
            .client
            .get(url)
            .timeout(remaining)
            .send()
            .map_err(|_| Fault::Unavailable)?;
        let size = u64::from(BLOCK_BYTES);
        if body.status() != reqwest::StatusCode::OK || body.content_length() != Some(size) {
            return Err(Fault::Unavailable);
        }
        let received = std::io::copy(&mut body.take(size), &mut std::io::sink())
            .map_err(|_| Fault::Unavailable)?;
        if received != size {
            return Err(Fault::Unavailable);
        }
        Ok(())
    }
}

impl MeasurementSource for Probes {
    fn measure(&mut self, request: RecordObservation) -> Result<Sample> {
        let points = self.points.clone();
        let client = self.client.clone();
        let interface = self.network.clone();
        let (gateway, alpha, beta, (dns, tcp)) = thread::scope(|scope| {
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
            let dns = self.handshake();
            let missing = Probe::Absent(Missing::Instrument);
            (
                g.join().unwrap_or(missing),
                a.join().unwrap_or((missing, UNKNOWN)),
                b.join().unwrap_or((missing, UNKNOWN)),
                dns,
            )
        });
        let (load_bytes, load_missing) = if request.load {
            guarded_load(
                || {
                    self.network.unchanged()
                        && crate::service::detected_sleep(
                            request.suspended_ms,
                            super::power::suspended_ms(),
                        ) == Some(false)
                },
                |remaining| self.block(remaining),
            )
        } else {
            (0, None)
        };
        Ok(Sample {
            at_ms: request.at_ms,
            gateway,
            alpha: alpha.0,
            beta: beta.0,
            dns,
            health: [0, 1].map(|i| merge(alpha.1[i], beta.1[i])),
            tcp,
            load_bytes,
            load_missing,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn permission_is_checked_before_every_block() {
        use std::cell::Cell;
        for stop in 0..=8 {
            let requests = Cell::new(0);
            let result = guarded_load(
                || requests.get() < stop,
                |timeout| {
                    assert!(timeout <= Duration::from_secs(8));
                    requests.set(requests.get() + 1);
                    Ok(())
                },
            );
            assert_eq!(requests.get(), stop);
            assert_eq!(
                result,
                (stop * BLOCK_BYTES, (stop < 8).then_some(Missing::Skipped))
            );
        }
        let mut count = 0;
        let result = guarded_load(
            || true,
            |_| {
                count += 1;
                Err(Fault::Unavailable)
            },
        );
        assert_eq!(count, 1);
        assert_eq!(result, (0, Some(Missing::Instrument)));
    }

    #[test]
    fn separate_lab_points_and_recipient() {
        let first = "http://localhost:8711";
        let second = "http://127.0.0.1:8712";
        let lab = "http://127.0.0.1:8710";
        let a = "https://a.example.org";
        let b = "https://b.example.org";
        let care = "https://service.example.org";
        assert!(destinations(first, second, lab).is_ok());
        assert!(destinations(a, b, care).is_ok());
        for (one, two, service) in [
            (first, b, lab),
            (a, second, care),
            (a, b, lab),
            (first, second, care),
            (first, second, first),
            (a, b, b),
            (a, a, care),
            (a, "https://a.example.org:8443", care),
        ] {
            assert!(destinations(one, two, service).is_err());
        }
    }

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
