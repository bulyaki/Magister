use magister::*;
use serde_json::{Value, from_value, json, to_value};
use std::sync::Arc;
fn example(i: usize) -> Value {
    let path = std::fs::read_dir("docs/reference/v0.1/examples")
        .unwrap()
        .flatten()
        .find(|f| {
            f.file_name()
                .to_string_lossy()
                .starts_with(&format!("{i:02}-"))
        })
        .unwrap();
    serde_json::from_slice(&std::fs::read(path.path()).unwrap()).unwrap()
}
fn snap(i: usize) -> Snapshot {
    from_value(example(i)).unwrap()
}
fn store() -> Store {
    Store::new(snap(1), Value::Null).unwrap()
}
fn selector(i: usize) -> Selector {
    from_value(example(7)["steps"][i]["target"].clone()).unwrap()
}
fn bad(v: Value) -> Delta {
    let mut d = example(3);
    d["ops"] = v;
    from_value(d).unwrap()
}
#[test]
fn schema_and_six_negatives() {
    for i in 1..=9 {
        check(&example(i)).unwrap()
    }
    for (i, path, value) in [
        (
            1,
            "/root/children/0/children/0/children/0/children/1/sensitive",
            json!(true),
        ),
        (1, "/root/children/0/children/0/box", json!([0, 0, 0, 900])),
        (2, "/verb", json!("type")),
        (3, "/ops/0/fields", json!({"id":"reuse","expanded":true})),
        (6, "/capabilities/pointer", json!(true)),
        (7, "/profiles/demo/via", json!("semantic")),
    ] {
        let mut v = example(i);
        *v.pointer_mut(path).unwrap() = value;
        assert!(check(&v).is_err(), "{path}")
    }
}
#[test]
fn profiles_and_exact_replay() {
    let a = example(2);
    let d = from_value(example(3)).unwrap();
    for profile in ["test", "demo"] {
        let mut s = store();
        s.read().unwrap().preflight(&a).unwrap();
        assert_eq!(example(7)["profiles"][profile]["via"], a["via"]);
        for step in example(7)["steps"].as_array().unwrap() {
            if step["op"] == "cue" {
                continue;
            }
            let n = s
                .read()
                .unwrap()
                .root
                .resolve(&from_value(step["target"].clone()).unwrap())
                .unwrap();
            if step["op"] == "click" {
                assert_eq!(n.id, a["target"]);
                s.apply(&d).unwrap()
            } else {
                for (k, v) in step["expect"].as_object().unwrap() {
                    assert_eq!(&to_value(n).unwrap()[k], v)
                }
            }
        }
        assert_eq!(to_value(s.read().unwrap()).unwrap(), example(4));
        assert_eq!(example(5)["rev"], s.read().unwrap().rev);
        assert_eq!(example(5)["requestId"], a["requestId"]);
    }
    snap(6).validate().unwrap();
    let mut v = a;
    v["scope"] = json!("livepixels01");
    v["session"] = json!("s9");
    v["expectedRev"] = json!(9);
    v["target"] = json!("liveExport");
    snap(9).preflight(&v).unwrap();
}
#[test]
fn sixteen_rejections_and_rollback() {
    let a = example(2);
    let err = |r: anyhow::Result<()>| r.unwrap_err().to_string();
    assert_eq!(err(snap(4).preflight(&a)), example(8)["code"]);
    assert_eq!(err(snap(6).preflight(&a)), "STATIC_IMAGE");
    let mut v = a.clone();
    v["scope"] = json!("livepixels01");
    v["session"] = json!("s9");
    v["expectedRev"] = json!(9);
    v["target"] = json!("liveExport");
    v["via"] = json!("semantic");
    assert_eq!(err(snap(9).preflight(&v)), "UNAVAILABLE");
    let mut wrong: Delta = from_value(example(3)).unwrap();
    wrong.session = "x".into();
    let mut s = store();
    assert_eq!(err(s.apply(&wrong)), "WRONG_SCOPE");
    let mut after = Store::new(snap(4), Value::Null).unwrap();
    assert_eq!(
        err(after.apply(&from_value(example(3)).unwrap())),
        "REVISION_GAP"
    );
    let ins = &example(3)["ops"][1];
    for (ops, reason) in [
        (json!([ins, ins]), "DUPLICATE_ID"),
        (
            json!([{"op":"set","id":"export1","fields":{"box":[1439,54,120,36]}}]),
            "OUT_OF_BOUNDS",
        ),
        (
            json!([{"op":"set","id":"export1","fields":{"id":"play1"}}]),
            "ILLEGAL_CHANGE",
        ),
        (
            json!([{"op":"move","id":"bar1","parent":"play1","index":0}]),
            "INVALID_PARENT",
        ),
        (json!([{"op":"remove","id":"desktop"}]), "ROOT_CHANGE"),
        (json!([ins,{"op":"remove","id":"popup1"},ins]), "REUSED_ID"),
    ] {
        assert_eq!(err(s.apply(&bad(ops))), reason);
        assert_eq!(to_value(s.read().unwrap()).unwrap(), example(1));
    }
    let changed = |i: usize, k: &str, v: Value| -> Snapshot {
        let mut b = example(1);
        b["root"]["children"][0]["children"][0]["children"][0]["children"][i][k] = v;
        from_value(b).unwrap()
    };
    assert_eq!(
        err(changed(1, "occluded", json!(true)).preflight(&a)),
        "NOT_ACTIONABLE"
    );
    assert_eq!(
        err(changed(1, "sensitive", json!(true)).validate()),
        "PRIVATE_FIELD"
    );
    let mut x = snap(1);
    x.spaces[0].input_mapped = false;
    assert_eq!(err(x.preflight(&a)), "UNMAPPED");
    assert_eq!(
        changed(0, "name", json!("Export"))
            .root
            .resolve(&selector(1))
            .unwrap_err()
            .to_string(),
        "AMBIGUOUS"
    );
    assert_eq!(
        x.root.resolve(&selector(2)).unwrap_err().to_string(),
        "NO_MATCH"
    );
}
#[test]
fn expiry_resize_dpi_stale_cancel() {
    let mut s = store();
    for i in 1..=65 {
        let mut n = s.read().unwrap().clone();
        Arc::make_mut(&mut n.root).enabled = Some(i % 2 == 0);
        s.observe(n, i, Value::Null).unwrap();
    }
    assert_eq!(s.changes(41).unwrap()["kind"], "resync");
    assert_eq!(s.changes(106).unwrap()["kind"], "unchanged");
    assert_eq!(
        s.changes(42).unwrap()["deltas"].as_array().unwrap().len(),
        64
    );
    let mut n = s.read().unwrap().clone();
    n.spaces[0].width += 1;
    s.observe(n.clone(), 66, Value::Null).unwrap();
    assert_eq!(s.changes(106).unwrap()["kind"], "resync");
    assert!(s.observe(n, 67, Value::Null).is_err());
    s.observe(s.read().unwrap().clone(), 68, json!({"scale":2}))
        .unwrap();
    assert_eq!(s.changes(107).unwrap()["kind"], "resync");
    assert!(
        s.observe(s.read().unwrap().clone(), 67, Value::Null)
            .is_err()
    );
    s.close();
    assert!(s.read().is_err() && s.changes(1).is_err() && s.bytes().is_err())
}
#[test]
fn limits_secrets_and_retirement() {
    let mut n = snap(1);
    let root = Arc::make_mut(&mut n.root);
    root.sensitive = true;
    root.redact(false);
    let output = serde_json::to_string(&n).unwrap();
    assert!(!output.contains("Export") && !output.contains("file.export"));
    n.validate().unwrap();
    let child = n.root.children[0].clone();
    Arc::make_mut(&mut n.root).children = vec![child; 10001];
    assert_eq!(n.validate().unwrap_err().to_string(), "TREE_LIMIT");
    let mut s = store();
    s.apply(&bad(
        json!([{"op":"move","id":"play1","parent":"bar1","index":1},{"op":"remove","id":"play1"}]),
    ))
    .unwrap();
    let mut d = bad(
        json!([{"op":"insert","parent":"bar1","index":0,"node":snap(1).root.get("play1").unwrap()}]),
    );
    d.rev = 43;
    d.from = 42;
    assert_eq!(s.apply(&d).unwrap_err().to_string(), "REUSED_ID");
}

