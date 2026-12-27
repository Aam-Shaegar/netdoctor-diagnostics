use netdoctor::adapters::DeviceClock;
use netdoctor::adapters::registry::{Control, Registry};
use netdoctor::ports::{DecisionStore, EpisodeStore};
use netdoctor::repository::LocalDb;
use netdoctor::service::{Clock, monitoring};
use std::path::Path;

fn main() -> Result<(), String> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [action, folder, extra @ ..] = args.as_slice() else {
        return Err("Нужны команда и каталог".to_owned());
    };
    let now = DeviceClock::default().utc_ms();
    let root = Path::new(folder);
    if matches!(action.as_str(), "stats" | "audit") && extra.len() <= 1 {
        let db = LocalDb::inspect(&root.join("history.sqlite")).map_err(|e| e.to_string())?;
        let decisions = db
            .decisions(now, extra.first().map(String::as_str))
            .map_err(|e| e.to_string())?;
        let report = if action == "stats" {
            let history = db.list(now).map_err(|e| e.to_string())?;
            serde_json::to_string(&monitoring(now, &history, &decisions))
        } else {
            serde_json::to_string(&decisions)
        };
        println!("{}", report.map_err(|_| "Невозможно прочитать журнал")?);
        return Ok(());
    }
    let public = if matches!(action.as_str(), "install" | "rollback" | "status") {
        let path = extra
            .first()
            .ok_or("Нужен путь к доверенному открытому ключу")?;
        std::fs::read_to_string(path).map_err(|_| "Не прочитан открытый ключ")?
    } else {
        String::new()
    };
    let registry = Registry {
        root,
        trusted: public.trim(),
        now,
    };
    let result = match (action.as_str(), extra) {
        ("install", [_, source]) => registry.install(Path::new(source)),
        ("rollback", [_]) => registry.rollback(),
        ("status", [_]) => registry.status(),
        ("disable-model", []) => registry.set(Control::Model, false),
        ("enable-model", []) => registry.set(Control::Model, true),
        ("disable-recommendations", []) => registry.set(Control::Recommendations, false),
        ("enable-recommendations", []) => registry.set(Control::Recommendations, true),
        ("revoke", [version]) => registry.revoke(version),
        _ => return Err("Проверьте параметры команды установки, отката, отзыва или аудита".into()),
    };
    let active = result.map_err(|reason| format!("Операция отклонена {reason:?}"))?;
    println!("{active}");
    Ok(())
}
