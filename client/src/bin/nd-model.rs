use netdoctor::adapters::DeviceClock;
use netdoctor::adapters::registry::Registry;
use netdoctor::service::Clock;
use std::path::Path;

fn main() -> Result<(), String> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args.len() < 3 {
        return Err("Команда, каталог реестра, путь к доверенному открытому ключу и при установке каталог пакета".to_owned());
    }
    let public = std::fs::read_to_string(&args[2]).map_err(|_| "Не прочитан открытый ключ")?;
    let registry = Registry {
        root: Path::new(&args[1]),
        trusted: public.trim(),
        now: DeviceClock::default().utc_ms(),
    };
    let result = match (args[0].as_str(), args.len()) {
        ("install", 4) => registry.install(Path::new(&args[3])),
        ("rollback", 3) => registry.rollback(),
        _ => return Err("Ожидается install или rollback".to_owned()),
    };
    let active = result.map_err(|reason| format!("Пакет отклонён {reason:?}"))?;
    println!("{active}");
    Ok(())
}
