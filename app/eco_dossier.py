"""Read-only, fail-closed ECO evidence dossier. Never a release authorization."""
from pathlib import Path
from html import escape
from collections import Counter
import argparse, hashlib, json, re, sys, zipfile

APP=Path(__file__).resolve().parent
sys.dont_write_bytecode=True
sys.path.insert(0,str(APP))
from transaction import binding, manifest, unbind
from native import read, numbered_records, decode
from crosscheck import audit
from bom import inventory
from easyeco import plan, verify_semantic as verify
from edit import prepare
from native_drc import summarize

def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def hexbytes(b):return hashlib.sha256(b).hexdigest()
def load(p):return decode(p.read_text("utf-8-sig"))
def stable(p):
    p=Path(p).resolve(strict=True)
    if p.suffix.lower()!=".eprj3" or not p.is_file():raise ValueError("expected saved .eprj3")
    return p
def files_delta(a,b):
    return [{"file":k,"before":a.get(k),"after":b.get(k)} for k in sorted(a.keys()|b.keys()) if a.get(k)!=b.get(k)]
def loc(component):
    return {k:component[k] for k in ("x","y","angle","layerId") if k in component}
def val(x,keys):return {k:x.get(k) for k in keys if k in x}
def index_rows(idx):
    out={}
    for rel in binding(idx):
        path=idx.parent/rel
        suffix=path.suffix.lower()
        kind={".epcb2":"PCB",".esch2":"SCH_PAGE"}.get(suffix)
        if not kind:continue
        for line,tag,oid,obj in numbered_records(path,kind):
            key=(rel,tag,oid)
            if key in out:raise ValueError("duplicate record locator: "+str(key))
            out[key]={"line":line+1,"object":obj}
    return out
def useful_locator(rel,tag,oid,obj):
    fields={k:obj.get(k) for k in ("parentId","lineGroup","netName","padNet","x","y","centerX","centerY","layerId","startX","startY","endX","endY") if k in obj}
    if tag=="PAD_NET":
        try:
            a=decode(oid); fields.update(component_id=a[1],pin=str(a[2]))
        except (ValueError,TypeError,IndexError):pass
    return fields

def evidence_dir(path,idx,bound):
    """Prior receipts are inspected, never promoted into fresh trusted execution evidence."""
    if path is None:return {"status":"missing","reason":"未提供本版本原生或 CAM 证据","authorized":False}
    try:
        path=path.resolve(strict=True)
        receipt=load(path/"capture-receipt.json")
        drc=load(path/"native-drc.json")
        pcb=[v for k,v in bound.items() if Path(k).suffix.lower()==".epcb2"]
        if len(pcb)!=1 or receipt.get("design_files")!=bound or receipt.get("pcb_sha256")!=pcb[0] or drc.get("design_files")!=bound or drc.get("reopened_files")!=bound:
            return {"status":"stale_or_mismatch","reason":"保存版本/PCB/重新打开版本不一致","authorized":False}
        bundle={"native-drc.json":"drc_sha256","native-netlists.json":"netlists_sha256","native-component-pad-map.json":"pad_map_sha256","native-gerber.zip":"gerber_sha256"}
        actual={name:sha(path/name) for name in bundle}
        if any(actual[name]!=receipt.get(field) for name,field in bundle.items()):
            return {"status":"tampered_or_missing","reason":"原生文件或 Gerber SHA 不匹配","authorized":False}
        findings=summarize(drc)
        with zipfile.ZipFile(path/"native-gerber.zip") as z:
            if z.testzip() is not None:raise ValueError("Gerber CRC invalid")
            names=z.namelist()
        if sorted(names)!=sorted(receipt.get("gerber_members",[])):raise ValueError("Gerber archive member mismatch")
        ext={Path(n).suffix.upper() for n in names}
        complete={".GTL",".GBL",".GTS",".GBS",".GTO",".GBO"}<=ext and bool(ext&{".GKO",".GML"}) and any(n.lower().endswith(".drl") for n in names)
        return {"status":"bound_prior_untrusted","reason":"哈希绑定的历史材料，不能证明本次原生运行或独立签收",
                "reported_native":findings,"reported_flylines":drc.get("flylines"),"pad_map_errors":drc.get("pad_map_errors"),
                "gerber_archive_members":names,"expected_layer_files_present":complete,"hashes":actual,"authorized":False}
    except (OSError,KeyError,ValueError,TypeError,zipfile.BadZipFile,AttributeError) as e:
        return {"status":"invalid","reason":str(e),"authorized":False}

