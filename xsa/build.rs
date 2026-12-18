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
    for path in ["build.rs", "build_tools.py", "runtime", "vendor", "src"] {
        println!("cargo:rerun-if-changed={path}");
    }
    println!("cargo:rerun-if-env-changed=BUILD_JOBS");
    // Flipping the qualification-verifier opt-in must rebuild the bundle:
    // cargo reuses the previous stage set otherwise.
    println!("cargo:rerun-if-env-changed=XSA_BUILD_QUALIFIERS");
    println!("cargo:rerun-if-env-changed=XSA_BUILD_ONE_EXPANSION_PROTOTYPE");
    println!("cargo:rerun-if-env-changed=XSA_BUILD_PARALLEL_ROUTE_REFINE");
    println!("cargo:rerun-if-env-changed=XSA_BUILD_COMPRESSED_CHI_CHUNKS");
    println!("cargo:rerun-if-env-changed=XSA_BUILD_REPAIR_LEDGER");
    println!("cargo:rerun-if-env-changed=XSA_BUILD_PAGED_ROUTE_DIRECTORY");
    println!("cargo:rerun-if-env-changed=XSA_BUILD_WIDE_LANE_ACCOUNTING");
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    let status = Command::new("python3").arg("-I").arg("build_tools.py")
        .arg(&out).arg(env::var("CARGO_PKG_VERSION").unwrap())
        .status().expect("xsa requires Python 3 to build its bundled stages");
    println!("cargo:rustc-link-search=native={}", out.display());
    println!("cargo:rustc-link-lib=static=session_phrase");
    println!("cargo:rustc-link-lib=static=row_finish");
    println!("cargo:rustc-link-lib=static=sdsl");

    // Resolve git paths rather than assuming .git is a directory: linked
    // worktrees have a private HEAD/reflog behind a .git *file*.
    for name in ["HEAD", "logs/HEAD"] {
        if let Ok(out) = Command::new("git").args(["rev-parse", "--git-path", name]).output() {
            if out.status.success() {
                println!("cargo:rerun-if-changed={}", String::from_utf8_lossy(&out.stdout).trim());
            }
        }
    }
    println!("cargo:rustc-link-lib=dylib=stdc++");
    assert!(status.success(), "xsa native stage build failed; inspect Cargo build output");
}
