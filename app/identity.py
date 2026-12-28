"""Repair only fields that link an existing PCB component to its schematic."""
import json
from native import decode, read
from crosscheck import endpoint, library
from edit import Document
from local_design import replace


def align(board, exports):
    parts = read(board)["parts"]
    doc = Document(board, "PCB")
    pcb = {}
    for item in decode(exports["layout"])["components"].values():
        p = item["props"]
        ref = p["Designator"]
        if ref in pcb:
            raise ValueError(f"ambiguous binding: {ref} · PCB 导出中位号重复")
        pcb[ref] = p
    changes = {}
    channels = {}
    source = decode(exports["source"])["components"]
    refs = {}
    for key, item in source.items():
        props = item["props"]
        ref = props["Designator"]
        if ref in refs:
            raise ValueError(f"ambiguous binding: {ref} · 原理图位号重复（{refs[ref]}、{key}）")
        refs[ref] = key
        channel = props.get("Channel ID")
        if not channel:
            raise ValueError(f"ambiguous binding: {ref} · 原理图缺少 Channel ID")
        if channel in channels:
            raise ValueError(f"duplicate channel ID {channel}: {channels[channel]}、{ref}")
        channels[channel] = ref
        if ref not in parts or ref not in pcb:
            raise ValueError(f"ambiguous binding: {ref} · PCB 或其导出缺少对应位号")
        if not props.get("Footprint") or props["Footprint"] != parts[ref]["footprint"]:
            raise ValueError(f"ambiguous binding: {ref} · 封装冲突（原理图 {props.get('Footprint')}，PCB {parts[ref]['footprint']}）")
    for key, item in source.items():
        props = item["props"]
        ref = props["Designator"]
        cid, obj = doc.target(ref)
        n, = [n for n,t,i,_ in doc.rows if t=="COMPONENT" and i==cid]
        old = obj["attrs"]
        attrs = dict(old)
        attrs.update({"Unique ID":key, "Channel ID":props["Channel ID"]})
        dev = decode(attrs["DeviceName"])
        if dev["uuid"] != props["Device"]:
            dev.update(uuid=props["Device"], source="")
            attrs["DeviceName"] = json.dumps(dev, ensure_ascii=False, separators=(",",":"))
        name = props.get("Name")
        if name and not name.startswith("=") and name != pcb[ref].get("Name"):
            attrs["Name"] = name
        changes[ref] = sorted(k for k in attrs if attrs[k]!=old.get(k))
        if changes[ref]:
            replace(doc,n,dict(obj,attrs=attrs))
    if changes.keys()!=parts.keys():
        raise ValueError("component coverage mismatch")
    if doc.changes:
        doc.save()
    if read(board)["parts"]!=parts:
        raise ValueError("unexpected pad or placement change")
    return {k:v for k,v in changes.items() if v}


def isolate(page, requested):
    """Only explicit, isolated single-pin NC stubs may become NO_CONNECT attributes."""
    doc = Document(page,"SCH_PAGE")
    attrs = {(o["parentId"],o["key"]):o["value"] for _,t,_,o in doc.rows if t=="ATTR" and o.get("key")}
    groups = {pid for (pid,k),v in attrs.items() if k=="NET" and v=="NC"}
    if not groups:
        return set()
    symbols = library(page)
    contacts = []
    for _,t,cid,c in doc.rows:
        if t!="COMPONENT" or not c:
            continue
        pins, numbers = symbols[attrs[cid,"Symbol"]]
        for pi,p in pins.items():
            point = endpoint(c,p,read_mirror=True)
            if point is None:
                raise ValueError("unsupported pin orientation")
            contacts.append((point, cid+"-"+pi, str(attrs.get((cid,"Designator")))+"."+str(numbers[pi])))
    lines = [o for _,t,_,o in doc.rows if t=="LINE" and o.get("lineGroup")]
    changed = set()
    for group in groups:
        seg, = [o for o in lines if o["lineGroup"]==group]
        a,b,c,d = [seg[k] for k in ("startX","startY","endX","endY")]
        if (a!=c and b!=d) or (a,b)==(c,d):
            raise ValueError("not a single NC stub")
        def on(x,y):
            return min(a,c)<=x<=max(a,c) and min(b,d)<=y<=max(b,d)
        ((x,y),parent,ref), = [row for row in contacts if on(*row[0])]
        if ref not in requested:
            continue
        if sum(on(*p) for p,_,_ in contacts)!=1 or (x,y) not in ((a,b),(c,d)):
            raise ValueError("shared NC stub")
        for o in lines:
            if o is seg:
                continue
            u,v,w,h = [o[k] for k in ("startX","startY","endX","endY")]
            if (max(min(a,c),min(u,w))<=min(max(a,c),max(u,w)) and
                    max(min(b,d),min(v,h))<=min(max(b,d),max(v,h))):
                raise ValueError("NC intersects another wire")
        for n,t,i,o in doc.rows:
            if (t=="WIRE" and i==group) or (t=="LINE" and o is seg) or (t=="ATTR" and o.get("parentId")==group):
                if o.get("locked"):
                    raise ValueError("locked NC")
                if t=="ATTR" and o.get("key")=="NET":
                    replace(doc,n,dict(o,parentId=parent,key="NO_CONNECT",value="yes",x=x,y=y,
                                       keyVisible=False,valueVisible=True,align="LEFT_BOTTOM",rotation=0))
                else:
                    doc.changes[n]=b""
        changed.add(ref)
    if changed:
        doc.save()
    return changed



def embed_devices(board):
    """Preserve existing library records and add referenced schematic devices only."""
    from native import records
    def sections(path):
        key = None
        chunks = []
        for line in path.read_bytes().splitlines(keepends=True):
            if line.strip():
                head, body = line.split(b"||",1)
                if decode(head.decode("utf-8-sig"))["type"]=="DOCHEAD":
                    if key:
                        yield key, b"".join(chunks)
                        chunks=[]
                    obj=decode(body.strip().rstrip(b"|").decode())
                    key=obj["docType"],obj["uuid"]
            chunks.append(line)
        if key:
            yield key,b"".join(chunks)

    source = list(sections(board))
    have = {key for key,_ in source}
    needed = {("DEVICE",decode(o["attrs"]["DeviceName"])["uuid"])
              for t,i,o in records(board,"PCB") if t=="COMPONENT" and o}
    missing = needed-have
    if not missing:
        return 0
    additions = {}
    for page in sorted((board.parent.parent/"sch").rglob("*.esch2")):
        for key,chunk in sections(page):
            if key in missing:
                additions.setdefault(key,chunk.rstrip()+b"\n")
    if additions.keys()!=missing:
        raise ValueError("missing referenced schematic library")
    data = b"".join(chunk for key,chunk in source if key[0]!="PCB")
    data += b"".join(additions.values())
    data += b"".join(chunk for key,chunk in source if key[0]=="PCB")
    board.write_bytes(data)
    return len(additions)
