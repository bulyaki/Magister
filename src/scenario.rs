//! Ordered, grant-scoped steps shared by the CLI and MCP. Never replay an input
//! on timeout. An application-specific assertion establishes its effect.
use crate::provider::Session;
use anyhow::{Context, Result, bail, ensure};
use magister::{Node, Selector, Snapshot};
use rmcp::schemars;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};
use std::{
    collections::HashSet,
    fmt, thread,
    time::{Duration, Instant},
};

#[derive(Deserialize, Serialize, schemars::JsonSchema)]
#[serde(
    tag = "op",
    rename_all = "camelCase",
    rename_all_fields = "camelCase",
    deny_unknown_fields
)]
pub enum Step {
    Move {
        target: Option<Selector>,
        point: Option<[u32; 2]>,
        duration_ms: Option<u32>,
    },
    Click {
        target: Option<Selector>,
        point: Option<[u32; 2]>,
        duration_ms: Option<u32>,
    },
    Drag {
        target: Option<Selector>,
        point: Option<[u32; 2]>,
        to: [u32; 2],
        duration_ms: Option<u32>,
    },
    Scroll {
        target: Option<Selector>,
        point: Option<[u32; 2]>,
        delta: i32,
        duration_ms: Option<u32>,
    },
    Key {
        key: String,
    },
    Type {
        text: String,
    },
    Screenshot {
        name: String,
    },
    RecordStart {
        name: String,
        /// Output frames per second (default 10). Capture may hold static frames.
        #[schemars(range(min = 1, max = 60))]
        fps: Option<u32>,
    },
    RecordStop {},
    Wait {
        target: Selector,
        expect: Option<Map<String, Value>>,
        timeout_ms: Option<u32>,
    },
    Assert {
        target: Selector,
        expect: Option<Map<String, Value>>,
        timeout_ms: Option<u32>,
    },
    Cue {
        label: Option<String>,
        hold_ms: Option<u32>,
    },
}

#[derive(Debug)]
pub struct Failure {
    pub report: Value,
}
impl fmt::Display for Failure {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            f,
            "{} at step {}",
            self.report["error"].as_str().unwrap_or("FAILED"),
            self.report["failedStep"]
        )
    }
}
impl std::error::Error for Failure {}

fn selector(target: &Selector) -> Result<()> {
    let mut present = false;
    for field in [
        &target.role,
        &target.name,
        &target.key,
        &target.window,
        &target.ancestor,
    ]
    .into_iter()
    .flatten()
    {
        ensure!(
            !field.is_empty() && field.chars().count() <= 4096,
            "INVALID_SELECTOR"
        );
        present = true;
    }
    ensure!(present, "INVALID_SELECTOR");
    Ok(())
}

fn check_media_name(name: &str, suffix: &str) -> Result<()> {
    let stem = name.strip_suffix(suffix).context("INVALID_MEDIA_NAME")?;
    let upper = stem.to_ascii_uppercase();
    let reserved = matches!(upper.as_str(), "CON" | "PRN" | "AUX" | "NUL")
        || (upper.len() == 4
            && (upper.starts_with("COM") || upper.starts_with("LPT"))
            && upper.as_bytes()[3].is_ascii_digit());
    ensure!(
        stem.len() <= 96
            && stem
                .as_bytes()
                .first()
                .is_some_and(u8::is_ascii_alphanumeric)
            && stem
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
            && !reserved,
        "INVALID_MEDIA_NAME"
    );
    Ok(())
}

fn check_point(snap: &Snapshot, [x, y]: [u32; 2]) -> Result<()> {
    let [space] = snap.spaces.as_slice() else {
        bail!("UNMAPPED")
    };
    ensure!(space.input_mapped, "UNMAPPED");
    ensure!(x < space.width && y < space.height, "OUT_OF_BOUNDS");
    Ok(())
}

