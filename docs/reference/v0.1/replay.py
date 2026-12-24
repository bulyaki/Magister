"""Offline Magister contract checks. No desktop access, input, capture or networking."""
import copy
import json
from pathlib import Path
from time import perf_counter_ns
import statistics
import sys

BASE = Path(__file__).resolve().parent
def load(n):
    return json.loads(next((BASE / "examples").glob(f"{n:02d}-*.json")).read_text(encoding="utf8"))

def need(test, why):
    if not test:
        raise ValueError(why)

def index(s):
    items, parents = {}, {}
    spaces = {space["id"]:space for space in s["spaces"]}
    need(len(spaces) == len(s["spaces"]), "DUPLICATE_SPACE")
    offline = s["origin"] == "image"
    if offline:
        need(not any(v for k,v in s["capabilities"].items() if k != "inspect"),"STATIC_IMAGE")
        need(not any(space["inputMapped"] for space in spaces.values()),"STATIC_MAPPING")
    def add(node, parent=None, depth=0):
        key = node["id"]
        need(depth <= 64 and len(items) < 50000, "TREE_LIMIT")
        need(key not in items, "DUPLICATE_ID")
        items[key], parents[key] = node, parent
        if node["sensitive"]:
            need(not any(f in node for f in ("name","value","key")), "PRIVATE_FIELD")
        if offline:
            need(not node["actions"], "IMAGE_ACTION")
        if "box" in node:
            space = spaces.get(node.get("space"))
            need(space, "UNKNOWN_SPACE")
            x,y,w,h = node["box"]
            need(w>0 and h>0 and x>=0 and y>=0 and x+w<=space["width"] and y+h<=space["height"],"OUT_OF_BOUNDS")
        for child in node["children"]:
            add(child,key,depth+1)
    add(s["root"])
    return items, parents

def apply(s, d, retired=None):
    """Commit one ordered transaction or raise without mutating the input snapshot."""
    need(d["kind"]=="delta" and s["kind"]=="snapshot", "BAD_KIND")
    need(all(s[k]==d[k] for k in ("schema","session","scope")), "WRONG_SCOPE")
    need(s["rev"]==d["from"] and d["rev"]>s["rev"] and d["observedMs"]>=s["observedMs"], "REVISION_GAP")
    candidate=copy.deepcopy(s)
    dead=set() if retired is None else set(retired)
    items,parents=index(candidate)
    need(not dead.intersection(items), "REUSED_ID")
    for op in d["ops"]:
        kind=op["op"]
        if kind in ("move","remove","set"):
            item=items.get(op["id"])
            need(item is not None,"UNKNOWN_NODE")
            if kind=="set":
                allowed={"name","value","visible","enabled","occluded","expanded","checked","focused","selected","actions","box"}
                need(op["fields"] and set(op["fields"])<=allowed,"ILLEGAL_CHANGE")
                item.update(copy.deepcopy(op["fields"]))
            else:
                parent=parents[op["id"]]
                need(parent is not None,"ROOT_CHANGE")
                items[parent]["children"].remove(item)
        if kind in ("insert","move"):
            if kind=="insert":
                item=copy.deepcopy(op["node"])
            items2,_=index(candidate)
            need(op["parent"] in items2, "INVALID_PARENT")
            dest=items2[op["parent"]]["children"]
            need(0 <= op["index"] <= len(dest),"INVALID_INDEX")
            dest.insert(op["index"],item)
        need(kind in ("insert","move","remove","set"), "UNKNOWN_OPERATION")
        new,parents=index(candidate)
        dead.update(set(items)-set(new))
        need(not dead.intersection(new),"REUSED_ID")
        items=new
    candidate.update(rev=d["rev"],observedMs=d["observedMs"])
    if retired is not None:
        retired.update(dead)
    return candidate

def preflight(s, a):
    """Selected data checks only. This is deliberately incapable of authorising or sending input."""
    need(s["origin"]=="live","STATIC_IMAGE")
    need(all(a[k]==s[k] for k in ("schema","session","scope")),"WRONG_SCOPE")
    need(a["expectedRev"]==s["rev"],"STALE_REVISION")
    items,_=index(s)
    node=items.get(a["target"])
    need(node is not None and a["verb"] in node["actions"],"UNAVAILABLE")
    need(node["visible"] is True and node["enabled"] is True and node["occluded"] is False,"NOT_ACTIONABLE")
    need(not node["sensitive"],"SENSITIVE")
    if a["via"]=="physical":
        cap = "keyboard" if a["verb"] in ("press","type") else "pointer"
        need(s["capabilities"][cap] and "box" in node and any(
            p["id"]==node["space"] and p["inputMapped"] for p in s["spaces"]), "UNMAPPED")
    else:
        need(s["capabilities"]["semantic"],"UNAVAILABLE")
    return node["id"]

def resolve(s, locator):
    items,parents=index(s)
    hits=[]
    for key,node in items.items():
        if not all(node.get(f)==v for f,v in locator.items() if f in ("key","role","name")):
            continue
        lineage=[]
        owner=parents[key]
        while owner is not None:
            lineage.append(items[owner])
            owner=parents[owner]
        if not any(x["role"]=="window" and x.get("name")==locator["window"] for x in lineage):
            continue
        if "ancestor" in locator and not any(x.get("name")==locator["ancestor"] for x in lineage):
            continue
        hits.append(node)
    need(len(hits)==1,"AMBIGUOUS" if hits else "NO_MATCH")
    return hits[0]

