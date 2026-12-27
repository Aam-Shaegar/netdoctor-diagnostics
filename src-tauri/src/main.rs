#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use tauri::Manager;

fn main() {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args == ["--self-check"] {
        if let Err(err) = netdoctor_desktop::check() {
            eprintln!("{err}");
            std::process::exit(1);
        }
        return;
    }
    let clear = args == ["--erase-local-data", "--confirm-netdoctor"];
    tauri::Builder::default()
        .setup(move |app| {
            let path = app.path().app_local_data_dir()?;
            netdoctor_desktop::attach(app, &path, clear)
        })
        .invoke_handler(tauri::generate_handler![
            netdoctor_desktop::commands::execute
        ])
        .run(tauri::generate_context!())
        .expect("Не удалось запустить NetDoctor")
}