def build(base,after,proposal,old_native=None,new_native=None):
    base,after=stable(base),stable(after)
    if base.parent==after.parent:raise ValueError("before/after must be distinct projects")
    bb,ab=binding(base),binding(after)
    full_before,full_after=manifest(base.parent),manifest(after.parent)
    issues=[];scope_known=False;expected=dict(full_before);expected_rows={}
    try:
        if unbind(base,proposal,required=True)!=plan(read(base),proposal["target"],proposal["mapping"]):
            raise ValueError("plan does not match regenerated baseline")
        for d in prepare(base,proposal):
            rel=d.path.relative_to(base.parent).as_posix()
            raw=b"".join(d.changes.get(i,row) for i,row in enumerate(d.lines))
            expected[rel]=hexbytes(raw)
            for i,t,k,o in d.rows:
                if i in d.changes:
                    left,right=d.changes[i].split(b"||",1)
                    new=decode(right.rstrip(b"| \t\r\n").decode("utf8"))
                    expected_rows[(rel,t,k)]=(o,new,i+1)
        scope_known=True
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as e:
        issues.append("cannot regenerate exact supported edit: "+str(e))
    # All raw design bytes must equal the expected in-memory plan. Extra project
    # files are not silently waived; transaction report is explicitly metadata.
    metadata={}
    checked_after=dict(full_after)
    for k in set(full_after)-set(full_before):
        if re.fullmatch(r"easyeco-report(?:-\d+)?\.json",k):
            metadata[k]=checked_after.pop(k)
    fd=files_delta(full_before,checked_after)
    for row in fd:
        row["status"]="target_exact" if scope_known and row["after"]==expected.get(row["file"]) and row["before"]!=expected.get(row["file"]) else "unexpected"
    mismatches=files_delta(expected,checked_after) if scope_known else []
    if mismatches:issues.append("actual project bytes differ from exact regenerated change")
    if any(x["status"]=="unexpected" for x in fd):issues.append("unapproved file difference")
    rb,ra=index_rows(base),index_rows(after)
    rows=[]
    for k in sorted(rb.keys()|ra.keys()|expected_rows.keys()):
        b,a=rb.get(k),ra.get(k);old=b["object"] if b else None;new=a["object"] if a else None
        exp=expected_rows.get(k)
        if old==new and not exp:continue
        status="target_exact" if scope_known and exp and (old,new)==exp[:2] else ("missing_or_wrong_target" if exp else "unexpected")
        rows.append(dict(file=k[0],tag=k[1],id=k[2],line_before=b and b["line"],line_after=a and a["line"],status=status,before=old,after=new,
                         locator=useful_locator(*k,new if new is not None else old or {})))
    if any(x["status"]!="target_exact" for x in rows):issues.append("missing/different target or unapproved record")
    # Explicitly derive both project facts from actual saved data.
    ap,bp=read(base)["parts"],read(after)["parts"]
    sa,sb=audit(base),audit(after)
    ba,bc=inventory(base),inventory(after)
    target=proposal.get("target"); desired=proposal.get("approved",{})
    field_diffs=[]
    for mode,left,right in (("SCH",sa.get("schematic",{}),sb.get("schematic",{})),("PCB",ap,bp)):
        for ref in sorted(left.keys()|right.keys()):
            l=left.get(ref,{});r=right.get(ref,{})
            lp=l.get("pins",{});rp=r.get("pins",{})
            for pin in sorted(lp.keys()|rp.keys()|(desired.keys() if ref==target else set())):
                a=lp.get(pin);b=rp.get(pin);expect=desired.get(pin) if ref==target else a
                if a!=b or a!=expect:
                    permitted=scope_known and ref==target and pin in desired and a!=expect and b==expect
                    field_diffs.append(dict(document=mode,ref=ref,pin=pin,before=a,after=b,expected=expect,
                        status="target_exact" if permitted else "unexpected_or_missing",locator={"sheet":r.get("sheet") or l.get("sheet"),**loc(r if r else l)}))
            # Every other public semantic field is shown explicitly.
            for field in sorted((l.keys()|r.keys())-{"pins"}):
                if l.get(field)!=r.get(field):field_diffs.append(dict(document=mode,ref=ref,field=field,before=l.get(field),after=r.get(field),status="unexpected",locator=loc(r if r else l)))
    # Expand exact on-disk record locators into the relevant component or wire
    # coordinates. Units are deliberately native document units, not assumed mm.
    for row in rows:
        locdata=row["locator"]; key=row["file"]
        if row["tag"]=="PAD_NET" and locdata.get("component_id"):
            comp=(ra.get((key,"COMPONENT",locdata["component_id"])) or rb.get((key,"COMPONENT",locdata["component_id"])) or {}).get("object",{})
            locdata.update(loc(comp))
        elif row["tag"]=="ATTR" and (row.get("after") or row.get("before") or {}).get("key")=="NET":
            parent=locdata.get("parentId")
            locdata["wire_segments"]=[{"id":oid,**useful_locator(rel,tag,oid,r["object"])} for (rel,tag,oid),r in ra.items() if rel==key and tag=="LINE" and r["object"].get("lineGroup")==parent]
        locdata["coordinate_units"]="native document units; do not assume millimetres"
    bom_changes=[{"ref":ref,"before":ba.get(ref),"after":bc.get(ref)} for ref in sorted(ba.keys()|bc.keys()) if ba.get(ref)!=bc.get(ref)]
    if bom_changes:issues.append("unapproved BOM changes")
    if any(x["status"]!="target_exact" for x in field_diffs):issues.append("schematic or PCB semantic scope mismatch")
    offline={}
    try:
        offline=verify(base,after,proposal)
        if offline.get("passed") is not True:issues.extend(offline.get("errors",["offline verification failed"]))
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as e:issues.append("offline verify exception: "+str(e))
    if not sa.get("passed") or not sb.get("passed"):issues.append("baseline or candidate local audit incomplete")
    ev={"before":evidence_dir(old_native,base,bb),"after":evidence_dir(new_native,after,ab)}
    if manifest(base.parent)!=full_before or manifest(after.parent)!=full_after:issues.append("project changed while read; retry from stable copies")
    return {"schema":"easyeco-eco-dossier/1","status":"blocked" if issues else "offline_scope_matched_needs_native_review",
            "release_ready":False,"authorization":"none; report is evidence only, not approval or signature",
            "limitations":["scope limited to the frozen editor's unrouted named isolated pin-stub permutation","does not authenticate user approval, pin equivalence or report provenance","no official native session rerun, no independent manufacturing or visual signoff"],
            "target":target,"plan_design_binding":proposal.get("design_files"),"baseline_binding":bb,"candidate_binding":ab,
            "raw_file_diffs":fd,"expected_raw_file_mismatches":mismatches,"transaction_metadata_excluded":metadata,
            "record_redlines":rows,"semantic_redlines":field_diffs,"bom_redlines":bom_changes,
            "baseline_audit":{"summary":sa.get("summary"),"issues":sa.get("issues")},
            "candidate_audit":{"summary":sb.get("summary"),"issues":sb.get("issues")},
            "offline_verify":offline,"native_cam_prior_evidence":ev,"issues":list(dict.fromkeys(issues))}

