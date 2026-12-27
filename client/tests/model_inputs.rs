use netdoctor::{adapters::model::features, domain::*, example::replay_e8};

#[test]
fn reject_invalid_mask_quantile_and_overlap() {
    let source = replay_e8(0).unwrap();
    let mut first = WindowStats::from(&source.intervals[0]);
    let first_len = features(&first, None).unwrap().len();
    first.medium = Medium::Ethernet;
    first.radio_dbm = Some(-72);
    assert_eq!(features(&first, None), None);
    first.medium = Medium::Wifi;
    assert_eq!(features(&first, None).unwrap().len(), 29);
    first.radio_dbm = None;
    assert!((28..=29).contains(&first_len));
    assert_eq!(features(&first, None).unwrap().len(), 28);
    first.simultaneous = Some(1.1);
    assert_eq!(features(&first, None), None);
    first.simultaneous = Some(0.1);
    first.gateway.spread_ms = Some(60_001);
    assert_eq!(features(&first, None), None);
}
