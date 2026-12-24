//! Magister read-only wire contract and transactional revision store.
use anyhow::{Result, bail, ensure};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};
use std::{
    collections::{HashMap, HashSet, VecDeque},
    sync::{Arc, LazyLock},
};

pub const SCHEMA: &str = "magister/0.1";
static VALIDATOR: LazyLock<jsonschema::Validator> = LazyLock::new(|| {
    let schema =
        serde_json::from_str(include_str!("../docs/reference/v0.1/magister.schema.json")).unwrap();
    jsonschema::validator_for(&schema).unwrap()
});
pub fn check(v: &Value) -> Result<()> {
    ensure!(VALIDATOR.is_valid(v), "INVALID_SCHEMA");
    Ok(())
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Node {
    pub id: String,
    pub role: String,
    pub visible: Option<bool>,
    pub enabled: Option<bool>,
    pub occluded: Option<bool>,
    pub sensitive: bool,
    pub actions: Vec<String>,
    pub sources: Vec<String>,
    #[serde(rename = "box", skip_serializing_if = "Option::is_none")]
    pub rect: Option<[u32; 4]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub space: Option<String>,
    pub children: Vec<Arc<Node>>,
    // Optional states distinguish an absent property from explicit null.
    #[serde(flatten)]
    pub fields: Map<String, Value>,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct Space {
    pub id: String,
    pub unit: String,
    pub width: u32,
    pub height: u32,
    pub input_mapped: bool,
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct Snapshot {
    pub schema: String,
    pub kind: String,
    pub origin: String,
    pub scope: String,
    pub session: String,
    pub rev: i64,
    pub observed_ms: i64,
    pub coverage: String,
    pub issues: Vec<String>,
    pub spaces: Vec<Space>,
    pub capabilities: HashMap<String, bool>,
    pub root: Arc<Node>,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "lowercase", deny_unknown_fields)]
pub enum Op {
    Set {
        id: String,
        fields: Map<String, Value>,
    },
    Insert {
        parent: String,
        index: usize,
        node: Arc<Node>,
    },
    Remove {
        id: String,
    },
    Move {
        id: String,
        parent: String,
        index: usize,
    },
}
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Delta {
    pub schema: String,
    pub kind: String,
    pub scope: String,
    pub session: String,
    pub from: i64,
    pub rev: i64,
    pub observed_ms: i64,
    pub ops: Vec<Op>,
}
#[derive(Default, Deserialize, Serialize, rmcp::schemars::JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Selector {
    pub window: Option<String>,
    pub role: Option<String>,
    pub name: Option<String>,
    pub key: Option<String>,
    pub ancestor: Option<String>,
}
use rmcp::schemars;
impl Node {
    pub fn redact(&mut self, inherited: bool) {
        self.sensitive |= inherited;
        if self.sensitive {
            for k in ["name", "key", "value"] {
                self.fields.remove(k);
            }
            self.actions.clear();
        }
        for c in &mut self.children {
            Arc::make_mut(c).redact(self.sensitive)
        }
    }
    pub fn get(&self, id: &str) -> Option<&Node> {
        if self.id == id {
            Some(self)
        } else {
            self.children.iter().find_map(|n| n.get(id))
        }
    }
    fn matches<'a>(&'a self, s: &Selector, window: bool, ancestor: bool, hits: &mut Vec<&'a Node>) {
        let named = |v: &Option<String>, k: &str| {
            v.as_ref()
                .is_none_or(|x| self.fields.get(k) == Some(&Value::String(x.clone())))
        };
        if window
            && ancestor
            && s.role.as_ref().is_none_or(|r| r == &self.role)
            && named(&s.name, "name")
            && named(&s.key, "key")
        {
            hits.push(self)
        }
        for c in &self.children {
            c.matches(
                s,
                window || (self.role == "window" && named(&s.window, "name")),
                ancestor || named(&s.ancestor, "name"),
                hits,
            )
        }
    }
    pub fn find(&self, s: &Selector) -> Vec<&Node> {
        let mut hits = vec![];
        self.matches(s, s.window.is_none(), s.ancestor.is_none(), &mut hits);
        hits
    }
    pub fn resolve(&self, s: &Selector) -> Result<&Node> {
        match self.find(s).as_slice() {
            [] => bail!("NO_MATCH"),
            [x] => Ok(x),
            _ => bail!("AMBIGUOUS"),
        }
    }
    pub fn outline(&self) -> Value {
        json!({"id":self.id,"role":self.role,"name":self.fields.get("name"),"children":self.children.iter().map(|c|c.outline()).collect::<Vec<_>>()})
    }
}
type Paths = HashMap<String, Vec<usize>>;
impl Snapshot {
    fn index(&self, retired: &HashSet<String>) -> Result<Paths> {
        let mut paths = HashMap::new();
        let mut spaces = HashSet::new();
        for s in &self.spaces {
            ensure!(spaces.insert(&s.id), "DUPLICATE_SPACE")
        }
        let mut pending = vec![(&*self.root, vec![])];
        while let Some((n, path)) = pending.pop() {
            ensure!(
                path.len() <= 64 && paths.len() < 50000 && n.children.len() <= 10000,
                "TREE_LIMIT"
            );
            ensure!(!retired.contains(&n.id), "REUSED_ID");
            ensure!(
                paths.insert(n.id.clone(), path.clone()).is_none(),
                "DUPLICATE_ID"
            );
            ensure!(
                !n.sensitive
                    || !["name", "value", "key"]
                        .iter()
                        .any(|&f| n.fields.contains_key(f)),
                "PRIVATE_FIELD"
            );
            ensure!(
                self.origin != "image" || n.actions.is_empty(),
                "IMAGE_ACTION"
            );
            if let Some([x, y, w, h]) = n.rect {
                let s = self
                    .spaces
                    .iter()
                    .find(|s| Some(&s.id) == n.space.as_ref())
                    .ok_or_else(|| anyhow::anyhow!("UNKNOWN_SPACE"))?;
                ensure!(
                    w > 0
                        && h > 0
                        && x.checked_add(w).is_some_and(|r| r <= s.width)
                        && y.checked_add(h).is_some_and(|b| b <= s.height),
                    "OUT_OF_BOUNDS"
                );
            }
            for (i, c) in n.children.iter().enumerate() {
                let mut p = path.clone();
                p.push(i);
                pending.push((c, p))
            }
        }
        Ok(paths)
    }
    pub fn validate(&self) -> Result<()> {
        self.index(&HashSet::new())?;
        ensure!(self.kind == "snapshot", "BAD_KIND");
        check(&serde_json::to_value(self)?)
    }
    /// Offline fixture consistency only. This cannot grant or perform an action.
    pub fn preflight(&self, a: &Value) -> Result<()> {
        ensure!(self.origin == "live", "STATIC_IMAGE");
        ensure!(
            a["session"] == self.session && a["scope"] == self.scope && a["schema"] == self.schema,
            "WRONG_SCOPE"
        );
        ensure!(a["expectedRev"] == self.rev, "STALE_REVISION");
        let n = self
            .root
            .get(a["target"].as_str().unwrap_or(""))
            .ok_or_else(|| anyhow::anyhow!("UNAVAILABLE"))?;
        ensure!(n.actions.iter().any(|v| a["verb"] == *v), "UNAVAILABLE");
        ensure!(
            n.visible == Some(true) && n.enabled == Some(true) && n.occluded == Some(false),
            "NOT_ACTIONABLE"
        );
        ensure!(!n.sensitive, "SENSITIVE");
        if a["via"] == "physical" {
            let cap = if matches!(a["verb"].as_str(), Some("press" | "type")) {
                "keyboard"
            } else {
                "pointer"
            };
            ensure!(
                self.capabilities.get(cap) == Some(&true)
                    && n.rect.is_some()
                    && self
                        .spaces
                        .iter()
                        .any(|s| s.input_mapped && Some(&s.id) == n.space.as_ref()),
                "UNMAPPED"
            );
        } else {
            ensure!(
                self.capabilities.get("semantic") == Some(&true),
                "UNAVAILABLE"
            )
        }
        check(a)
    }
}
fn edit<'a>(root: &'a mut Arc<Node>, path: &[usize]) -> &'a mut Node {
    let mut n = Arc::make_mut(root);
    for &i in path {
        n = Arc::make_mut(&mut n.children[i]);
    }
    n
}
fn insert(
    root: &mut Arc<Node>,
    paths: &Paths,
    parent: &str,
    index: usize,
    node: Arc<Node>,
) -> Result<()> {
    let p = paths
        .get(parent)
        .ok_or_else(|| anyhow::anyhow!("INVALID_PARENT"))?;
    let children = &mut edit(root, p).children;
    ensure!(index <= children.len(), "INVALID_INDEX");
    children.insert(index, node);
    Ok(())
}
const PATCH: &[&str] = &[
    "name", "value", "visible", "enabled", "occluded", "expanded", "checked", "focused",
    "selected", "actions", "box",
];
fn transaction(old: &Snapshot, d: &Delta, dead: &mut HashSet<String>) -> Result<Snapshot> {
    ensure!(d.kind == "delta" && old.kind == "snapshot", "BAD_KIND");
    ensure!(
        old.session == d.session && old.scope == d.scope && old.schema == d.schema,
        "WRONG_SCOPE"
    );
    ensure!(
        old.rev == d.from && d.rev > old.rev && d.observed_ms >= old.observed_ms,
        "REVISION_GAP"
    );
    for op in &d.ops {
        if let Op::Set { fields, .. } = op {
            ensure!(
                !fields.is_empty() && fields.keys().all(|k| PATCH.contains(&k.as_str())),
                "ILLEGAL_CHANGE"
            )
        }
    }
    check(&serde_json::to_value(d)?)?;
    let mut next = old.clone();
    let mut paths = next.index(dead)?;
    for op in &d.ops {
        let path = |id: &String| paths.get(id).ok_or_else(|| anyhow::anyhow!("UNKNOWN_NODE"));
        match op {
            Op::Set { id, fields } => {
                let n = edit(&mut next.root, path(id)?);
                let mut shallow = n.clone();
                shallow.children.clear();
                let mut v = serde_json::to_value(shallow)?;
                v.as_object_mut().unwrap().extend(fields.clone());
                let mut new: Node = serde_json::from_value(v)?;
                new.children = std::mem::take(&mut n.children);
                *n = new;
            }
            Op::Insert {
                parent,
                index,
                node,
            } => insert(&mut next.root, &paths, parent, *index, node.clone())?,
            Op::Remove { id } | Op::Move { id, .. } => {
                let (i, p) = path(id)?
                    .split_last()
                    .ok_or_else(|| anyhow::anyhow!("ROOT_CHANGE"))?;
                let node = edit(&mut next.root, p).children.remove(*i);
                let detached = next.index(dead)?;
                if let Op::Move { parent, index, .. } = op {
                    insert(&mut next.root, &detached, parent, *index, node)?
                } else {
                    dead.extend(paths.keys().filter(|k| !detached.contains_key(*k)).cloned())
                }
            }
        }
        paths = next.index(dead)?;
    }
    next.rev = d.rev;
    next.observed_ms = d.observed_ms;
    next.validate()?;
    Ok(next)
}

