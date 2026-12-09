//! Launch identity comes from the embedded manifest, never from the stage cache.
use crate::bundle;
use anyhow::{anyhow, bail, Context, Result};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    env,
    ffi::OsString,
    fs,
    io::{self, Write},
    os::unix::{ffi::OsStrExt, fs::PermissionsExt},
    path::{Path, PathBuf},
};

fn version() -> Value {
    let manifest: Value =
        serde_json::from_slice(bundle::MANIFEST).expect("embedded install manifest");
    json!({"version": manifest["package"]["version"], "git": manifest["git"],
           "source_sha256": manifest["source_sha256"], "bundle": bundle::id(),
           "features": manifest["features"], "stage_hash_count": manifest["files"].as_object().unwrap()
               .keys().filter(|name| !name.contains('/')).count()})
}

fn summary(v: &Value) -> String {
    let git = v["git"]["sha"].as_str().unwrap_or("unknown");
    let dirty = if v["git"]["dirty"] == true {
        "-dirty"
    } else {
        ""
    };
    let features = v["features"]
        .as_object()
        .unwrap()
        .iter()
        .map(|(k, f)| format!("{k}:{}", f["value"].as_str().unwrap()))
        .collect::<Vec<_>>()
        .join(",");
    format!(
        "version={} git={git}{dirty} source_sha256={} bundle={} features={features}",
        v["version"].as_str().unwrap(),
        v["source_sha256"].as_str().unwrap(),
        bundle::id()
    )
}

pub fn print_version(args: &[OsString]) -> Result<()> {
    let v = version();
    match args {
        [] => println!(
            "xsa {} stage_hash_count={}",
            summary(&v),
            v["stage_hash_count"]
        ),
        [flag] if flag == "--json" => println!("{v}"),
        _ => bail!("usage: xsa version [--json]"),
    }
    Ok(())
}

// Match build_tools.py: sorted relative paths within the three trees, then the
// two build files in fixed order; each record is path NUL hex-digest LF.
fn source_tree_digest(root: &Path) -> Result<String> {
    fn walk(root: &Path, dir: &Path, files: &mut Vec<PathBuf>) -> io::Result<()> {
        for entry in fs::read_dir(root.join(dir))? {
            let entry = entry?;
            let path = dir.join(entry.file_name());
            if entry.file_type()?.is_dir() {
                walk(root, &path, files)?;
            } else if root.join(&path).is_file() {
                files.push(path);
            }
        }
        Ok(())
    }
    let mut files = Vec::new();
    for dir in ["runtime", "vendor", "src"] {
        walk(root, Path::new(dir), &mut files)?;
    }
    files.sort();
    files.extend([PathBuf::from("build.rs"), PathBuf::from("build_tools.py")]);
    let mut tree = Sha256::new();
    for path in files {
        let mut file =
            fs::File::open(root.join(&path)).with_context(|| format!("open {}", path.display()))?;
        let mut digest = Sha256::new();
        io::copy(&mut file, &mut digest)?;
        tree.update(path.as_os_str().as_bytes());
        tree.update(b"\0");
        tree.update(format!("{:x}\n", digest.finalize()));
    }
    Ok(format!("{:x}", tree.finalize()))
}

pub struct Launch {
    lines: Vec<String>,
}

impl Launch {
    pub fn record(&self, mut out: impl Write) -> io::Result<()> {
        for line in &self.lines {
            writeln!(out, "{line}")?;
        }
        Ok(())
    }

    pub fn check(pfp: bool, allow_stale: bool) -> Result<Self> {
        let v = version();
        let identity = summary(&v);
        let mut lines = vec![format!("XSA_IDENTITY {identity}")];
        if pfp {
            let mut missing = Vec::new();
            for (name, required) in [
                ("naming", "msd_radix"),
                ("vocab", "present"),
                ("rows", "file_backed"),
            ] {
                if v["features"][name]["value"] != required {
                    missing.push(format!("this binary predates {name}={required}"));
                }
            }
            if !missing.is_empty() {
                eprintln!("{}", lines[0]);
                bail!("XSA_FEATURE_REFUSED --pfp: {}", missing.join("; "));
            }
        }
        // Installed binaries need neither Git nor a checkout. Stop at the
        // nearest worktree boundary; an unrelated or nested repo is not xsa.
        let cwd = env::current_dir()?;
        if let Some(root) = cwd.ancestors().find(|p| p.join(".git").exists()) {
            if root.join("TAPE_VISION.md").is_file() || root.join("xsa/build_tools.py").is_file() {
                let current = source_tree_digest(&root.join("xsa"))
                    .context("cannot verify checkout source_sha256")?;
                let embedded = v["source_sha256"].as_str().unwrap();
                if current != embedded {
                    let pair = format!(
                        "embedded_source_sha256={embedded} checkout_source_sha256={current}"
                    );
                    if !allow_stale
                        && env::var_os("XSA_ALLOW_STALE_SOURCE").as_deref() != Some("1".as_ref())
                    {
                        eprintln!("{}", lines[0]);
                        bail!("XSA_STALE_SOURCE_REFUSED {pair}; rebuild xsa or explicitly pass --allow-stale-source");
                    }
                    lines.push(format!("XSA_STALE_ACCEPTED {pair}"));
                }
            }
        }
        Ok(Self { lines })
    }
}

pub fn install(args: &[OsString]) -> Result<()> {
    let mut dir = None;
    let mut versioned = false;
    let mut args = args.iter();
    while let Some(arg) = args.next() {
        match arg.to_str() {
            Some("--versioned") if !versioned => versioned = true,
            Some("--prefix") if dir.is_none() => {
                dir = Some(PathBuf::from(args.next().context("--prefix needs DIR")?))
            }
            _ if versioned && dir.is_none() && !arg.as_bytes().starts_with(b"-") => {
                dir = Some(PathBuf::from(arg))
            }
            _ => bail!("usage: xsa install --versioned [DIR | --prefix DIR]"),
        }
    }
    if !versioned {
        bail!("usage: xsa install --versioned [DIR | --prefix DIR]");
    }
    let dir = dir
        .or_else(|| env::var_os("HOME").map(|p| PathBuf::from(p).join(".cargo/bin")))
        .context("install needs DIR or HOME")?;
    fs::create_dir_all(&dir)?;
    let v = version();
    let sha = v["git"]["sha"]
        .as_str()
        .unwrap_or_else(|| v["source_sha256"].as_str().unwrap());
    let name = format!("xsa-{}", &sha[..12]);
    let binary = dir.join(&name);
    let sidecar = dir.join(format!("{name}.manifest.sha256"));
    let mut exe = tempfile::NamedTempFile::new_in(&dir)?;
    io::copy(&mut fs::File::open(env::current_exe()?)?, exe.as_file_mut())?;
    exe.as_file()
        .set_permissions(fs::Permissions::from_mode(0o755))?;
    let mut manifest = tempfile::NamedTempFile::new_in(&dir)?;
    manifest.write_all(bundle::MANIFEST)?;
    manifest
        .as_file()
        .set_permissions(fs::Permissions::from_mode(0o644))?;
    manifest
        .persist_noclobber(&sidecar)
        .with_context(|| format!("cannot install {} (no overwrite)", sidecar.display()))?;
    if let Err(e) = exe.persist_noclobber(&binary) {
        fs::remove_file(&sidecar)?;
        return Err(anyhow!(
            "cannot install {} (no overwrite): {e}",
            binary.display()
        ));
    }
    println!("{}\n{}", binary.display(), sidecar.display());
    Ok(())
}
