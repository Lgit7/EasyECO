"""Independent eligibility gate for one same-device automatic pin swap.

This module consumes upstream, separately
authorized evidence; it does NOT decide datasheet equivalence from a net name,
validate a signature, grant authorization, edit a board or run native EDA.
Callers must obtain trusted_proof_sha256 and trusted_approval via a trusted
human/evidence-review channel, never from the untrusted AI intent. Synthetic
records are accepted only under explicit test mode. Rerun verify_qualified_plan
immediately before apply; the existing transaction/preflight gates remain mandatory.
"""
import hashlib,json,re
from pathlib import Path
from native import read, records, decode
from transaction import binding
from crosscheck import audit
from agent_review import resolve
from edit import geometry
from easyeco import plan

SCHEMA="ECO_SWAP_EVIDENCE_V1"
APPROVAL="ECO_SWAP_APPROVAL_V1"
CLASSES={"signal"}
DIRECTIONS={"input","output","bidirectional","passive"}
HEX=re.compile(r"^[0-9a-f]{64}$")
POWER=re.compile(r"(?:^|[_/.-])(?:AGND|DGND|PGND|GND|GROUND|VCC|VDD|VSS|VEE|VBUS|VBAT|VIN|VOUT|VREF|CHASSIS|NOCONNECT|NO_CONNECT|NC)(?:[A-Z0-9]*)(?:$|[_/.-])|^[+-]?\d+(?:\.\d+)?(?:V\d*|V)?$",re.I)

def sha(path):
    with Path(path).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def reject(msg): raise ValueError("auto-swap blocked: "+msg)

def one(xs,label):
    values=list(xs)
    if len(values)!=1:reject("ambiguous or missing "+label)
    return values[0]

def exact_string(items,label):
    values=list(items)
    if any(not isinstance(v,str) or not v.strip() or v!=v.strip() for v in values) or len(set(values))!=1:
        reject("ambiguous or missing "+label)
    return values[0]

def component_identity(path,kind,ref):
    rows=list(records(path,kind))
    cid=one((b["parentId"] for t,i,b in rows if t=="ATTR" and b.get("key")=="Designator" and b.get("value")==ref),kind+" reference")
    obj=one((b for t,i,b in rows if t=="COMPONENT" and i==cid),kind+" component")
    attrs=obj.get("attrs",{})
    if not isinstance(attrs,dict):reject("unreadable "+kind+" component attributes")
    vals={}
    for t,i,b in rows:
        if t=="ATTR" and b.get("parentId")==cid:
            vals.setdefault(b.get("key"),[]).append(b.get("value"))
    uid_values=vals.get("Unique ID",[])+([attrs["Unique ID"]] if "Unique ID" in attrs else [])
    dev_values=vals.get("Device",[])+([attrs["Device"]] if "Device" in attrs else [])
    if "DeviceName" in attrs:
        try:
            dn=attrs["DeviceName"]
            dn=decode(dn) if isinstance(dn,str) else dn
            if not isinstance(dn,dict) or not dn.get("uuid"):reject("missing DeviceName UUID")
            dev_values.append(dn["uuid"])
        except (ValueError,TypeError,KeyError):reject("unreadable DeviceName")
    return {"component_id":cid,
            "uid":exact_string(uid_values,kind+" Unique ID"),
            "device":exact_string(dev_values,kind+" Device UUID"),
            "explicit_symbol":one(vals.get("Symbol",[]),kind+" symbol") if kind=="SCH_PAGE" else None}

def snapshot(index,ref):
    """Collect only actual source bindings/identity/pins; not equivalence proof."""
    index=Path(index).resolve(strict=True)
    b0=binding(index)
    board=read(index)
    checked=audit(index)
    if not checked["passed"]:reject("unresolved or mismatched baseline schematic/PCB")
    sch=checked.get("schematic",{}).get(ref)
    p=board.get("parts",{}).get(ref)
    if not sch or not p or not p.get("footprint") or p.get("pins")!=sch.get("pins"):
        reject("target logical pin/footprint evidence incomplete")
    if sch.get("units") or sch.get("embedded_device_fallback",{}).get("symbol"):
        reject("multi-unit or inherited symbol unsupported for automatic swap")
    pcb=one((index.parent/"pcb").glob("*.epcb2"),"PCB document")
    page=one((q for q in (index.parent/"sch").rglob("*.esch2") if q.name==sch["sheet"]),"schematic sheet")
    a=component_identity(page,"SCH_PAGE",ref)
    z=component_identity(pcb,"PCB",ref)
    if a["uid"]!=z["uid"] or a["device"]!=z["device"]:reject("schematic/PCB device identity mismatch")
    if not isinstance(a["explicit_symbol"],str) or not a["explicit_symbol"].strip():reject("missing explicit symbol")
    # Exact same conservative copper limitation as edit.prepare, not reader count.
    routed=any(geometry(tag,obj) for tag,_,obj in records(pcb,"PCB"))
    b1=binding(index)
    if b0!=b1:reject("source changed while collecting evidence")
    return {"source_binding":b0, "identity":{"target":ref,"uid":a["uid"],"device":a["device"],
        "symbol":a["explicit_symbol"],"footprint":p["footprint"],"schematic_component_id":a["component_id"],
        "pcb_component_id":z["component_id"],"sheet":page.relative_to(index.parent).as_posix()},
        "pins":dict(p["pins"]),"routed":routed}