#[cfg(unix)]
#[test]
fn native_startup_recovery_is_bounded() {
    use std::{fs, os::unix::fs::PermissionsExt, process::Command};
    let dir = tempfile::tempdir().unwrap();
    let provider = dir.path().join("provider");
    let attempts = dir.path().join("attempts");
    let response = dir.path().join("response");
    fs::write(&response, format!("{}\n", json!({"snapshot":example(1)}))).unwrap();
    fs::write(
        &provider,
        r#"#!/bin/sh
read -r request || exit 1
printf x >> "$ATTEMPTS"
case "$FAILURE" in
    stopped) exit 1 ;;
    truncated) printf '{"snapshot":'; exit 1 ;;
    denied) echo '{"error":"TARGET_NOT_GRANTED"}'; exit ;;
esac
if [ "$(cat "$ATTEMPTS")" = x ]; then
    if [ "$FAILURE" = unavailable ]; then echo '{"error":"NATIVE_UNAVAILABLE"}'; fi
    exit 1
fi
cat "$RESPONSE"
"#,
    )
    .unwrap();
    fs::set_permissions(&provider, fs::Permissions::from_mode(0o700)).unwrap();
    let run = |app: &str, failure: &str, count: usize| {
        fs::write(&attempts, "").unwrap();
        let out = Command::new(env!("CARGO_BIN_EXE_magister"))
            .args(["snapshot", "--app", app])
            .env("MAGISTER_PYTHON", &provider)
            .env("MAGISTER_APP", app)
            .env("MAGISTER_PID", std::process::id().to_string())
            .env("ATTEMPTS", &attempts)
            .env("RESPONSE", &response)
            .env("FAILURE", failure)
            .output()
            .unwrap();
        assert_eq!(
            fs::read(&attempts).unwrap().len(),
            count,
            "{failure}: {out:?}"
        );
        if out.status.success() {
            let snapshot: Snapshot = serde_json::from_slice(&out.stdout).unwrap();
            assert_eq!(snapshot.rev, 1);
            Value::Null
        } else {
            assert!(out.stdout.is_empty());
            serde_json::from_slice::<Value>(&out.stderr).unwrap()["error"].clone()
        }
    };
    assert_eq!(run("StudioDemo", "stopped", 1), "PROVIDER_STOPPED");
    assert_eq!(run("App", "truncated", 1), "INVALID_PROVIDER_RESPONSE");
    assert_eq!(run("App", "denied", 1), "TARGET_NOT_GRANTED");
    if cfg!(target_os = "linux") {
        assert_eq!(run("App", "disconnect", 2), Value::Null);
        assert_eq!(run("App", "unavailable", 2), Value::Null);
        assert_eq!(run("App", "stopped", 2), "PROVIDER_STOPPED");
    } else {
        assert_eq!(run("App", "stopped", 1), "PROVIDER_STOPPED");
    }
}
