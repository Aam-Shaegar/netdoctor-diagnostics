use netdoctor::adapters::distribution::Distribution;
use std::path::Path;
use std::process::{Command, ExitCode};

fn run(args: &[String]) -> Result<(), Box<dyn std::error::Error>> {
    let [action, folder, extra @ ..] = args else {
        return Err("Нужны команда и каталог установленных версий".into());
    };
    let target = format!("{}-{}", std::env::consts::OS, std::env::consts::ARCH);
    let executable = if cfg!(target_os = "macos") {
        "payload/NetDoctor.app/Contents/MacOS/netdoctor-desktop"
    } else if cfg!(windows) {
        "payload/netdoctor-desktop.exe"
    } else {
        return Err("Нужна поддерживаемая ОС".into());
    };
    let updater = Distribution {
        root: Path::new(folder),
        public: option_env!("ND_RELEASE_PUBLIC_KEY")
            .ok_or("Не задан доверенный издатель при сборке")?,
        target: &target,
        executable,
        probe: |path| {
            Ok(Command::new(path)
                .arg("--self-check")
                .output()?
                .status
                .success())
        },
    };
    let result = match (action.as_str(), extra) {
        ("verify", [source]) => updater.verify(Path::new(source))?,
        ("install" | "test", [source]) => updater.install(Path::new(source), action == "test")?,
        ("rollback", []) => updater.rollback()?,
        ("remove", [choice]) if matches!(choice.as_str(), "keep-history" | "erase-history") => {
            if choice == "erase-history" {
                let (_, path) = updater.active()?;
                if !Command::new(path)
                    .args(["--erase-local-data", "--confirm-netdoctor"])
                    .status()?
                    .success()
                {
                    return Err("Не удалось удалить локальные данные. Закройте приложение и повторите.".into());
                }
            }
            updater.uninstall()?;
            println!("Установленные версии удалены");
            return Ok(());
        }
        ("revoke", [revision]) => {
            updater.block(revision.parse()?)?;
            println!("Сборка заблокирована");
            return Ok(());
        }
        ("status" | "run" | "check", []) => {
            let (release, path) = updater.active()?;
            if action == "run" {
                Command::new(path).spawn()?;
            } else if action == "check"
                && !Command::new(path).arg("--self-check").status()?.success()
            {
                return Err("Не пройдена проверка сборки".into());
            }
            release
        }
        _ => return Err(
            "Проверьте аргументы verify, test, install, rollback, revoke, status, run, remove или check"
                .into(),
        ),
    };
    println!("NetDoctor {} · сборка {}", result.version, result.revision);
    Ok(())
}

fn main() -> ExitCode {
    match run(&std::env::args().skip(1).collect::<Vec<_>>()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("{error}");
            ExitCode::FAILURE
        }
    }
}