def canonical(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()

def parse_pinned(path,expected):
    if not isinstance(expected,str) or not HEX.fullmatch(expected):reject("independently pinned proof SHA256 missing")
    path=Path(path).resolve(strict=True)
    if path.stat().st_size>2*1024*1024:reject("oversized evidence")
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=expected:reject("proof digest mismatch")
    try:
        proof=decode(data.decode("utf-8-sig"))
    except (UnicodeError,ValueError):reject("invalid evidence")
    if not isinstance(proof,dict) or proof.get("schema")!=SCHEMA:reject("unknown evidence schema")
    return proof

def qualified_plan(index,request,proof_path,*,trusted_proof_sha256,trusted_approval,evidence_doc,allow_synthetic=False):
    """Return a normal legacy plan and a detached qualification receipt.
    Caller-supplied approval must come from independent trusted control channel.
    This module cannot attest a human signature or manufacturer PDF content.
    """
    index=Path(index).resolve(strict=True)
    # Existing explicit protect_* and pin/net request expectations still apply.
    ref,mapping=resolve(read(index),request)
    pair=sorted(p for p,q in mapping.items() if p!=q)
    if len(pair)!=2 or mapping[pair[0]]!=pair[1] or mapping[pair[1]]!=pair[0]:reject("not a two-pin permutation")
    current=snapshot(index,ref)
    if current["routed"]:reject("existing geometry requires separate native localized ECO reroute; legacy apply unsupported")
    proof=parse_pinned(proof_path,trusted_proof_sha256)
    for k in ("source_binding","identity","pins"):
        if proof.get(k)!=current[k]:reject("stale or inconsistent source "+k)
    source_kind=proof.get("provenance")
    if not isinstance(source_kind,dict):reject("missing reviewed evidence provenance")
    kind=source_kind.get("kind")
    if kind=="synthetic_fixture":
        if not allow_synthetic:reject("synthetic fixture evidence disabled")
    elif kind!="manufacturer_datasheet_reviewed":
        reject("unsupported evidence provenance")
    if not all(isinstance(source_kind.get(k),str) and source_kind[k].strip() for k in ("reviewer","reference","reviewed_location","document_sha256")) or not HEX.fullmatch(source_kind["document_sha256"]):
        reject("incomplete reviewer/document evidence")
    if not Path(evidence_doc).is_file() or sha(evidence_doc)!=source_kind["document_sha256"]:
        reject("evidence document digest mismatch")
    if proof.get("review_status")!="approved":reject("evidence not independently reviewed")
    # Trusted approval is intentionally a separate small exact object; it is
    # not part of the untrusted request and cannot be inferred from a tool name.
    expected_approval={"schema":APPROVAL,"source_sha256":canonical(current["source_binding"]),
        "identity_sha256":canonical(current["identity"]),"proof_sha256":trusted_proof_sha256,
        "target":ref,"allowed_pair":pair,"provenance_kind":kind}
    if trusted_approval!=expected_approval:reject("trusted authorization scope missing or inconsistent")
    pininfo=proof.get("pin_info")
    if not isinstance(pininfo,dict) or set(pininfo)!=set(current["pins"]):reject("pin evidence incomplete")
    selected=[]
    for pin in pair:
        net=current["pins"][pin]
        if not isinstance(net,str) or not net.strip() or POWER.search(net.strip()):
            reject("power, ground, NC or power-like/unknown named network on pin "+pin)
        row=pininfo[pin]
        if not isinstance(row,dict) or row.get("net")!=net or row.get("class") not in CLASSES:
            reject("unsupported/non-signal pin classification on "+pin)
        direction=row.get("direction")
        if direction not in DIRECTIONS or not all(isinstance(row.get(k),str) and row[k].strip() for k in ("function","voltage_domain","group")):
            reject("unverified pin function, direction, domain or group")
        selected.append(tuple(row[k] for k in ("direction","function","voltage_domain","group")))
    if selected[0]!=selected[1]:reject("different equivalence group/function/direction/voltage domain")
    allowed=proof.get("approved_pairs")
    if not isinstance(allowed,list) or any(not isinstance(a,list) or len(a)!=2 or not all(isinstance(b,str) for b in a) or a[0]>=a[1] for a in allowed):
        reject("malformed explicit equivalence pair list")
    if pair not in allowed:reject("actual pair not explicitly reviewed as equivalent")
    p=dict(plan(read(index),ref,mapping),version=2,design_files=current["source_binding"])
    if binding(index)!=current["source_binding"]:reject("source changed before qualification completed")
    return {"plan":p,"qualification":{"status":"qualified_only","source_sha256":canonical(current["source_binding"]),
        "identity_sha256":canonical(current["identity"]),"proof_sha256":trusted_proof_sha256,
        "approval_sha256":canonical(trusted_approval),"plan_sha256":canonical(p),
        "target":ref,"pair":pair,"fixture_only":kind=="synthetic_fixture",
        "not_native_verified":True,"not_manufacturing_approved":True}}

def check_files(index,proposal,credentials):
    from native import decode
    if not credentials or not all(credentials.get(k) for k in ("intent","proof","approval","document","digest")):
        reject("需独立审核的意图、等效证据、审批、依据文档和可信证据 SHA256")
    def load(k):
        return decode(Path(credentials[k]).read_text("utf-8-sig"))
    return verify_qualified_plan(index,load("intent"),proposal,credentials["proof"],
        trusted_proof_sha256=credentials["digest"].lower(),trusted_approval=load("approval"),
        evidence_doc=credentials["document"])

def verify_qualified_plan(index,request,proposal,proof_path,**trusted):
    result=qualified_plan(index,request,proof_path,**trusted)
    if result["plan"]!=proposal:reject("recomputed plan differs from qualified exact approved mapping")
    return result["qualification"]