// Match only provider-issued identities. Reparenting or evidence changes that
// cannot be represented losslessly are served as a fresh baseline.
fn diff(a: &Node, b: &Node, out: &mut Vec<Op>) -> Result<()> {
    ensure!(a.id == b.id, "ROOT_CHANGE");
    if a == b {
        return Ok(());
    }
    let shallow = |n: &Node| {
        let mut x = n.clone();
        x.children.clear();
        serde_json::to_value(x)
    };
    let (old, new) = (shallow(a)?, shallow(b)?);
    let mut fields = Map::new();
    for k in old
        .as_object()
        .unwrap()
        .keys()
        .chain(new.as_object().unwrap().keys())
    {
        if old.get(k) != new.get(k) {
            ensure!(
                PATCH.contains(&k.as_str()) && new.get(k).is_some(),
                "NEW_BASELINE"
            );
            fields.insert(k.clone(), new[k].clone());
        }
    }
    if !fields.is_empty() {
        out.push(Op::Set {
            id: a.id.clone(),
            fields,
        })
    }
    let wanted: HashSet<_> = b.children.iter().map(|n| &n.id).collect();
    let mut order = vec![];
    for c in &a.children {
        if wanted.contains(&c.id) {
            order.push(c.clone())
        } else {
            out.push(Op::Remove { id: c.id.clone() })
        }
    }
    for (index, n) in b.children.iter().enumerate() {
        if let Some(i) = order[index..]
            .iter()
            .position(|x| x.id == n.id)
            .map(|i| i + index)
        {
            if i != index {
                let old = order.remove(i);
                order.insert(index, old);
                out.push(Op::Move {
                    id: n.id.clone(),
                    parent: a.id.clone(),
                    index,
                });
            }
            diff(&order[index], n, out)?;
        } else {
            order.insert(index, n.clone());
            out.push(Op::Insert {
                parent: a.id.clone(),
                index,
                node: n.clone(),
            });
        }
        ensure!(out.len() <= 1024, "NEW_BASELINE");
    }
    Ok(())
}
pub struct Store {
    current: Snapshot,
    encoded: Vec<u8>,
    retired: HashSet<String>,
    history: VecDeque<(i64, Value)>,
    closed: bool,
    sequence: u64,
    transform: Value,
}
impl Store {
    pub fn new(current: Snapshot, transform: Value) -> Result<Self> {
        current.validate()?;
        Ok(Self {
            encoded: serde_json::to_vec(&current)?,
            current,
            retired: HashSet::new(),
            history: VecDeque::new(),
            closed: false,
            sequence: 0,
            transform,
        })
    }
    pub fn read(&self) -> Result<&Snapshot> {
        ensure!(!self.closed, "CANCELLED");
        Ok(&self.current)
    }
    pub fn bytes(&self) -> Result<&[u8]> {
        self.read()?;
        Ok(&self.encoded)
    }
    pub fn transform(&self) -> &Value {
        &self.transform
    }
    pub fn close(&mut self) {
        self.closed = true;
        self.history.clear();
        self.encoded.clear();
        self.current.root = Arc::new(Node {
            children: vec![],
            fields: Map::new(),
            ..(*self.current.root).clone()
        });
    }
    pub fn apply(&mut self, d: &Delta) -> Result<()> {
        let mut retired = self.retired.clone();
        let candidate = transaction(self.read()?, d, &mut retired)?;
        let bytes = serde_json::to_vec(&candidate)?;
        self.history.push_back((d.from, serde_json::to_value(d)?));
        if self.history.len() > 64 {
            self.history.pop_front();
        }
        self.retired = retired;
        self.current = candidate;
        self.encoded = bytes;
        Ok(())
    }
    pub fn changes(&self, from: i64) -> Result<Value> {
        let s = self.read()?;
        if from == s.rev {
            return Ok(json!({"kind":"unchanged","session":s.session,"rev":s.rev}));
        }
        if let Some(i) = self.history.iter().position(|(r, _)| *r == from) {
            return Ok(
                json!({"kind":"changes","session":s.session,"rev":s.rev,"deltas":self.history.iter().skip(i).map(|(_,d)|d).collect::<Vec<_>>() }),
            );
        }
        Ok(json!({"kind":"resync","session":s.session,"rev":s.rev}))
    }
    pub fn observe(&mut self, mut next: Snapshot, seq: u64, transform: Value) -> Result<()> {
        let s = self.read()?;
        ensure!(
            next.session == s.session
                && next.scope == s.scope
                && next.origin == s.origin
                && next.schema == s.schema,
            "WRONG_SCOPE"
        );
        ensure!(
            seq > self.sequence && next.observed_ms >= s.observed_ms && next.rev == s.rev,
            "STALE_OBSERVATION"
        );
        Arc::make_mut(&mut next.root).redact(false);
        next.rev += 1;
        next.index(&self.retired)?;
        let same = s.spaces == next.spaces
            && self.transform == transform
            && s.issues == next.issues
            && s.coverage == next.coverage
            && s.capabilities == next.capabilities;
        if same && next.root == s.root {
            self.sequence = seq;
            return Ok(());
        }
        let mut d = Delta {
            kind: "delta".into(),
            scope: s.scope.clone(),
            schema: s.schema.clone(),
            session: s.session.clone(),
            from: s.rev,
            rev: next.rev,
            observed_ms: next.observed_ms,
            ops: vec![],
        };
        if same
            && diff(&s.root, &next.root, &mut d.ops).is_ok()
            && !d.ops.is_empty()
            && self.apply(&d).is_ok()
        {
            self.sequence = seq;
            return Ok(());
        }
        next.validate()?;
        let ids = next.index(&self.retired)?;
        let previous = self.current.index(&self.retired)?;
        let bytes = serde_json::to_vec(&next)?;
        self.retired
            .extend(previous.into_keys().filter(|k| !ids.contains_key(k)));
        self.history.clear();
        self.encoded = bytes;
        self.current = next;
        self.transform = transform;
        self.sequence = seq;
        Ok(())
    }
}
