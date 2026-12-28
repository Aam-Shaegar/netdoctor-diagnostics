use crate::Client;
use netdoctor::transport::Request;
use serde_json::Value;
use tauri::State;

#[tauri::command]
pub async fn execute(
    client: State<'_, Client>,
    input: Request,
    _window: tauri::WebviewWindow,
) -> Result<Value, String> {
    #[cfg(windows)]
    if matches!(input, Request::State) {
        crate::background::listen(&_window);
    }
    let owned = client.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut app = owned.lock().map_err(|_| "Перезапустите приложение")?;
        app.execute(input).map_err(|e| e.to_string())
    })
    .await
    .map_err(|_| "Не удалось выполнить команду")?
}