fn check_expect(expect: &Map<String, Value>) -> Result<()> {
    for (field, value) in expect {
        let valid = match field.as_str() {
            "exists" => value.is_boolean() && (value == true || expect.len() == 1),
            "enabled" | "visible" | "occluded" | "expanded" | "focused" | "checked"
            | "selected" => value.is_boolean() || value.is_null(),
            "value" if value.is_number() || value.is_boolean() => true,
            "name" | "role" | "key" | "value" => {
                value.as_str().is_some_and(|s| s.chars().count() <= 4096)
            }
            _ => false,
        };
        ensure!(valid, "INVALID_EXPECTATION");
    }
    Ok(())
}

fn expect_matches(node: &Node, expect: &Map<String, Value>) -> bool {
    expect.iter().all(|(field, value)| match field.as_str() {
        "exists" => value == true,
        "role" => value.as_str() == Some(node.role.as_str()),
        "visible" => *value == json!(node.visible),
        "enabled" => *value == json!(node.enabled),
        "occluded" => *value == json!(node.occluded),
        _ => node.fields.get(field) == Some(value),
    })
}

fn timeout(step: &Step) -> u32 {
    match step {
        Step::Wait { timeout_ms, .. } => timeout_ms.unwrap_or(2500),
        Step::Assert { timeout_ms, .. } => timeout_ms.unwrap_or(0),
        _ => 0,
    }
}

// Validate even late steps before sending the first event. Selectors are
// resolved only when their step executes, since earlier steps can create UI.
struct Plan<'a> {
    snapshot: &'a Snapshot,
    grant: &'a Value,
    recording: bool,
    files: HashSet<String>,
    budget_ms: u32,
}

impl Plan<'_> {
    fn check(&mut self, step: &Step) -> Result<()> {
        use Step::*;
        let capability = match step {
            Click { .. } | Move { .. } | Drag { .. } | Scroll { .. } => "pointer",
            Type { .. } | Key { .. } => "keyboard",
            Screenshot { .. } => "screenshot",
            RecordStart { .. } | RecordStop {} => "record",
            _ => "",
        };
        if !capability.is_empty() {
            ensure!(
                self.snapshot.origin == "live"
                    && self.grant["capture"] == true
                    && self.grant[capability] == true
                    && self.snapshot.capabilities.get("capture") == Some(&true)
                    && (capability == "screenshot"
                        || self.snapshot.capabilities.get(capability) == Some(&true)),
                "CAPABILITY_DENIED"
            );
        }
        let ms = match step {
            Click {
                target,
                point,
                duration_ms,
            }
            | Move {
                target,
                point,
                duration_ms,
            }
            | Drag {
                target,
                point,
                duration_ms,
                ..
            }
            | Scroll {
                target,
                point,
                duration_ms,
                ..
            } => {
                match (target, point) {
                    (Some(sel), None) => selector(sel)?,
                    (None, Some(p)) => check_point(self.snapshot, *p)?,
                    _ => bail!("ONE_TARGET_REQUIRED"),
                }
                if let Drag { to, .. } = step {
                    check_point(self.snapshot, *to)?;
                }
                if let Scroll { delta, .. } = step {
                    ensure!((1..=100).contains(&delta.unsigned_abs()), "INVALID_SCROLL");
                }
                let ms = duration_ms.unwrap_or(if matches!(step, Drag { .. }) { 300 } else { 0 });
                let limit = if matches!(step, Drag { .. }) {
                    10_000
                } else {
                    3000
                };
                ensure!(ms <= limit, "INVALID_DURATION");
                ms
            }
            Key { key } => {
                ensure!(
                    matches!(
                        key.as_str(),
                        "escape"
                            | "enter"
                            | "tab"
                            | "space"
                            | "backspace"
                            | "delete"
                            | "left"
                            | "right"
                            | "up"
                            | "down"
                            | "home"
                            | "end"
                            | "pageup"
                            | "pagedown"
                    ),
                    "INVALID_KEY"
                );
                0
            }
            Type { text } => {
                ensure!(
                    (1..=256).contains(&text.chars().count())
                        && !text.chars().any(char::is_control),
                    "INVALID_TEXT"
                );
                0
            }
            RecordStart { name, .. } | Screenshot { name } => {
                if let RecordStart { fps, .. } = step {
                    ensure!(!self.recording, "ALREADY_RECORDING");
                    ensure!((1..=60).contains(&fps.unwrap_or(10)), "INVALID_FPS");
                    check_media_name(name, ".mp4")?;
                    self.recording = true;
                } else {
                    check_media_name(name, ".png")?;
                }
                ensure!(
                    self.files.insert(name.to_ascii_lowercase()),
                    "DUPLICATE_OUTPUT"
                );
                0
            }
            RecordStop {} => {
                ensure!(self.recording, "NOT_RECORDING");
                self.recording = false;
                0
            }
            Wait { target, expect, .. } | Assert { target, expect, .. } => {
                selector(target)?;
                if let Some(expect) = expect {
                    check_expect(expect)?;
                }
                let ms = timeout(step);
                ensure!(ms <= 120_000, "INVALID_TIMEOUT");
                ms
            }
            Cue { label, hold_ms } => {
                let ms = hold_ms.unwrap_or(0);
                ensure!(
                    ms <= 60_000 && label.as_ref().is_none_or(|s| s.chars().count() <= 4096),
                    "INVALID_CUE"
                );
                ms
            }
        };
        self.budget_ms = self
            .budget_ms
            .checked_sub(ms)
            .context("SCENARIO_TOO_LONG")?;
        Ok(())
    }
}

