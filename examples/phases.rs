//! In-memory phases and atomic file replacement, separate from live timings.
use magister::{Snapshot, Store};
use serde_json::{Value, json};
use std::{hint::black_box, io::Write, time::Instant};
fn measure(name: &str, mut work: impl FnMut() -> usize) {
    let mut ns = vec![];
    let mut bytes = 0;
    for i in 0..1012 {
        let t = Instant::now();
        bytes = black_box(work());
        if i >= 12 {
            ns.push(t.elapsed().as_secs_f64() * 1000.)
        }
    }
    ns.sort_by(f64::total_cmp);
    println!(
        "{}",
        json!({"phase":name,"n":ns.len(),"bytes":bytes,"p50":ns[499],"p95":ns[949],"p99":ns[989]})
    );
}
fn main() {
    let mut x: Value =
        serde_json::from_str(include_str!("../docs/reference/v0.1/examples/01-live.json")).unwrap();
    let button = x["root"]["children"][0]["children"][0]["children"][0]["children"][0].clone();
    x["root"]["children"][0]["children"][0]["children"] = Value::Array(
        (0..1000)
            .map(|i| {
                let mut b = button.clone();
                b["id"] = json!(format!("b{i}"));
                b["key"] = json!(format!("control.{i}"));
                b["name"] = json!(format!("Item {i}"));
                b["box"] = json!([(i % 100) * 14, (i / 100) * 17, 12, 15]);
                b
            })
            .collect(),
    );
    let tree: Snapshot = serde_json::from_value(x).unwrap();
    let bytes = serde_json::to_vec(&tree).unwrap();
    measure("serialize_1000", || {
        black_box(serde_json::to_vec(black_box(&tree)).unwrap()).len()
    });
    let tmp = tempfile::tempdir().unwrap();
    let path = tmp.path().join("tree.json");
    measure("atomic_replace", || {
        let mut f = tempfile::NamedTempFile::new_in(tmp.path()).unwrap();
        f.write_all(&bytes).unwrap();
        f.flush().unwrap();
        f.persist(&path).unwrap();
        bytes.len()
    });
    let mut store = Store::new(tree, Value::Null).unwrap();
    let mut seq = 0;
    measure("reconcile_validate_encode_1000", || {
        seq += 1;
        let mut next = store.read().unwrap().clone();
        std::sync::Arc::make_mut(&mut next.root).enabled = Some(seq % 2 == 0);
        store.observe(next, seq, Value::Null).unwrap();
        assert_eq!(store.read().unwrap().rev, 41 + seq as i64);
        store.bytes().unwrap().len()
    });
}
