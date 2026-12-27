use netdoctor::{domain::*, example::replay_e8};

#[test]
fn nd01_two_connections() {
    let session = replay_e8(0).unwrap();
    let first = WindowStats::from(&session.intervals[0]);
    let second = WindowStats::from(&session.intervals[1]);
    assert_eq!(first.duration_ms, 180_000);
    assert_eq!(first.gateway.attempts, 180);
    assert_eq!(first.gateway.missed, 18);
    assert_eq!(first.gateway.loss, Some(0.1));
    assert_eq!(first.alpha.missed, 19);
    assert_eq!(first.tcp.as_ref().unwrap().loss, None);
    assert_eq!(first.tcp.as_ref().unwrap().missing["skipped"], 180);
    assert_eq!(first.deviation_ms, Some(78_000));
    assert_eq!(first.simultaneous, Some(0.1));
    assert_eq!(second.gateway.missed, 0);
    assert_eq!(second.alpha.attempts, 180);
    assert_eq!(diagnose(&first, None).action, Action::Compare);
    let refined = diagnose(&second, Some(&first));
    assert_eq!(refined.action, Action::MoveNear);
    assert_eq!(refined.cause, Some(Cause::Wireless));
    let bytes = serde_json::to_vec(&refined).unwrap();
    assert_eq!(serde_json::from_slice::<Advice>(&bytes).unwrap(), refined);
}

#[test]
fn nd02_silent_gateway_does_not_prove_outage() {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[1];
    for s in &mut interval.samples {
        s.gateway = Probe::Timeout;
    }
    let stats = WindowStats::from(&*interval);
    assert_eq!(stats.gateway.loss, Some(1.0));
    assert_eq!(stats.gateway.median_ms, None);
    assert!(stats.alpha.steady() && stats.beta.steady());
    let explanation = diagnose(&stats, None);
    assert_eq!(explanation.evidence, Evidence::GatewaySilent);
    assert_eq!(explanation.cause, None);
}

#[test]
fn no_attempts_no_loss_and_denied_is_not_zero() {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[0];
    interval.link.radio_dbm = Err(Missing::Denied);
    for s in &mut interval.samples {
        s.gateway = Probe::Absent(Missing::Unsupported);
    }
    let stats = WindowStats::from(&*interval);
    assert_eq!(stats.gateway.attempts, 0);
    assert_eq!(stats.gateway.loss, None);
    assert_eq!(stats.gateway.missing["unsupported"], 180);
    assert_eq!(stats.radio_dbm, None);
    assert_eq!(stats.radio_missing, Some(Missing::Denied));
    assert_eq!(stats.simultaneous, None);
    interval.samples.clear();
    let empty = WindowStats::from(&*interval);
    assert_eq!(diagnose(&empty, None).evidence, Evidence::Insufficient);
}

#[test]
fn unknown_or_one_point_cannot_indicate_line_failure() {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[1];
    for s in &mut interval.samples {
        s.alpha = Probe::Timeout;
    }
    assert_eq!(
        diagnose(&WindowStats::from(&*interval), None).evidence,
        Evidence::OneSlow
    );
    for s in &mut interval.samples {
        s.beta = Probe::Timeout;
        s.health = [Health::Unknown; 2];
    }
    assert_eq!(diagnose(&WindowStats::from(&*interval), None).cause, None);
    for s in &mut interval.samples {
        s.health = [Health::Up; 2];
    }
    assert_eq!(
        diagnose(&WindowStats::from(&*interval), None).action,
        Action::CheckLine
    );
    interval.link.vpn = Some(true);
    assert_eq!(diagnose(&WindowStats::from(&*interval), None).cause, None);
}

#[test]
fn monotonic_and_closed_interval() {
    let mut session = replay_e8(0).unwrap();
    let mut one = session.intervals[0].clone();
    assert!(one.mark(181_000).is_err());
    one.end_ms = None;
    assert!(one.mark(2).is_err());
    assert!(one.record(one.samples[0]).is_err());
    assert!(one.close(1).is_err());
    assert!(session.start(361_000, one.link, Change::Resume).is_err());
}

