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

#[test]
fn past_outage_is_not_reclassified_after_an_observer_recovers() {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[1];
    for s in &mut interval.samples[10..30] {
        s.alpha = Probe::Timeout;
        s.beta = Probe::Timeout;
        s.health = [Health::Down, Health::Unknown];
    }
    let report = WindowStats::from(&*interval);
    assert_eq!(report.health, [Health::Down, Health::Unknown]);
    assert_eq!(report.alpha.missed, 20);
    assert_eq!(diagnose(&report, None).evidence, Evidence::InstrumentDown);
    for s in &mut interval.samples[10..30] {
        s.health = [Health::Unknown; 2];
    }
    assert_eq!(diagnose(&WindowStats::from(&*interval), None).cause, None);
}

#[test]
fn old_status_before_a_mark_is_not_current() {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[0];
    interval.samples.truncate(20);
    assert_eq!(WindowStats::from(&*interval).health, [Health::Unknown; 2]);
}

#[test]
fn isolated_windows_and_a_single_reply_do_not_define_a_baseline() {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[0];
    interval.samples.drain(0..69);
    interval.samples.truncate(12);
    let mut separated = interval.clone();
    for s in &mut separated.samples[9..] {
        s.at_ms += 600_000;
    }
    separated.end_ms = Some(820_000);
    assert_eq!(WindowStats::from(&separated).deviation_ms, None);
    for s in &mut interval.samples[1..9] {
        s.alpha = Probe::Absent(Missing::Instrument);
    }
    assert_eq!(WindowStats::from(&*interval).deviation_ms, None);
    for s in &mut interval.samples[1..5] {
        s.alpha = Probe::Hit(25);
    }
    assert_eq!(WindowStats::from(&*interval).deviation_ms, Some(78_000));
}

#[test]
fn the_line_requires_paired_measurements_and_cable_requires_shared_loss() {
    let source = replay_e8(0).unwrap();
    let mut before = WindowStats::from(&source.intervals[0]);
    let mut cable = WindowStats::from(&source.intervals[1]);
    before.simultaneous = Some(0.0);
    assert_ne!(
        diagnose(&cable, Some(&before)).evidence,
        Evidence::CableStable
    );
    before.simultaneous = Some(0.1);
    cable.dns = before.alpha.clone();
    assert_ne!(
        diagnose(&cable, Some(&before)).evidence,
        Evidence::CableStable
    );
    cable.dns = before.dns.clone();
    cable.alpha = before.alpha.clone();
    cable.beta = before.beta.clone();
    assert_eq!(diagnose(&cable, None).cause, Some(Cause::Beyond));
    cable.gateway.missing.insert("skipped".to_owned(), 1);
    cable.gateway.attempts -= 1;
    assert_eq!(diagnose(&cable, None).cause, None);
}

fn variable_delay() -> WindowStats {
    let mut session = replay_e8(0).unwrap();
    let interval = &mut session.intervals[0];
    for (i, s) in interval.samples.iter_mut().enumerate() {
        let delay = 68 + (i % 6) as u32 * 70;
        s.gateway = Probe::Hit(delay);
        s.alpha = Probe::Hit(delay + 21);
        s.beta = Probe::Hit(delay + 29);
    }
    WindowStats::from(&*interval)
}

#[test]
fn shared_variable_delay_offers_a_reversible_test_without_identifying_the_source() {
    let mut window = variable_delay();
    for medium in [Medium::Wifi, Medium::Ethernet] {
        window.medium = medium;
        let output = diagnose(&window, None);
        assert_eq!(output.cause, Some(Cause::Load));
        assert_eq!(output.evidence, Evidence::Load);
        assert_eq!(output.action, Action::PauseLoad);
        assert_eq!(output.confidence, None);
    }
    for series in [&mut window.gateway, &mut window.alpha, &mut window.beta] {
        series.median_ms = Some(150.0);
        series.p95_ms = Some(251);
        series.spread_ms = Some(125);
        series.attempts = 30;
    }
    window.gateway.median_ms = Some(50.0);
    window.gateway.spread_ms = Some(215);
    window.dns.attempts = 30;
    window.duration_ms = 60_000;
    assert_eq!(diagnose(&window, None).cause, Some(Cause::Load));
    for series in [
        &mut window.gateway,
        &mut window.alpha,
        &mut window.beta,
        &mut window.dns,
    ] {
        series.attempts = 29;
    }
    assert_eq!(diagnose(&window, None).cause, None);
}

#[test]
fn ambiguous_delay_keeps_the_load_hypothesis_hidden() {
    fn abstain(change: impl FnOnce(&mut WindowStats)) {
        let mut window = variable_delay();
        change(&mut window);
        let guess = diagnose(&window, None);
        assert_eq!(guess.cause, None);
        assert_ne!(guess.action, Action::CheckLine);
    }
    abstain(|s| s.duration_ms = 59_999);
    abstain(|s| s.vpn = None);
    abstain(|s| s.vpn = Some(true));
    abstain(|s| s.medium = Medium::Mobile);
    abstain(|s| s.medium = Medium::Other);
    abstain(|s| s.dns.p95_ms = Some(260));
    abstain(|s| s.dns.attempts -= 1);
    abstain(|s| s.load_bytes = 1024);
    abstain(|s| s.load_failures = 1);
    abstain(|s| s.health[0] = Health::Down);
    abstain(|s| s.health[1] = Health::Unknown);
    abstain(|s| s.gateway.median_ms = Some(49.5));
    abstain(|s| s.gateway.spread_ms = Some(124));
    abstain(|s| s.alpha.spread_ms = None);
    abstain(|s| s.beta.p95_ms = Some(250));
    abstain(|s| {
        s.alpha.missing.insert("denied".to_owned(), 1);
    });
    abstain(|s| {
        s.dns.missed = 1;
        s.dns.loss = Some(1.0 / 180.0);
    });
}
