#[cfg(windows)]
pub mod background;
pub mod commands;
mod setup;
use netdoctor::adapters::profile::Profile;
use netdoctor::adapters::seal::LocalKey;
use netdoctor::app::Desktop;
pub use setup::check;
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::Manager;

pub type Client = Arc<Mutex<Desktop>>;

pub fn attach(
    app: &mut tauri::App,
    path: &std::path::Path,
    clear: bool,
) -> Result<(), Box<dyn std::error::Error>> {
    let profile = Profile::acquire(path)?;
    if clear {
        profile.clear(&LocalKey::platform(path.join("queue.key")))?;
        std::process::exit(0)
    }
    app.manage(profile);
    #[cfg(windows)]
    app.manage(Arc::new(background::Renderer::default()));
    let client = Arc::new(Mutex::new(setup::initialize(path)?));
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
}
