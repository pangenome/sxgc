use std::{env, path::PathBuf, process::Command};
fn main() {
    assert_eq!(env::var("HOST").unwrap(), env::var("TARGET").unwrap(),
        "xsa bundled native stages currently require a native Linux build");
    assert_eq!(env::var("CARGO_CFG_TARGET_OS").unwrap(), "linux",
        "xsa bundled native stages currently support Linux");
    assert_eq!(env::var("CARGO_CFG_TARGET_ARCH").unwrap(), "x86_64",
        "xsa vendored dependency closure currently supports Linux x86_64");
    // No source digest file is tracked: provenance of the sources is git's
    // (the run journal records the commit), so editing a covered source can
    // never require a manifest regeneration step before the build.
    for path in ["build.rs", "build_tools.py", "runtime", "vendor"] {
        println!("cargo:rerun-if-changed={path}");
    }
    println!("cargo:rerun-if-env-changed=BUILD_JOBS");
    // Flipping the qualification-verifier opt-in must rebuild the bundle:
    // cargo reuses the previous stage set otherwise.
    println!("cargo:rerun-if-env-changed=XSA_BUILD_QUALIFIERS");
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    let status = Command::new("python3").arg("-I").arg("build_tools.py")
        .arg(&out).arg(env::var("CARGO_PKG_VERSION").unwrap())
        .status().expect("xsa requires Python 3 to build its bundled stages");
    println!("cargo:rustc-link-search=native={}", out.display());
    println!("cargo:rustc-link-lib=static=session_phrase");
    println!("cargo:rustc-link-lib=static=row_finish");
    println!("cargo:rustc-link-lib=static=sdsl");

    // Build identity: short git describe plus a dirty marker. Recorded so
    // `xsa --version` can distinguish two builds of the same crate version, and
    // so a receipt can name the binary that produced a product.
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent().map(|p| p.to_path_buf()).unwrap_or_default();
    // The banner names the COMMIT, deliberately without a build-time --dirty
    // marker: build.rs reruns only on watched-path changes (now every commit,
    // via the reflog), so a build-time dirty flag would be stale-clean for a
    // tree with uncommitted edits. The authoritative dirty record is the
    // runtime journal (XSA_SOURCE git_commit=... git_dirty=...), computed
    // when the binary actually runs.
    let describe = std::process::Command::new("git")
        .arg("-C").arg(&root)
        .args(["describe", "--always", "--tags", "--abbrev=12"])
        .output().ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_else(|| "unknown".into());
    println!("cargo:rustc-env=XSA_BUILD_ID={describe}");
    // .git/HEAD's CONTENT ("ref: refs/heads/main") does not change on commit, so
    // watching it alone freezes the banner at the first build in a target dir.
    // The reflog file's mtime advances on every commit and every checkout, which
    // is what actually identifies the tree the binary came from.
    println!("cargo:rerun-if-changed=../.git/HEAD");
    println!("cargo:rerun-if-changed=../.git/logs/HEAD");
    println!("cargo:rustc-link-lib=dylib=stdc++");
    assert!(status.success(), "xsa native stage build failed; inspect Cargo build output");
}
