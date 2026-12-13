fn main() {
    let dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../tokenizers");
    let rev = std::process::Command::new("git")
        .args(["-C", dir.to_str().unwrap(), "describe", "--always", "--dirty", "--abbrev=10"])
        .output()
        .ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_else(|| std::env::var("TOKENIZERS_REV").unwrap_or_else(|_| "unknown".into()));
    println!("cargo:rustc-env=TOKENIZERS_REV={rev}");
    println!("cargo:rerun-if-env-changed=TOKENIZERS_REV");
}
