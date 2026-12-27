use crate::domain::*;
use uuid::Uuid;

pub fn replay_e8(utc_ms: u64) -> Result<Session> {
    let mut session = Session::new(Uuid::new_v4(), utc_ms, Symptom::Call);
    session.synthetic = true;
    for (offset, medium, change) in [
        (0, Medium::Wifi, Change::Start),
        (180 * SECOND, Medium::Ethernet, Change::Cable),
    ] {
        let wifi = medium == Medium::Wifi;
        let link = Connection {
            medium,
            vpn: Some(false),
            radio_dbm: if wifi {
                Ok(-71)
            } else {
                Err(Missing::Unsupported)
            },
            generation: u64::from(!wifi),
        };
        session.start(offset, link, change)?;
        let interval = session.current()?;
        for i in 0..180 {
            let at_ms = offset + i * SECOND;
            let lost = wifi && (78..96).contains(&i);
            let delay = ((i * 7919 + 177 * i * i + 419) % 103 % 17) as u32;
            interval.record(Sample {
                at_ms,
                gateway: if lost {
                    Probe::Timeout
                } else {
                    Probe::Hit(2 + delay / 4)
                },
                alpha: if lost || (wifi && i == 96) {
                    Probe::Timeout
                } else {
                    Probe::Hit(21 + delay)
                },
                beta: if lost {
                    Probe::Timeout
                } else {
                    Probe::Hit(29 + delay)
                },
                dns: Probe::Hit(8 + delay),
                tcp: Probe::Absent(Missing::Skipped),
                load_missing: None,
                health: [Health::Up; 2],
                load_bytes: 0,
            })?;
            if wifi && i == 85 {
                interval.mark(at_ms)?;
            }
        }
    }
    session.finish(360 * SECOND)?;
    Ok(session)
}
