use netdoctor::adapters::DeviceClock;
use netdoctor::adapters::model::{Bundle, features};
use netdoctor::domain::{RULESET, WindowStats, diagnose};
use netdoctor::example::replay_e8;
use netdoctor::service::Clock;
use serde::Deserialize;
use serde_json::json;
use std::io::BufRead;
use std::path::Path;
use std::time::Instant;

#[derive(Deserialize)]
struct Pair {
    first: WindowStats,
    after: Option<WindowStats>,
}

fn evaluate(bundle: &Bundle, pair: &Pair, now: u64) -> Result<(), String> {
    let second = pair.after.as_ref();
    let x = features(&pair.first, second).ok_or("Недопустимый пример")?;
    let start = Instant::now();
    let p = bundle
        .probabilities(&pair.first, second, now)
        .map_err(|why| format!("{why:?}"))?;
    let micros = start.elapsed().as_micros();
    let rule = diagnose(second.unwrap_or(&pair.first), second.map(|_| &pair.first));
    println!(
        "{}",
        json!({"features": x, "p":p, "rules":rule,"ruleset":RULESET,"us":micros})
    );
    Ok(())
}

fn main() -> Result<(), String> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [path, public] = &args[..] else {
        return Err("Укажите пакет и открытый ключ".to_owned());
    };
    let now = DeviceClock::default().utc_ms();
    let bundle = Bundle::load(Path::new(path), public, now).map_err(|why| format!("{why:?}"))?;
    let e8 = replay_e8(now).map_err(|e| e.to_string())?;
    for n in 0..2 {
        let pair = Pair {
            first: WindowStats::from(&e8.intervals[0]),
            after: (n == 1).then(|| WindowStats::from(&e8.intervals[1])),
        };
        println!("{}", json!({"first":pair.first,"after":pair.after}));
        evaluate(&bundle, &pair, now)?;
    }
    for line in std::io::stdin().lock().lines() {
        let pair: Pair =
            serde_json::from_str(&line.map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
        evaluate(&bundle, &pair, now)?;
    }
    Ok(())
}