def esc(v):
    if not isinstance(v,str):v=json.dumps(v,ensure_ascii=False,sort_keys=True)
    return escape(v)
def html(d):
    def grid(headers,rows):
        return "<div class='scroll'><table><thead><tr>"+"".join("<th>"+esc(x)+"</th>" for x in headers)+"</tr></thead><tbody>"+"".join("<tr>"+"".join("<td>"+esc(x)+"</td>" for x in row)+"</tr>" for row in rows)+"</tbody></table></div>"
    sections=[("版本绑定",grid(["文件","改版前 SHA256","改版后 SHA256"],[(k,d["baseline_binding"].get(k),d["candidate_binding"].get(k)) for k in sorted(d["baseline_binding"].keys()|d["candidate_binding"].keys())])),
          ("目标变更与受保护对象",grid(["文档","位号","脚号/字段","前","后","预期","状态","定位"],[(x["document"],x["ref"],x.get("pin",x.get("field")),x["before"],x["after"],x.get("expected"),x["status"],x["locator"]) for x in d["semantic_redlines"]])),
          ("实际原生记录红线",grid(["文件","类型","对象ID","前/后行号","状态","前","后","定位"],[(x["file"],x["tag"],x["id"],[x["line_before"],x["line_after"]],x["status"],x["before"],x["after"],x["locator"]) for x in d["record_redlines"]])),
          ("文件超范围检查",grid(["文件","前","后","状态"],[(x["file"],x["before"],x["after"],x["status"]) for x in d["raw_file_diffs"]])),
          ("BOM 红线",grid(["位号","前","后"],[(x["ref"],x["before"],x["after"]) for x in d["bom_redlines"]]) if d["bom_redlines"] else "无差异"),
          ("与计划预期不符的文件",grid(["文件","计划预期SHA","实际SHA"],[(x["file"],x["before"],x["after"]) for x in d["expected_raw_file_mismatches"]]) if d["expected_raw_file_mismatches"] else "无不符"),
          ("历史原生/CAM 材料",grid(["版本","状态","详细"],[(k,x["status"],x) for k,x in d["native_cam_prior_evidence"].items()])),
          ("离线检查及未验证项","<pre>"+esc({"issues":d["issues"],"limitations":d["limitations"],"offline":d["offline_verify"]})+"</pre>")]
    body="".join("<section id='s"+str(i)+"'><h2>"+esc(title)+"</h2>"+markup+"</section>" for i,(title,markup) in enumerate(sections))
    nav="".join("<a href='#s"+str(i)+"'>"+esc(title)+"</a> · " for i,(title,_) in enumerate(sections))
    status="阻塞：存在差异或证据不足" if d["status"]=="blocked" else "仅离线变更范围吻合，待原生及制造独立复核"
    return """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>EasyECO 改版证据</title><style>body{font:15px/1.65 system-ui,sans-serif;color:#172d37;background:#eef4f4;max-width:1320px;margin:auto;padding:24px}header{border-top:6px solid #08766f}h1,h2{line-height:1.3}.amber{background:#fff0ce;border:1px solid #cb9b50;padding:14px;border-radius:8px;color:#734811}section{background:white;margin:18px 0;padding:16px;border-radius:12px}.scroll{overflow:auto}table{width:100%;border-collapse:collapse}th,td{vertical-align:top;padding:8px;border-bottom:1px solid #dbe5e8;overflow-wrap:anywhere;text-align:left}th{background:#e2eeed}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><body><header><h1>改版证据 / """+esc(d["target"])+"""</h1><p class='amber'>"""+esc(status)+"""。禁止将此报告当作制造签收。</p><nav>"""+nav+"</nav></header>"+body+"</body></html>"

def main():
    p=argparse.ArgumentParser()
    p.add_argument("before",type=Path);p.add_argument("after",type=Path);p.add_argument("proposal",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--before-native",type=Path);p.add_argument("--after-native",type=Path)
    a=p.parse_args()
    out=a.output.resolve()
    from output_paths import allowed_destination
    if out.exists() or any(not allowed_destination(x.resolve().parent,out) for x in (a.before,a.after)):raise ValueError("output must be a new, separate directory")
    d=build(a.before,a.after,load(a.proposal),a.before_native,a.after_native)
    out.mkdir()
    (out/"dossier.json").write_text(json.dumps(d,ensure_ascii=False,sort_keys=True,indent=2),"utf8")
    (out/"dossier.html").write_text(html(d),"utf8")
    print(json.dumps({"status":d["status"],"release_ready":False,"issues":d["issues"]},ensure_ascii=False))
    return int(d["status"]=="blocked")
if __name__=="__main__":sys.exit(main())