#[test]
fn nearest_rank_does_not_turn_missing_values_into_latency() {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[0];
    interval.samples.truncate(4);
    for (sample, value) in interval.samples.iter_mut().zip([10, 4, 17, 7]) {
        sample.alpha = Probe::Hit(value);
    }
    let series = WindowStats::from(&*interval).alpha;
    assert_eq!(series.median_ms, Some(8.5));
    assert_eq!(series.p95_ms, Some(17));
    assert_eq!(series.spread_ms, Some(13));
}

#[test]
fn nd03_only_status_known_at_mark() {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[0];
    interval.samples[85].health = [Health::Down, Health::Up];
    let window = WindowStats::from(&*interval);
    assert_eq!(window.health[0], Health::Down);
    let response = diagnose(&window, None);
    assert_eq!(response.evidence, Evidence::InstrumentDown);
    assert_eq!(response.cause, None);
    assert_eq!(window.beta.attempts, 180);
    interval.samples.drain(0..86);
    assert_eq!(WindowStats::from(&*interval).health, [Health::Unknown; 2]);
}

#[test]
fn cable_comparison_needs_two_stable_points_and_comparable_load() {
    let session = replay_e8(0).unwrap();
    let first = WindowStats::from(&session.intervals[0]);
    let second = WindowStats::from(&session.intervals[1]);
    let mut broken = second.clone();
    broken.beta = first.beta.clone();
    assert_eq!(diagnose(&broken, Some(&first)).evidence, Evidence::OneSlow);
    let mut incomplete = first;
    incomplete.load_failures = 1;
    assert_ne!(
        diagnose(&second, Some(&incomplete)).evidence,
        Evidence::CableStable
    );
}

#[test]
fn latency_at_all_points_suggests_a_light_test_without_naming_a_cause() {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[0];
    for s in &mut interval.samples {
        s.gateway = Probe::Hit(310);
        s.alpha = Probe::Hit(430);
        s.beta = Probe::Hit(420);
    }
    let case = diagnose(&WindowStats::from(&*interval), None);
    assert_eq!(case.cause, None);
    assert_eq!(case.evidence, Evidence::Load);
    assert_eq!(case.action, Action::PauseLoad);
}

#[test]
fn wireless_requires_matching_missed_replies_before_comparison() {
    let source = replay_e8(0).unwrap();
    let mut before = WindowStats::from(&source.intervals[0]);
    assert_eq!(diagnose(&before, None).cause, Some(Cause::Wireless));
    before.simultaneous = Some(0.0);
    let separate = diagnose(&before, None);
    assert_eq!(separate.cause, None);
    assert_eq!(separate.action, Action::Compare);
    before.simultaneous = Some(0.1);
    before.dns = before.alpha.clone();
    assert_eq!(diagnose(&before, None).cause, None);
    before.dns = WindowStats::from(&source.intervals[0]).dns;
    before.gateway.missing.insert("denied".into(), 2);
    assert_eq!(diagnose(&before, None).cause, None);
}

#[test]
fn isolated_target_needs_a_healthy_reference_and_repetition() {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[1];
    for s in &mut interval.samples {
        s.alpha = Probe::Timeout;
    }
    let mut window = WindowStats::from(&*interval);
    let assessment = diagnose(&window, None);
    assert_eq!(assessment.cause, Some(Cause::External));
    assert_eq!(assessment.action, Action::Repeat);
    assert_eq!(assessment.evidence, Evidence::OneSlow);
    window.health[0] = Health::Unknown;
    assert_eq!(diagnose(&window, None).cause, None);
    window.health[0] = Health::Up;
    window.vpn = None;
    assert_eq!(diagnose(&window, None).cause, None);
    window.vpn = Some(false);
    window.alpha = window.beta.clone();
    window.alpha.attempts = 5;
    window.alpha.missed = 1;
    window.alpha.loss = Some(0.2);
    assert_eq!(diagnose(&window, None).cause, None);
    window.beta = window.alpha.clone();
    assert_ne!(diagnose(&window, None).cause, Some(Cause::Beyond));
}
