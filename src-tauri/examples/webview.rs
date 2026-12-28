use netdoctor::domain::Symptom;
use netdoctor::service::BeginSession;
use netdoctor::transport::Request;
use netdoctor_desktop::Client;
use serde_json::{Value, json};
use std::sync::atomic::{AtomicU8, Ordering};
use std::time::{Duration, Instant};
use tauri::{Manager, State, webview::PageLoadEvent};

struct Screen(AtomicU8);

#[tauri::command]
fn observed(screen: State<'_, Screen>, result: String) {
    let status = match result.as_str() {
        "example" => 1,
        "background" => 2,
        "restored" => 4,
        _ => 3,
    };
    screen.0.store(status, Ordering::Release);
}

fn run(client: &Client, input: Request) -> Result<Value, Box<dyn std::error::Error>> {
    Ok(client
        .lock()
        .map_err(|_| "Повреждено состояние приложения")?
        .execute(input)?)
}

#[cfg(windows)]
fn exercise_restore(
    app: &tauri::AppHandle,
    screen: &Screen,
) -> Result<(), Box<dyn std::error::Error>> {
    let window = app
        .get_webview_window("main")
        .ok_or("Нет окна для проверки")?;
    let render = app.state::<std::sync::Arc<netdoctor_desktop::background::Renderer>>();
    let wait = |check: &dyn Fn() -> bool| {
        let start = Instant::now();
        while !check() {
            if start.elapsed() >= Duration::from_secs(16) {
                return Err("Не подтверждён переход видимости WebView");
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        Ok(())
    };
    window.minimize()?;
    wait(&|| render.hidden())?;
    std::thread::sleep(Duration::from_millis(500));
    window.unminimize()?;
    wait(&|| !render.hidden() && render.counts().1 > 0)?;
    window.eval(include_str!("../../tests/restore.mjs"))?;
    wait(&|| screen.0.load(Ordering::Acquire) == 4)?;
    Ok(())
}

fn inspect(
    app: &tauri::AppHandle,
    seconds: u64,
    _restore: bool,
) -> Result<Value, Box<dyn std::error::Error>> {
    let client = app.state::<Client>();
    let screen = app.state::<Screen>();
    let start = Instant::now();
    loop {
        if start.elapsed() > Duration::from_secs(seconds + 45) {
            return Err("WebView не подтвердил завершение за отведённое время".into());
        }
        let status = screen.0.load(Ordering::Acquire);
        if status == 3 || (status > 0 && status != if seconds > 0 { 2 } else { 1 }) {
            return Err("Содержимое нативного окна не совпало со сценарием".into());
        }
        if status != 0 {
            let completed = client
                .lock()
                .map_err(|_| "Повреждено состояние приложения")?
                .finished_session()?;
            if let Some(id) = completed {
                let record = run(&client, Request::Open { id })?;
                let summary = &record["summary"];
                if record["session"]["synthetic"] != (seconds == 0)
                    || run(&client, Request::Transfers)? != json!([])
                {
                    return Err("Неверная запись или непустая очередь".into());
                }
                if seconds == 0
                    && (summary["first"]["cause"] != "wireless"
                        || summary["refined"]["action"] != "move_near"
                        || run(&client, Request::Preview { id }).is_ok())
                {
                    return Err("Ошибка примера E8 или его изоляции".into());
                }
                #[cfg(windows)]
                if _restore {
                    exercise_restore(app, &screen)?;
                }
                #[cfg(windows)]
                let (suspensions, restores) = app
                    .state::<std::sync::Arc<netdoctor_desktop::background::Renderer>>()
                    .counts();
                #[cfg(not(windows))]
                let (suspensions, restores) = (0, 0);
                let output = json!({"render_suspends":suspensions, "render_restores":restores, "runtime":"tauri-webview","seconds":seconds,"rules":summary["rules"],
                  "intervals":summary["intervals"],"initial":record["predictions"][0]["status"],
                  "model":record["predictions"][1]["status"],"shadow":record["predictions"][1]["shadow"],
                  "version":record["predictions"][1]["version"],"sent":0});
                run(&client, Request::Delete { id })?;
                if run(&client, Request::History)? != json!([]) {
                    return Err("После удаления осталась история".into());
                }
                return Ok(output);
            }
        }
        std::thread::sleep(Duration::from_millis(if seconds > 0 { 1000 } else { 100 }));
    }
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let arguments = std::env::args().skip(1).collect::<Vec<_>>();
    if matches!(arguments.as_slice(), [op, _] if op == "background-measured") {
        let mut signal = [0];
        std::io::Read::read_exact(&mut std::io::stdin(), &mut signal)?;
        if signal != [1] {
            return Err("Счётчик нагрузки не готов".into());
        }
    }
    let restore = cfg!(windows) && arguments == ["restore"];
    let seconds = match arguments.as_slice() {
        [] => 0,
        [_] if restore => 0,
        [op, duration] if op == "background" || op == "background-measured" => {
            duration.parse::<u64>()?
        }
        _ => return Err("Ожидается вызов без аргументов или background и длительность".into()),
    };
    if !arguments.is_empty() && !restore && !(30..=86400).contains(&seconds) {
        return Err("Недопустимый срок теста".into());
    }
    let temp = tempfile::tempdir()?;
    let path = temp.path().join("profile");
    let mut context = tauri::generate_context!();
    let config = context.config_mut();
    config.identifier = "app.netdoctor.webviewtest".into();
    let window = config.app.windows.first_mut().ok_or("Нет главного окна")?;
    window.visible = restore;
    window.focus = restore;
    window.incognito = true;
    #[cfg(windows)]
    {
        window.data_directory = Some(temp.path().join("webview"));
    }
    let app = tauri::Builder::default()
        .manage(Screen(AtomicU8::new(0)))
        .setup(move |app| {
            #[cfg(target_os = "macos")]
            app.set_activation_policy(tauri::ActivationPolicy::Accessory);
            netdoctor_desktop::attach(app, &path, false)?;
            let client = app.state::<Client>();
            if seconds > 0 {
                if run(&client, Request::State)?["lab"] != true {
                    return Err("Нужна сборка только с локальными измерителями".into());
                }
                run(
                    &client,
                    Request::Begin {
                        settings: BeginSession {
                            symptom: Symptom::Call,
                            background: true,
                            duration_secs: seconds,
                            budget_kb: 120000,
                            gateway: false,
                            radio: false,
                        },
                    },
                )?;
            }
            let handle = app.handle().clone();
            std::thread::spawn(move || match inspect(&handle, seconds, restore) {
                Ok(result) => {
                    println!("{result}");
                    handle.exit(0);
                }
                Err(error) => {
                    eprintln!("{error}");
                    handle.exit(1);
                }
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            netdoctor_desktop::commands::execute,
            observed
        ])
        .on_page_load(|view, payload| {
            if payload.event() == PageLoadEvent::Finished
                && view.eval(include_str!("../../tests/webview.mjs")).is_err()
            {
                view.app_handle().exit(1);
            }
        })
        .build(context)?;
    let result = app.run_return(|_, _| {});
    drop(temp);
    if result != 0 {
        std::process::exit(result)
    }
    Ok(())
}
