use super::*;
use objc2_core_wlan::CWWiFiClient;
use std::process::Command;

pub fn current(radio: bool) -> Option<Route> {
    let output = Command::new("/sbin/route")
        .args(["-n", "get", "default"])
        .output()
        .ok()?;
    if !output.status.success() {
        let message = String::from_utf8_lossy(&output.stderr);
        return (message.contains("not in table") || message.contains("not found")).then_some(
            Route {
                device: String::new(),
                gateway: None,
                medium: Medium::Offline,
                vpn: None,
                radio: Err(Missing::NoRoute),
            },
        );
    }
    let text = String::from_utf8(output.stdout).ok()?;
    let field = |key| {
        text.lines()
            .find_map(|s| s.trim().strip_prefix(key).map(str::trim))
    };
    let device = field("interface:")?.to_owned();
    let gateway = field("gateway:").and_then(|s| s.parse().ok());
    let vpn = ["utun", "ppp", "ipsec", "tun"]
        .iter()
        .any(|prefix| device.starts_with(prefix));
    let wlan = unsafe { CWWiFiClient::sharedWiFiClient().interface() };
    let wifi_name = wlan
        .as_ref()
        .and_then(|w| unsafe { w.interfaceName() })
        .map(|name| name.to_string());
    let medium = if wifi_name.as_deref() == Some(&device) {
        Medium::Wifi
    } else if device.starts_with("en") && wifi_name.is_some() {
        Medium::Ethernet
    } else if device.starts_with("pdp_ip") {
        Medium::Mobile
    } else {
        Medium::Other
    };
    let signal = if medium == Medium::Wifi && radio {
        wlan.map(|w| unsafe { w.rssiValue() } as i16)
            .filter(|v| (-127..0).contains(v))
    } else {
        None
    };
    Some(Route {
        device,
        gateway,
        medium,
        vpn: Some(vpn),
        radio: signal.ok_or(Missing::Unsupported),
    })
}

pub fn ping(ip: Ipv4Addr) -> Probe {
    let output = Command::new("/sbin/ping")
        .args(["-n", "-c", "1", "-W", "750", "-t", "1", &ip.to_string()])
        .env("LC_ALL", "C")
        .output();
    let Ok(result) = output else {
        return Probe::Absent(Missing::Unsupported);
    };
    if result.status.code() == Some(2) {
        return Probe::Timeout;
    }
    let out = String::from_utf8_lossy(&result.stdout);
    let elapsed = out
        .split_once("time=")
        .and_then(|(_, tail)| tail.split_whitespace().next())
        .and_then(|ms| ms.parse::<f64>().ok());
    match elapsed {
        Some(ms) if result.status.success() => Probe::Hit(ms.round() as u32),
        _ => Probe::Absent(Missing::Unsupported),
    }
}
