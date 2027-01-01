use anyhow::{Context, Result, bail, ensure};
use magister::{SCHEMA, Snapshot, Store};
use serde_json::{Value, json};
use std::{
    io::{BufRead, BufReader, ErrorKind, Read, Write},
    path::Path,
    process::{Child, Command, Stdio},
    sync::mpsc::{self, Receiver, RecvTimeoutError},
    time::{Duration, Instant},
};
use tempfile::TempDir;

#[cfg(any(target_os = "linux", target_os = "macos"))]
fn install_bridge(dir: &Path, name: &str, bytes: &[u8]) -> Result<()> {
    #[cfg(target_os = "macos")]
    {
        // macOS validates each new Mach-O file on first load. Retain the
        // previously validated inode when possible, without trusting a
        // different library or requiring a writable installation directory.
        let dest = dir.join(name);
        for base in [
            std::env::current_exe()?
                .parent()
                .context("NO_INSTALL_DIR")?,
            Path::new(env!("OUT_DIR")),
        ] {
            let source = base.join(name);
            if source
                .symlink_metadata()
                .is_ok_and(|m| m.is_file() && m.len() == bytes.len() as u64)
                && std::fs::hard_link(&source, &dest).is_ok()
            {
                if std::fs::read(&dest)?.as_slice() == bytes {
                    return Ok(());
                }
                std::fs::remove_file(&dest)?;
            }
        }
    }
    std::fs::write(dir.join(name), bytes)?;
    Ok(())
}

