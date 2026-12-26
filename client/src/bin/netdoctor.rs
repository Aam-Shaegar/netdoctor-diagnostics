use netdoctor::app::Desktop;
use netdoctor::domain::{Fault, Result, Symptom};
use netdoctor::service::BeginSession;
use netdoctor::transport::Request;
use std::io::{BufRead, Write};
use std::path::PathBuf;
use std::time::Duration;

fn execute() -> Result<()> {
    let dir = std::env::var_os("ND_LOCAL_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(".local"));
    let _profile = netdoctor::adapters::profile::Profile::acquire(&dir)?;
    let mut client = Desktop::portable(&dir)?;
    let args: Vec<_> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("replay") => {
            let item = client.execute(Request::Replay)?;
            println!("{}", item["summary"]);
        }
        Some("check" | "background") => {
            let background = args[0] == "background";
            let duration_secs = match args.get(1) {
                Some(x) => x.parse().map_err(|_| Fault::Invalid)?,
                None => {
                    if background {
                        3600
                    } else {
                        15
                    }
                }
            };
            client.execute(Request::Begin {
                settings: BeginSession {
                    background,
                    duration_secs,
                    budget_kb: if background { 120_000 } else { 10_000 },
                    symptom: Symptom::Disconnect,
                    radio: false,
                    gateway: false,
                },
            })?;
            loop {
                let wait = client.tick();
                let state = client.execute(Request::State)?;
                if !state["problem"].is_null() {
                    return Err(Fault::Unavailable);
                }
                if state["active"].is_null() {
                    let id = serde_json::from_value(state["last"].clone())
                        .map_err(|_| Fault::NotFound)?;
                    let item = client.execute(Request::Open { id })?;
                    println!("{}", item["summary"]);
                    break;
                }
                std::thread::sleep(Duration::from_millis(wait));
            }
        }
        Some("stdio") => {
            for line in std::io::stdin().lock().lines() {
                let data = line.map_err(|_| Fault::Unavailable)?;
                client.tick();
                let result = serde_json::from_str::<Request>(&data)
                    .map_err(|_| Fault::Invalid)
                    .and_then(|request| client.execute(request));
                println!(
                    "{}",
                    match result {
                        Ok(value) => serde_json::json!({"value":value}),
                        Err(error) => serde_json::json!({"error":error.to_string()}),
                    }
                );
                std::io::stdout().flush().map_err(|_| Fault::Unavailable)?;
            }
        }
        _ => return Err(Fault::Invalid),
    }
    Ok(())
}

fn main() -> std::process::ExitCode {
    if let Err(error) = execute() {
        eprintln!("{error}");
        return std::process::ExitCode::FAILURE;
    }
    std::process::ExitCode::SUCCESS
}
