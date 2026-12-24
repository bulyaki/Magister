use std::{env, path::PathBuf, process::Command};

fn main() {
    println!("cargo:rerun-if-changed=platform/ax.m");
    if env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("macos") {
        return;
    }
    let arch = match env::var("CARGO_CFG_TARGET_ARCH").unwrap().as_str() {
        "aarch64" => "arm64",
        "x86_64" => "x86_64",
        _ => panic!("unsupported macOS architecture"),
    };
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    let status = Command::new("xcrun")
        .args([
            "clang",
            "-arch",
            arch,
            "-dynamiclib",
            "-fobjc-arc",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-framework",
            "AppKit",
            "-framework",
            "ApplicationServices",
            "-framework",
            "ScreenCaptureKit",
            "platform/ax.m",
            "-o",
        ])
        .arg(out.join("libmagister_ax.dylib"))
        .status()
        .expect("Xcode command line tools required");
    assert!(status.success(), "macOS AX provider compilation failed");
}
