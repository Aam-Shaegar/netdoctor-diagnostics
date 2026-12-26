use netdoctor::app::Desktop;
use netdoctor::transport::Request;
use std::path::Path;

pub fn initialize(path: &Path) -> netdoctor::domain::Result<Desktop> {
    let app = Desktop::open(path)?;
    #[cfg(nd_model_seed)]
    let app = {
        let mut desktop = app;
        if !path.join("models/selection.json").exists() {
            let input: [(&str, &[u8]); 4] = [
                (
                    "manifest.json",
                    include_bytes!(concat!(env!("ND_SEED"), "/manifest.json")),
                ),
                (
                    "manifest.sig",
                    include_bytes!(concat!(env!("ND_SEED"), "/manifest.sig")),
                ),
                (
                    "basic.onnx",
                    include_bytes!(concat!(env!("ND_SEED"), "/basic.onnx")),
                ),
                (
                    "radio.onnx",
                    include_bytes!(concat!(env!("ND_SEED"), "/radio.onnx")),
                ),
            ];
            desktop.seed(&input);
        }
        desktop
    };
    Ok(app)
}

pub fn check() -> Result<(), Box<dyn std::error::Error>> {
    let dir = tempfile::tempdir()?;
    let mut app = initialize(dir.path())?;
    let result = app.execute(Request::Replay)?;
    let windows = &result["summary"]["intervals"];
    if windows[0]["gateway"]["missed"] != 18
        || windows[0]["alpha"]["missed"] != 19
        || windows[1]["gateway"]["missed"] != 0
        || result["summary"]["refined"]["action"] != "move_near"
        || !app
            .execute(Request::Transfers)?
            .as_array()
            .is_some_and(Vec::is_empty)
    {
        return Err("Не пройдена проверка E8".into());
    }
    let report = serde_json::json!({"scenario":"ND-01","sent":0,"windows":windows,"predictions":result["predictions"],"decision":result["summary"]["refined"]});
    println!("{report}");
    Ok(())
}