def run():
    live,action,change,after,outcome,image,scenario,stale=[load(n) for n in range(1,9)]
    need(preflight(live,action)=="export1","UNEXPECTED_TARGET")
    need(apply(live,change)==after,"REPLAY_MISMATCH")
    need(live==load(1) and outcome["rev"]==after["rev"] and outcome["requestId"]==action["requestId"],"RESULT_MISMATCH")
    index(image)
    pixels=load(9)
    visual_action={**action,"session":pixels["session"],"scope":pixels["scope"],
                   "target":"liveExport","expectedRev":pixels["rev"],"requestId":"r10"}
    need(preflight(pixels, visual_action)=="liveExport","WRONG_VISUAL_TARGET")
    # Resolve the same selectors for testing and demo against the before/after fixtures.
    for mode in ("test","demo"):
        current=live
        for step in scenario["steps"]:
            if step["op"]=="cue":
                continue
            target=resolve(current,step["target"])
            if step["op"]=="click":
                need(target["id"]==action["target"] and scenario["profiles"][mode]["via"]==action["via"],"WRONG_PLAN")
                current=apply(current,change)
            else:
                need(step["op"] in ("wait","assert") and all(k in target and target[k]==v for k,v in step["expect"].items()),"POSTCONDITION")
        need(current==after,"SCENARIO_FAILED")
    expected=[]
    def rejects(why, fn, *args):
        try:
            fn(*args)
        except ValueError as error:
            need(str(error)==why,"EXPECTED_"+why+"_GOT_"+str(error))
            expected.append(why)
            return
        raise RuntimeError("Unexpectedly accepted "+why)
    rejects(stale["code"],preflight,after,{**action,"requestId":stale["requestId"]})
    rejects("STATIC_IMAGE",preflight,image,action)
    rejects("UNAVAILABLE",preflight,pixels,{**visual_action,"via":"semantic"})
    rejects("WRONG_SCOPE",apply,live,{**change,"session":"different"})
    rejects("REVISION_GAP",apply,after,change)
    def bad(*ops):
        return {**change,"ops":list(ops)}
    def set_fields(**fields):
        return dict(op="set",id="export1",fields=fields)
    ins=change["ops"][1]
    rejects("DUPLICATE_ID",apply,live,bad(ins,ins))
    rejects("OUT_OF_BOUNDS",apply,live,bad(set_fields(box=[1439,54,120,36])))
    rejects("ILLEGAL_CHANGE",apply,live,bad(set_fields(id="play1")))
    rejects("INVALID_PARENT",apply,live,bad(dict(op="move",id="bar1",parent="play1",index=0)))
    rejects("ROOT_CHANGE",apply,live,bad(dict(op="remove",id="desktop")))
    rejects("REUSED_ID",apply,live,bad(ins,dict(op="remove",id="popup1"),ins))
    hidden=copy.deepcopy(live)
    index(hidden)[0]["export1"]["occluded"]=True
    rejects("NOT_ACTIONABLE",preflight,hidden,action)
    private=copy.deepcopy(live)
    index(private)[0]["export1"]["sensitive"]=True
    rejects("PRIVATE_FIELD",index,private)
    blocked=copy.deepcopy(live)
    blocked["spaces"][0]["inputMapped"]=False
    rejects("UNMAPPED",preflight,blocked,action)
    ambiguous=copy.deepcopy(live)
    index(ambiguous)[0]["play1"]["name"]="Export"
    rejects("AMBIGUOUS",resolve,ambiguous,scenario["steps"][1]["target"])
    rejects("NO_MATCH",resolve,live,scenario["steps"][2]["target"])
    need(load(1)==live,"FAILED_ATOMICITY")
    print(f"PASS: exact snapshot replay, both scenario profiles, {len(expected)} rejection cases.")
    print(", ".join(expected))

def benchmark():
    """Synthetic, warm Python JSON + UTF-8 serialisation only. No file I/O inside timer."""
    def measure(x):
        def encode():
            return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf8")
        for _ in range(12):
            encode()
        times=[]
        for _ in range(200):
            a=perf_counter_ns()
            b=encode()
            times.append((perf_counter_ns()-a)/1_000_000.0)
        return [len(b),round(statistics.median(times),4),round(sorted(times)[189],4)]
    sample=load(1)
    button=index(sample)[0]["play1"]
    def make(n):
        tree=copy.deepcopy(sample)
        panel=index(tree)[0]["win1"]
        panel["children"]=[]
        for i in range(n):
            panel["children"].append({**button,"id":f"b{i}","key":f"control.{i}","name":f"Item {i}",
                "box":[(i%100)*14,(i//100)*17,12,15]})
        index(tree)
        return tree
    results={f"{n} control snapshot":measure(make(n)) for n in (100,1000,5000)}
    results["menu delta"]=measure(load(3))
    results["single field delta"]=measure({**load(3),"ops":[load(3)["ops"][0]]})
    print(json.dumps({"columns":["bytes","p50_ms","p95_ms"],"python":sys.version.split()[0],"results":results},indent=2))

if __name__=="__main__":
    if "--bench" in sys.argv:
        benchmark()
    else:
        run()