fn resolve_point(snapshot: &Snapshot, target: &Selector) -> Result<[u32; 2]> {
    let node = snapshot.root.resolve(target)?;
    ensure!(!node.sensitive, "SENSITIVE");
    ensure!(
        node.visible != Some(false) && node.enabled != Some(false) && node.occluded != Some(true),
        "NOT_ACTIONABLE"
    );
    let [space] = snapshot.spaces.as_slice() else {
        bail!("UNMAPPED")
    };
    ensure!(
        space.input_mapped && node.space.as_ref() == Some(&space.id),
        "UNMAPPED"
    );
    let [x, y, w, h] = node.rect.context("UNMAPPED")?;
    Ok([x + w / 2, y + h / 2])
}

fn observe(
    s: &mut Session,
    target: &Selector,
    expect: Option<&Map<String, Value>>,
    deadline: Instant,
    is_wait: bool,
) -> Result<Value> {
    // Validate the caller's revision before enriching a read-only assertion.
    // Visual evidence may itself create a new revision.
    if let Some(name) = target.name.as_deref()
        && s.store.read()?.capabilities.get("capture") == Some(&true)
        && s.store.read()?.root.find(target).is_empty()
    {
        s.resolve_name(name)?;
    }
    loop {
        let snapshot = s.store.read()?;
        match snapshot.root.find(target).as_slice() {
            [] if expect.and_then(|v| v.get("exists")) == Some(&Value::Bool(false)) => {
                return Ok(json!({"exists":false}));
            }
            [] => {}
            [node] => {
                ensure!(!node.sensitive, "SENSITIVE");
                if expect.is_none_or(|state| expect_matches(node, state)) {
                    return Ok(json!({"exists":true,"id":node.id}));
                }
            }
            _ => bail!("AMBIGUOUS"),
        }
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            bail!(if is_wait {
                "WAIT_TIMEOUT"
            } else {
                "ASSERTION_FAILED"
            });
        }
        thread::sleep(remaining.min(Duration::from_millis(100)));
        s.check_access()?;
        if let Some(name) = target.name.as_deref() {
            s.resolve_name(name)?;
        } else {
            s.refresh(true)?;
        }
    }
}