pub struct Worker {
    child: Child,
    rx: Receiver<Result<Vec<u8>>>,
    _dir: TempDir,
}
impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
impl Worker {
    pub fn new() -> Result<Self> {
        let dir = tempfile::tempdir()?;
        #[cfg(target_os = "macos")]
        install_bridge(
            dir.path(),
            "libmagister_ax.dylib",
            include_bytes!(concat!(env!("OUT_DIR"), "/libmagister_ax.dylib")),
        )?;
        #[cfg(any(target_os = "linux", target_os = "macos"))]
        install_bridge(
            dir.path(),
            "detector.so",
            include_bytes!(concat!(env!("OUT_DIR"), "/detector.so")),
        )?;
        for (name, src) in [
            (
                "native_detector",
                include_str!("../platform/native_detector.py"),
            ),
            ("model_loader", include_str!("../platform/model_loader.py")),
            ("geometry", include_str!("../platform/geometry.py")),
            ("branches", include_str!("../platform/branches.py")),
            ("worker", include_str!("../platform/worker.py")),
            ("grants", include_str!("../platform/grants.py")),
            ("live", include_str!("../platform/live.py")),
            ("inspection", include_str!("../platform/inspection.py")),
            ("watchdog", include_str!("../platform/watchdog.py")),
            ("media", include_str!("../platform/media.py")),
            (
                "windows_record",
                include_str!("../platform/windows_record.py"),
            ),
            ("interaction", include_str!("../platform/interaction.py")),
            (
                "input_windows",
                include_str!("../platform/input_windows.py"),
            ),
            ("input_x11", include_str!("../platform/input_x11.py")),
            ("publisher", include_str!("../platform/publisher.py")),
            (
                "magister_sdk",
                include_str!("../sdk/python/magister_sdk.py"),
            ),
            ("vision", include_str!("../platform/vision.py")),
            ("macos", include_str!("../platform/macos.py")),
            ("windows", include_str!("../platform/windows.py")),
            (
                "linux_display",
                include_str!("../platform/linux_display.py"),
            ),
            ("linux_atspi", include_str!("../platform/linux_atspi.py")),
            ("linux_ocr", include_str!("../platform/linux_ocr.py")),
            ("linux_xcb", include_str!("../platform/linux_xcb.py")),
            ("wayland", include_str!("../platform/wayland.py")),
            ("linux", include_str!("../platform/linux.py")),
        ] {
            std::fs::write(dir.path().join(format!("{name}.py")), src)?;
        }
        let python = std::env::var_os("MAGISTER_PYTHON").unwrap_or_else(|| {
            if cfg!(windows) {
                "python".into()
            } else {
                "python3".into()
            }
        });
        let mut child = Command::new(python)
            .args(["-B", "-u"])
            .arg(dir.path().join("worker.py"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .context("PYTHON_UNAVAILABLE")?;
        let mut stream = BufReader::new(child.stdout.take().unwrap());
        let (tx, rx) = mpsc::sync_channel(1);
        std::thread::spawn(move || {
            loop {
                let mut buf = vec![];
                let frame = stream
                    .by_ref()
                    .take(64 * 1024 * 1024)
                    .read_until(b'\n', &mut buf);
                match frame {
                    Ok(0) => break,
                    Ok(_) if buf.last() == Some(&b'\n') => {}
                    _ => {
                        // A partial/oversized frame is a protocol failure, not
                        // a clean disconnect eligible for startup recovery.
                        let _ = tx.send(Err(anyhow::anyhow!("INVALID_PROVIDER_RESPONSE")));
                        break;
                    }
                }
                if tx.send(Ok(buf)).is_err() {
                    break;
                }
            }
        });
        Ok(Self {
            child,
            rx,
            _dir: dir,
        })
    }
    fn deadline(q: &Value) -> Instant {
        // Allow a user to choose a portal source during initial session setup.
        let timeout = if cfg!(target_os = "linux")
            && std::env::var_os("WAYLAND_DISPLAY").is_some()
            && q["app"] == "StudioDemo"
            && q.get("fresh").is_none()
        {
            170
        } else {
            15
        };
        Instant::now() + Duration::from_secs(timeout)
    }
    pub fn request(&mut self, q: &Value) -> Result<Value> {
        self.request_until(q, Self::deadline(q))
    }
    fn request_until(&mut self, q: &Value, deadline: Instant) -> Result<Value> {
        ensure!(Instant::now() < deadline, "PROVIDER_TIMEOUT");
        if let Err(e) = writeln!(self.child.stdin.as_mut().unwrap(), "{q}") {
            if e.kind() == ErrorKind::BrokenPipe {
                bail!("PROVIDER_STOPPED")
            }
            return Err(e.into());
        }
        let line = match self
            .rx
            .recv_timeout(deadline.saturating_duration_since(Instant::now()))
        {
            Ok(line) => line?,
            Err(RecvTimeoutError::Disconnected) => bail!("PROVIDER_STOPPED"),
            Err(RecvTimeoutError::Timeout) => {
                let _ = self.child.kill();
                bail!("PROVIDER_TIMEOUT")
            }
        };
        let response: Value = serde_json::from_slice(&line).context("INVALID_PROVIDER_RESPONSE")?;
        if let Some(code) = response["error"].as_str() {
            bail!("{}", code)
        }
        Ok(response)
    }
}
// Only the explicit Linux native grant is eligible. StudioDemo can request
// portal consent and must never be restarted automatically. A live PID alone
// cannot distinguish a replacement process from the original application.
fn native_process(target: &Value) -> Option<(u32, u64)> {
    let app = target.get("app")?.as_str()?;
    if !cfg!(target_os = "linux")
        || std::env::var_os("MAGISTER_GRANTS").is_some()
        || app == "StudioDemo"
        || app != std::env::var("MAGISTER_APP").ok()?
    {
        return None;
    }
    let pid: u32 = std::env::var("MAGISTER_PID").ok()?.parse().ok()?;
    let stat = std::fs::read(format!("/proc/{pid}/stat")).ok()?;
    // The command name can include whitespace, parentheses and non-UTF8.
    // Field 3 follows the last ')', and field 22 is the process start tick.
    let end = stat.iter().rposition(|&b| b == b')')?;
    let fields = std::str::from_utf8(&stat[end + 1..]).ok()?;
    Some((pid, fields.split_ascii_whitespace().nth(19)?.parse().ok()?))
}
pub struct Session {
    pub store: Store,
    worker: Option<Worker>,
    target: Value,
    start: Instant,
    seq: u64,
    pub times: Value,
    notifications: u64,
    traversal: Value,
    startup_recovery: Option<String>,
    grant: Option<Value>,
    recording: bool,
    diagnostics: Value,
}
fn decode(mut v: Value, id: &str, scope: &str, rev: i64, start: Instant) -> Result<Snapshot> {
    ensure!(v.is_object(), "INVALID_PROVIDER_RESPONSE");
    v["session"] = id.into();
    v["scope"] = scope.into();
    v["schema"] = SCHEMA.into();
    v["rev"] = rev.into();
    v["kind"] = "snapshot".into();
    v["observedMs"] = (start.elapsed().as_millis() as i64).into();
    let mut s: Snapshot = serde_json::from_value(v)?;
    std::sync::Arc::make_mut(&mut s.root).redact(false);
    Ok(s)
}
impl Session {
    pub fn open(target: Value) -> Result<Self> {
        let start = Instant::now();
        let process = native_process(&target);
        let mut worker = Worker::new()?;
        let live = target.get("app").is_some();
        let mut startup_recovery = None;
        let deadline = Worker::deadline(&target);
        let mut r = match worker.request_until(&target, deadline) {
            Ok(r) => r,
            Err(e) => {
                let reason = e.to_string();
                let delay = Duration::from_millis(100);
                if process.is_none()
                    || !matches!(reason.as_str(), "PROVIDER_STOPPED" | "NATIVE_UNAVAILABLE")
                    || Instant::now() + delay >= deadline
                {
                    return Err(e);
                }
                // AT-SPI may still be publishing the initial window. A failed
                // worker cannot safely carry any state into the second read.
                drop(worker);
                std::thread::sleep(delay);
                ensure!(native_process(&target) == process, "TARGET_CHANGED");
                worker = Worker::new()?;
                startup_recovery = Some(reason);
                worker.request_until(&target, deadline)?
            }
        };
        if process.is_some() {
            ensure!(native_process(&target) == process, "TARGET_CHANGED");
        }
        let t = Instant::now();
        let s = decode(
            r["snapshot"].take(),
            &uuid::Uuid::new_v4().to_string(),
            if live { "app" } else { "image" },
            1,
            start,
        )?;
        let store = Store::new(s, r["transform"].take())?;
        let mut times = r["timings"].take();
        times["commit"] = (t.elapsed().as_secs_f64() * 1000.).into();
        Ok(Self {
            worker: live.then_some(worker),
            target,
            store,
            start,
            seq: 0,
            notifications: 0,
            traversal: r["traversal"].take(),
            startup_recovery,
            grant: r.get("grant").cloned(),
            recording: false,
            diagnostics: Value::Null,
            times,
        })
    }
    pub fn execute(&mut self, step: Value) -> Result<Value> {
        ensure!(self.grant.is_some(), "TARGET_NOT_GRANTED");
        let worker = self.worker.as_mut().context("SESSION_CLOSED")?;
        let result = worker.request(&json!({"execute":step}))?;
        if let Some(active) = result.get("recording").and_then(Value::as_bool) {
            self.recording = active;
        }
        Ok(result)
    }
    pub fn abort_media(&mut self) {
        if self.recording
            && let Some(worker) = self.worker.as_mut()
        {
            let _ = worker.request(&json!({"abortMedia":true}));
        }
        self.recording = false;
    }
    pub fn check_access(&mut self) -> Result<()> {
        if self.grant.is_some() {
            let worker = self.worker.as_mut().context("GRANT_REVOKED")?;
            self.diagnostics = worker.request(&json!({"checkGrant":true}))?;
            ensure!(self.diagnostics["granted"] == true, "GRANT_REVOKED");
        } else if self.store.transform()["capture"] == "portal" {
            let worker = self.worker.as_mut().context("PORTAL_CLOSED")?;
            ensure!(
                worker.request(&json!({"checkPortal":true}))?["granted"] == true,
                "PORTAL_CLOSED"
            );
        }
        Ok(())
    }
    pub fn resolve_name(&mut self, name: &str) -> Result<()> {
        self.target["need"] = name.into();
        let result = self.refresh(true);
        self.target.as_object_mut().unwrap().remove("need");
        result
    }
    pub fn refresh(&mut self, fresh: bool) -> Result<()> {
        let result = self.observe(fresh);
        // A failed observation may signal newly protected content. The
        // previous grant-bound tree must no longer be available from cache.
        if self.grant.is_some() && result.is_err() {
            self.store.close();
        }
        result
    }
    fn observe(&mut self, fresh: bool) -> Result<()> {
        let Some(w) = self.worker.as_mut() else {
            return Ok(());
        };
        self.target["fresh"] = fresh.into();
        let mut r = w.request(&self.target)?;
        self.notifications = r["notifications"].as_u64().unwrap_or(0);
        self.times = r["timings"].take();
        self.traversal = r["traversal"].take();
        if r["unchanged"] == true {
            return Ok(());
        }
        let t = Instant::now();
        let s = self.store.read()?;
        let snap = decode(
            r["snapshot"].take(),
            &s.session,
            &s.scope,
            s.rev,
            self.start,
        )?;
        self.seq += 1;
        self.store.observe(snap, self.seq, r["transform"].take())?;
        self.times["commit"] = (t.elapsed().as_secs_f64() * 1000.).into();
        Ok(())
    }
    pub fn view(&self, outline: bool, subtree: Option<&str>) -> Result<Value> {
        let s = self.store.read()?;
        if !outline && subtree.is_none() {
            return Ok(serde_json::from_slice(self.store.bytes()?)?);
        }
        let n = match subtree {
            Some(id) => s.root.get(id).context("UNKNOWN_NODE")?,
            None => &s.root,
        };
        Ok(
            json!({"kind":"view","session":s.session,"rev":s.rev,"root":if outline{n.outline()}else{serde_json::to_value(n)?}}),
        )
    }
    pub fn status(&self) -> Result<Value> {
        let s = self.store.read()?;
        let mut status = json!({"session":s.session,"rev":s.rev,"observedMs":s.observed_ms,"ageMs":self.start.elapsed().as_millis() as i64-s.observed_ms,
            "coverage":s.coverage,"issues":s.issues,"spaces":s.spaces,"capabilities":s.capabilities,"transform":self.store.transform(),"timingsMs":self.times,"notifications":self.notifications,"traversal":self.traversal});
        status["recording"] = self.recording.into();
        if self.grant.is_some() {
            status["inspection"] = self.diagnostics["inspection"].clone();
            status["watchdog"] = self.diagnostics["watchdog"].clone();
        }
        if let Some(reason) = &self.startup_recovery {
            status["startupRecovery"] = reason.as_str().into();
        }
        if let Some(grant) = &self.grant {
            status["grant"] = grant.clone();
        }
        Ok(status)
    }
}
impl Drop for Session {
    fn drop(&mut self) {
        self.abort_media();
    }
}
pub fn granted_image(path: &str) -> Result<Value> {
    let approved = std::env::var_os("MAGISTER_IMAGE").context("IMAGE_NOT_GRANTED")?;
    ensure!(Path::new(path) == Path::new(&approved), "IMAGE_NOT_GRANTED");
    let file = Path::new(&approved)
        .canonicalize()
        .context("IMAGE_NOT_GRANTED")?;
    Ok(json!({"image":file}))
}
