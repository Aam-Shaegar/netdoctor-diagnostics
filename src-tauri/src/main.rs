#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod setup;
use netdoctor::adapters::profile::Profile;
use netdoctor::adapters::seal::LocalKey;
use netdoctor::app::Desktop;
use netdoctor::transport::Request;
use serde_json::Value;
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::{Manager, State};

type Client = Arc<Mutex<Desktop>>;

#[tauri::command]
async fn execute(client: State<'_, Client>, input: Request) -> Result<Value, String> {
    let owned = client.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut app = owned.lock().map_err(|_| "Перезапустите приложение")?;
        app.execute(input).map_err(|e| e.to_string())
    })
    .await
    .map_err(|_| "Не удалось выполнить команду")?
}

fn main() {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args == ["--self-check"] {
        if let Err(err) = setup::check() {
            eprintln!("{err}");
            std::process::exit(1);
        }
        return;
    }
    let clear = args == ["--erase-local-data", "--confirm-netdoctor"];
    tauri::Builder::default()
        .setup(move |app| {
            let path = app.path().app_local_data_dir()?;
            let profile = Profile::acquire(&path)?;
            if clear {
                profile.clear(&LocalKey::platform(path.join("queue.key")))?;
                std::process::exit(0)
            }
            app.manage(profile);
            let client = Arc::new(Mutex::new(setup::initialize(&path)?));
            let timer = Arc::downgrade(&client);
            app.manage(client);
            std::thread::spawn(move || {
                while let Some(client) = timer.upgrade() {
                    let delay = match client.lock() {
                        Ok(mut app) => app.tick(),
                        Err(_) => break,
                    };
                    drop(client);
                    std::thread::sleep(Duration::from_millis(delay));
                }
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![execute])
        .run(tauri::generate_context!())
        .expect("Не удалось запустить NetDoctor")
}
