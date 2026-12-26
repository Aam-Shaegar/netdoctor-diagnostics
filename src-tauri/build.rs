fn main() {
    println!("cargo:rustc-check-cfg=cfg(nd_model_seed)");
    println!("cargo:rerun-if-env-changed=ND_MODEL_BUNDLE");
    if let Some(path) = std::env::var_os("ND_MODEL_BUNDLE") {
        let path = std::path::Path::new(&path)
            .canonicalize()
            .expect("Не найден каталог модели");
        println!("cargo:rerun-if-changed={}", path.display());
        println!("cargo:rustc-env=ND_SEED={}", path.display());
        println!("cargo:rustc-cfg=nd_model_seed");
    }
    tauri_build::build()
}
