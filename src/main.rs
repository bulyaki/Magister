mod mcp;
mod provider;
use anyhow::Result;
use clap::{Args, Parser, Subcommand};
use provider::{Session, Worker};
use serde_json::{Value, json};
use std::{
    io::{self, Write},
    path::{Path, PathBuf},
    time::Duration,
};
#[derive(Parser)]
#[command(
    version,
    about = "Read-only local desktop inspector • Code Pro Quo Ltd"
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
    /// Run the read-only MCP server over stdio.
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
            mask,
            sdk,
        } => manage(json!({
            "op":"grant", "app":app, "pid":pid, "ttl":ttl, "window":window, "masks":mask, "sdk":sdk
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
        Cmd::Mcp => tokio::runtime::Builder::new_multi_thread()
            .worker_threads(2)
            .enable_all()
            .build()?
            .block_on(mcp::serve()),
    }
}
fn main() {
    if let Err(e) = run() {
        eprintln!("{}", json!({"error":e.to_string()}));
        std::process::exit(1)
    }
}
