mod mcp;
mod provider;
mod scenario;
use anyhow::{Result, ensure};
use clap::{Args, Parser, Subcommand};
use provider::{Session, Worker};
use serde_json::{Value, json};
use std::{
    io::{self, Read, Write},
    path::{Path, PathBuf},
    time::Duration,
};
#[derive(Parser)]
#[command(
    version,
    about = "Local desktop inspection and operator-granted automation • Code Pro Quo Ltd"
)]
struct Cli {
    #[command(subcommand)]
    command: Cmd,
}
#[derive(Args)]
struct Output {
    #[arg(long)]
    out: Option<PathBuf>,
    #[arg(long)]
    outline: bool,
    #[arg(long)]
    subtree: Option<String>,
}
#[derive(Subcommand)]
enum Cmd {
    /// Probe local platform and model availability without capturing.
    Doctor,
    /// Authorize a running process in the local MAGISTER_GRANTS directory.
    Grant {
        #[arg(long)]
        app: String,
        #[arg(long)]
        pid: u32,
        /// Lifetime in seconds.
        #[arg(long, default_value_t = 600, value_parser = clap::value_parser!(u32).range(1..=86400))]
        ttl: u32,
        /// Additionally permit capture of this window ID (decimal).
        #[arg(long, conflicts_with = "sdk")]
        window: Option<u64>,
        /// Allow window-targeted pointer events.
        #[arg(long, requires = "window")]
        pointer: bool,
        /// Allow focused keyboard events in the approved window.
        #[arg(long, requires = "window", conflicts_with = "mask")]
        keyboard: bool,
        /// Private absolute output directory for PNG screenshots.
        #[arg(long, requires = "window")]
        output: Option<String>,
        /// Permit MP4 recording (silent by default) to the approved output directory.
        #[arg(long, requires = "output")]
        record: bool,
        /// Include the granted application's audio (macOS 15+ or Windows build 20348+ with capture DLL).
        #[arg(long, requires = "record", conflicts_with = "mask")]
        record_app_audio: bool,
        /// Black out a window-local pixel rectangle before inference. Repeatable.
        #[arg(long, requires = "window", value_name = "X,Y,W,H", value_parser = rectangle)]
        mask: Vec<[u32; 4]>,
        /// Read the authenticated publisher at this absolute directory instead.
        #[arg(long)]
        sdk: Option<String>,
    },
    /// List local approvals without reading any application.
    Grants,
    /// Withdraw a local approval, including access to cached revisions.
    Revoke {
        #[arg(long)]
        app: String,
    },
    /// Inspect one approved process.
    Snapshot {
        #[arg(long)]
        app: String,
        #[command(flatten)]
        output: Output,
    },
    /// Inspect a local PNG or JPEG with input disabled.
    InspectImage {
        image: PathBuf,
        #[command(flatten)]
        output: Output,
    },
    /// Stream a baseline followed by ordered deltas or replacement snapshots.
    Watch {
        #[arg(long)]
        app: String,
        #[arg(long)]
        out: Option<PathBuf>,
        #[arg(long)]
        count: Option<usize>,
        #[arg(long, default_value_t = 100)]
        interval_ms: u64,
    },
    /// Execute a bounded JSON scenario against an explicitly granted app.
    Run {
        #[arg(long)]
        app: String,
        file: PathBuf,
    },
    /// Export one PNG into the application's granted output directory.
    Screenshot {
        #[arg(long)]
        app: String,
        #[arg(long)]
        name: String,
    },
    /// Serve MCP over stdio. Grants are managed outside MCP.
    Mcp,
}
fn rectangle(s: &str) -> Result<[u32; 4], &'static str> {
    let mut fields = s.split(',');
    let mut rect = [0; 4];
    for v in &mut rect {
        *v = fields
            .next()
            .and_then(|x| x.parse().ok())
            .ok_or("expected X,Y,W,H")?;
    }
    if fields.next().is_some() || rect[2] == 0 || rect[3] == 0 {
        return Err("expected X,Y,W,H with positive dimensions");
    }
    Ok(rect)
}
fn manage(request: Value) -> Result<()> {
    let reply = Worker::new()?.request(&json!({"manage":request}))?;
    write(&serde_json::to_vec(&reply)?, None)
}
fn write(data: &[u8], path: Option<&Path>) -> Result<()> {
    if let Some(p) = path {
        let mut tmp = tempfile::NamedTempFile::new_in(p.parent().unwrap_or(Path::new(".")))?;
        tmp.write_all(data)?;
        tmp.flush()?;
        tmp.persist(p)?;
    } else {
        let mut out = io::stdout().lock();
        out.write_all(data)?;
        writeln!(out)?;
    }
    Ok(())
}
fn snapshot(mut target: Value, out: Output) -> Result<()> {
    target["oneShot"] = true.into();
    let mut session = Session::open(target)?;
    session.check_access()?;
    if out.outline || out.subtree.is_some() {
        write(
            &serde_json::to_vec(&session.view(out.outline, out.subtree.as_deref())?)?,
            out.out.as_deref(),
        )
    } else {
        write(session.store.bytes()?, out.out.as_deref())
    }
}
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct ScenarioFile {
    app: Option<String>,
    name: Option<String>,
    steps: Vec<scenario::Step>,
}
fn run_steps(app: String, steps: Vec<scenario::Step>) -> Result<()> {
    let last_record = steps.iter().rev().find(|step| {
        matches!(
            step,
            scenario::Step::RecordStart { .. } | scenario::Step::RecordStop {}
        )
    });
    ensure!(
        !matches!(last_record, Some(scenario::Step::RecordStart { .. })),
        "MISSING_RECORD_STOP"
    );
    let mut s = Session::open(json!({"app":app}))?;
    let report = scenario::run(&mut s, steps, None)?;
    ensure!(s.status()?["recording"] != true, "MISSING_RECORD_STOP");
    write(&serde_json::to_vec(&report)?, None)
}
fn run() -> Result<()> {
    let cli = Cli::try_parse().unwrap_or_else(|e| {
        if e.use_stderr() {
            eprintln!(
                "{}",
                json!({"error":"INVALID_ARGUMENT","message":e.to_string()})
            );
            std::process::exit(2)
        }
        e.exit()
    });
    match cli.command {
        Cmd::Grant {
            app,
            pid,
            ttl,
            window,
            pointer,
            keyboard,
            output,
            record,
            record_app_audio,
            mask,
            sdk,
        } => manage(json!({
            "op":"grant", "app":app, "pid":pid, "ttl":ttl, "window":window, "masks":mask, "sdk":sdk,
            "pointer":pointer, "keyboard":keyboard, "output":output, "record":record, "appAudio":record_app_audio
        })),
        Cmd::Grants => manage(json!({"op":"list"})),
        Cmd::Revoke { app } => manage(json!({"op":"revoke","app":app})),
        Cmd::Doctor => write(
            &serde_json::to_vec(&Worker::new()?.request(&json!({"doctor":true}))?)?,
            None,
        ),
        Cmd::Snapshot { app, output } => snapshot(json!({"app":app}), output),
        Cmd::InspectImage { image, output } => snapshot(json!({"image":image}), output),
        Cmd::Watch {
            app,
            out,
            count,
            interval_ms,
        } => {
            let mut s = Session::open(json!({"app":app}))?;
            let mut stream: Box<dyn Write> = if let Some(path) = out {
                let mut options = std::fs::OpenOptions::new();
                #[cfg(unix)]
                {
                    use std::os::unix::fs::OpenOptionsExt;
                    options.mode(0o600);
                }
                Box::new(options.write(true).create_new(true).open(path)?)
            } else {
                Box::new(io::stdout())
            };
            let mut n = 0;
            let mut from = 0;
            loop {
                let next = s.store.read()?.rev;
                if from != next {
                    s.check_access()?;
                    let c = s.store.changes(from)?;
                    if let Some(deltas) = c["deltas"].as_array() {
                        for d in deltas {
                            writeln!(stream, "{d}")?
                        }
                    } else {
                        stream.write_all(s.store.bytes()?)?;
                        writeln!(stream)?
                    }
                    stream.flush()?;
                    from = next;
                    n += 1;
                    if count.is_some_and(|max| n >= max) {
                        break;
                    }
                }
                std::thread::sleep(Duration::from_millis(interval_ms.clamp(20, 5000)));
                if let Err(e) = s.refresh(false)
                    && (e.to_string() != "STALE_FRAME" || s.store.read().is_err())
                {
                    return Err(e);
                }
            }
            Ok(())
        }
        Cmd::Run { app, file } => {
            let file = std::fs::File::open(file)?;
            ensure!(file.metadata()?.is_file(), "INVALID_SCENARIO_FILE");
            let mut bytes = Vec::new();
            file.take(1_048_577).read_to_end(&mut bytes)?;
            ensure!(bytes.len() <= 1_048_576, "SCENARIO_TOO_LARGE");
            let case: ScenarioFile =
                serde_json::from_slice(&bytes).map_err(|_| anyhow::anyhow!("INVALID_SCENARIO"))?;
            ensure!(
                case.app.as_ref().is_none_or(|a| a == &app),
                "WRONG_APPLICATION"
            );
            ensure!(case.name.is_none_or(|n| n.len() <= 256), "INVALID_SCENARIO");
            run_steps(app, case.steps)
        }
        Cmd::Screenshot { app, name } => run_steps(app, vec![scenario::Step::Screenshot { name }]),
        Cmd::Mcp => tokio::runtime::Builder::new_multi_thread()
            .worker_threads(2)
            .enable_all()
            .build()?
            .block_on(mcp::serve()),
    }
}
fn main() {
    if let Err(e) = run() {
        if let Some(failure) = e.downcast_ref::<scenario::Failure>() {
            eprintln!("{}", failure.report);
        } else {
            eprintln!("{}", json!({"error":e.to_string()}));
        }
        std::process::exit(1)
    }
}