fn dispatch(s: &mut Session, step: &Step, mut wire: Value, started: Instant) -> Result<Value> {
    use Step::*;
    match step {
        Wait { target, expect, .. } | Assert { target, expect, .. } => {
            let deadline = started + Duration::from_millis(timeout(step).into());
            return observe(
                s,
                target,
                expect.as_ref(),
                deadline,
                matches!(step, Wait { .. }),
            );
        }
        Cue { hold_ms, .. } => {
            let end = Instant::now() + Duration::from_millis(hold_ms.unwrap_or(0).into());
            loop {
                s.check_access()?;
                let remaining = end.saturating_duration_since(Instant::now());
                if remaining.is_zero() {
                    return Ok(json!({"held": true}));
                }
                thread::sleep(remaining.min(Duration::from_millis(100)));
            }
        }
        Move {
            target: Some(target),
            ..
        }
        | Click {
            target: Some(target),
            ..
        }
        | Drag {
            target: Some(target),
            ..
        }
        | Scroll {
            target: Some(target),
            ..
        } => {
            wire["point"] = json!(resolve_point(s.store.read()?, target)?);
        }
        _ => {}
    }
    wire.as_object_mut()
        .context("INVALID_STEP")?
        .retain(|key, field| key != "target" && !field.is_null());
    s.execute(wire)
}

pub fn run(s: &mut Session, steps: Vec<Step>, rev: Option<i64>) -> Result<Value> {
    let start = Instant::now();
    let mut completed = Vec::new();
    let mut index = 0;
    let mut stage = "validate";
    let result: Result<()> = (|| {
        ensure!((1..=128).contains(&steps.len()), "INVALID_STEP_COUNT");
        let status = s.status()?;
        let mut plan = Plan {
            snapshot: s.store.read()?,
            grant: &status["grant"],
            recording: status["recording"] == true,
            files: HashSet::new(),
            budget_ms: 600_000,
        };
        for (i, step) in steps.iter().enumerate() {
            index = i;
            plan.check(step)?;
        }
        stage = "execute";
        for (i, step) in steps.iter().enumerate() {
            index = i;
            let started = Instant::now();
            ensure!(
                started.duration_since(start) < Duration::from_secs(600),
                "SCENARIO_TIMEOUT"
            );
            if (i == 0 && rev.is_some())
                || !matches!(
                    step,
                    Step::Cue { .. }
                        | Step::Screenshot { .. }
                        | Step::RecordStart { .. }
                        | Step::RecordStop {}
                )
            {
                let selector = match step {
                    Step::Click { target, .. }
                    | Step::Drag { target, .. }
                    | Step::Move { target, .. }
                    | Step::Scroll { target, .. } => target.as_ref(),
                    _ => None,
                };
                if let Some(name) = selector.and_then(|v| v.name.as_deref()) {
                    s.resolve_name(name)?;
                } else {
                    s.refresh(true)?;
                }
            }
            let observed_rev = s.store.read()?.rev;
            ensure!(
                i != 0 || rev.is_none_or(|v| v == observed_rev),
                "STALE_REVISION"
            );
            let wire = serde_json::to_value(step)?;
            let op = wire["op"].clone();
            let result = dispatch(s, step, wire, started)?;
            completed.push(json!({"index":i,"op":op,"rev":s.store.read()?.rev,
                "elapsedMs":started.elapsed().as_secs_f64()*1000.0,"result":result}));
        }
        s.check_access()
    })();
    let mut report = json!({"ok":result.is_ok(),"rev":s.store.read().ok().map(|v| v.rev),
        "completed":completed.len(),"steps":completed,"elapsedMs":start.elapsed().as_secs_f64()*1000.0});
    if let Err(error) = result {
        s.abort_media();
        report["failedStep"] = json!(index);
        report["stage"] = json!(stage);
        report["error"] = json!(error.to_string());
        return Err(Failure { report }.into());
    }
    Ok(report)
}
