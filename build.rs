use std::{env, path::PathBuf, process::Command};

fn main() {
    println!("cargo:rerun-if-changed=platform/ax.m");
    println!("cargo:rerun-if-changed=platform/record_mac.h");
    let os = env::var("CARGO_CFG_TARGET_OS").unwrap();
    if os != "linux" && os != "macos" {
        return;
    }
    println!("cargo:rerun-if-changed=platform/detector.c");
    println!("cargo:rerun-if-changed=platform/third_party/onnxruntime/onnxruntime_c_api.h");
    println!("cargo:rerun-if-env-changed=CC");
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    let mut compiler = Command::new(env::var_os("CC").unwrap_or_else(|| "cc".into()));
    if os == "macos" {
        let arch = env::var("CARGO_CFG_TARGET_ARCH").unwrap();
        compiler.args(["-arch", if arch == "aarch64" { "arm64" } else { &arch }]);
    }
    let status = compiler
        .args([
            "-shared",
            "-fPIC",
            "-O3",
            "-Wall",
            "-Wextra",
            "-Werror",
            "platform/detector.c",
            "-lm",
            "-o",
        ])
        .arg(out.join("detector.so"))
        .status()
        .expect("C compiler required");
    assert!(status.success(), "detector bridge compilation failed");
    if os != "macos" {
        return;
    }
    let arch = match env::var("CARGO_CFG_TARGET_ARCH").unwrap().as_str() {
        "aarch64" => "arm64",
        "x86_64" => "x86_64",
        _ => panic!("unsupported macOS architecture"),
    };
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
            "-framework",
            "CoreMedia",
            "-framework",
            "AVFoundation",
            "-framework",
            "CoreVideo",
            "platform/ax.m",
            "-o",
        ])
        .arg(out.join("libmagister_ax.dylib"))
        .status()
        .expect("Xcode command line tools required");
    assert!(status.success(), "macOS AX provider compilation failed");
}
