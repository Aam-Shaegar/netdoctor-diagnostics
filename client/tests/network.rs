use netdoctor::adapters::{Probes, SystemInterface, endpoint};
use netdoctor::domain::*;
use netdoctor::service::*;

#[test]
fn no_arbitrary_plaintext_or_redirect_target() {
    assert!(endpoint("http://localhost:8711").is_ok());
    assert!(endpoint("https://alpha.example.org").is_ok());
    for bad in [
        "http://site.example.org",
        "https://a.example.org/other",
        "file:///tmp",
        "https://u@localhost",
        "http://localhost:0",
    ] {
        assert!(endpoint(bad).is_err());
    }
}

#[test]
fn basic_without_icmp_or_radio() {
    let mut device = SystemInterface::default();
    let (mut probes, _) = Probes::configured(&device).unwrap();
    assert!(probes.local_only(), "Для теста нужна сборка стенда");
    let link = device.connection(false);
    assert_eq!(link.radio_dbm, Err(Missing::Denied));
    let observation = probes
        .measure(RecordObservation {
            at_ms: 123,
            gateway: false,
            load: false,
            link,
            suspended_ms: None,
        })
        .unwrap();
    assert_eq!(observation.gateway, Probe::Absent(Missing::Denied));
    assert_eq!(observation.load_bytes, 0);
    assert_eq!(observation.at_ms, 123);
    let unconfirmed = probes
        .measure(RecordObservation {
            at_ms: 124,
            gateway: false,
            load: true,
            link,
            suspended_ms: None,
        })
        .unwrap();
    assert_eq!(unconfirmed.load_missing, Some(Missing::Skipped));
    assert_eq!(unconfirmed.load_bytes, 0);
}
