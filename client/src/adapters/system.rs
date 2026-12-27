use crate::domain::{Connection, Medium, Missing, Probe};
use crate::service::InterfaceSource;
use std::net::Ipv4Addr;
use std::sync::{Arc, Mutex};

#[cfg(target_os = "macos")]
#[path = "macos.rs"]
mod platform;

#[cfg(windows)]
#[path = "windows.rs"]
mod platform;

#[cfg(not(any(windows, target_os = "macos")))]
mod platform {
    use super::*;
    pub fn current(_: bool) -> Option<Route> {
        None
    }

    pub fn ping(_: Ipv4Addr) -> Probe {
        Probe::Absent(Missing::Unsupported)
    }
}

struct Route {
    device: String,
    gateway: Option<Ipv4Addr>,
    medium: Medium,
    vpn: Option<bool>,
    radio: std::result::Result<i16, Missing>,
}

#[derive(Default, Clone)]
pub struct SystemInterface {
    active: Arc<Mutex<Option<Route>>>,
    generation: u64,
}

impl SystemInterface {
    pub(super) fn unchanged(&self) -> bool {
        let Some(latest) = platform::current(false) else {
            return false;
        };
        let Ok(route) = self.active.lock() else {
            return false;
        };
        route.as_ref().is_some_and(|previous| {
            previous.device == latest.device
                && previous.medium == latest.medium
                && previous.gateway == latest.gateway
                && previous.vpn == latest.vpn
                && latest.medium != Medium::Offline
        })
    }

    pub(super) fn probe_gateway(&self) -> Probe {
        let gateway = self
            .active
            .lock()
            .ok()
            .and_then(|route| route.as_ref()?.gateway);
        match gateway {
            Some(ip) if !ip.is_unspecified() && !ip.is_multicast() && !ip.is_broadcast() => {
                platform::ping(ip)
            }
            _ => Probe::Absent(Missing::NoRoute),
        }
    }
}

impl InterfaceSource for SystemInterface {
    fn connection(&mut self, radio: bool) -> Connection {
        let route = platform::current(radio);
        let mut active = self.active.lock().unwrap_or_else(|e| e.into_inner());
        if active.as_ref().map(|r| (&r.device, r.gateway))
            != route.as_ref().map(|r| (&r.device, r.gateway))
        {
            self.generation += 1;
        }
        let link = Connection {
            medium: route.as_ref().map_or(Medium::Other, |r| r.medium),
            vpn: route.as_ref().and_then(|r| r.vpn),
            radio_dbm: if radio {
                route
                    .as_ref()
                    .map_or(Err(Missing::Unsupported), |r| r.radio)
            } else {
                Err(Missing::Denied)
            },
            generation: self.generation,
        };
        *active = route;
        link
    }
}
