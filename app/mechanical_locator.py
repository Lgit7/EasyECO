"""Exact source identity for component-embedded circular non-plated locating holes.

Not an electrical terminal, drill proof, fabrication approval, or permission to
ignore a zero-pin component. CAM must independently bind the actual NON_PLATED
drill and copper clearance. A layout/run must preserve locked working geometry.
"""
from pathlib import Path
import hashlib,json,math
from collections import Counter,defaultdict

def need(ok,reason):
    if not ok: raise ValueError("mechanical locator: "+reason)

def number(v):
    return type(v) in (int,float) and math.isfinite(v)

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf8")).hexdigest()

def domain(path,kind,uuid):
    from native import decode
    active=False;docs=0;rows=[]
    with Path(path).open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():continue
            a,b=line.strip().split("||",1);head=decode(a);tag=head["type"]
            if not active and tag!="DOCHEAD":continue
            if tag!="DOCHEAD":need(b.endswith("|"),"truncated embedded source record")
            raw=b.removesuffix("|")
            if tag=="DOCHEAD":
                body=decode(raw)
                active=body.get("docType")==kind and body.get("uuid")==uuid
                if active:docs+=1
            elif active:
                obj=decode(raw) if raw else None
                rows.append((tag,head.get("id"),obj))
    need(docs==1,"missing/duplicate embedded "+kind)
    return rows

def checked_layers(rows,layers):
    from native import decode
    for lid,role in layers.items():
        hits=[]
        for tag,i,o in rows:
            if tag=="LAYER" and isinstance(i,str) and i.startswith("[") and decode(i)==["LAYER",lid]:hits.append(o)
        need(len(hits)==1 and isinstance(hits[0],dict) and hits[0].get("layerType")==role
             and hits[0].get("use") is True,"missing/ambiguous active layer declaration")

def footprint(rows):
    """One genuine pure mechanical footprint. No pads, vias, or copper atoms."""
    from legacy_pad_atoms import verify_atom,NONLOGICAL_LAYERS
    allowed_meta={"META","CANVAS","LAYER","LAYER_PHYS","ACTIVE_LAYER","PREFERENCE"}
    ids=Counter();holes=[];physical=[];layers={12:"MULTI"}
    for t,i,o in rows:
        need(isinstance(i,str) and bool(i) and isinstance(o,dict),"unbound/deleted embedded atom")
        ids[i]+=1
        if t in allowed_meta:continue
        if t=="ELE_PLACEHOLDER":
            need(set(o)=={"dataType","max"} and isinstance(o["dataType"],str)
                 and type(o["max"]) is int and o["max"]>=0,"unknown placeholder")
            continue
        if t=="ATTR":
            # Hidden title metadata only: no arbitrary copper text/graphics.
            need(o.get("key")=="Footprint" and o.get("parentId")=="" and o.get("layerId")==3
                 and o.get("keyVisible") is False and o.get("valueVisible") is False,"unsupported footprint attribute")
            continue
        if t=="FILL" and o.get("layerId")==12:
            need(set(o) in ({"groupId","layerId","locked","netName","width","fillStyle","path","zIndex","isBridgingCopper","networkList","refs"},
                {"partitionId","groupId","layerId","locked","netName","width","fillStyle","path","zIndex","isBridgingCopper","networkList","refs"}),"unknown locating-hole fields")
            p=o.get("path")
            need(o.get("groupId")==0 and type(o["groupId"]) is int and o.get("partitionId","")=="" and o.get("locked") is True
                 and o.get("netName")=="" and o.get("fillStyle")=="SOLID" and o.get("width")==.1
                 and number(o.get("zIndex")) and o.get("isBridgingCopper") is False
                 and o.get("networkList")==[] and o.get("refs")==[] and isinstance(p,list) and len(p)==1
                 and isinstance(p[0],list) and len(p[0])==4 and p[0][0]=="CIRCLE","not a locked isolated circular non-plated locator")
            _,x,y,r=p[0]
            need(all(number(v) for v in (x,y,r)) and 0<2*r*.0254<=25,"invalid locating-hole dimensions")
            holes.append((i,x,y,r))
        else:
            # All remaining actual geometry must be independently identified
            # as non-copper graphic, not a fake placeholder or electric pad.
            lid=verify_atom(t,o)
            layers[lid]=NONLOGICAL_LAYERS[lid]
        physical.append((t,i,o))
    need(all(n==1 for n in ids.values()) and len(holes)==1,"expected one uniquely identified mechanical hole")
    checked_layers(rows,layers)
    i,x,y,r=holes[0]
    return dict(atom_id=i,local_center_mil=[x,y],diameter_mil=2*r,
                footprint_geometry_sha256=digest(physical))

def symbol(rows,part):
    ids=Counter();parts=[];graphics=[]
    for t,i,o in rows:
        need(isinstance(i,str) and bool(i) and isinstance(o,dict),"unbound/deleted mechanical symbol record")
        ids[i]+=1
        if t=="PIN" or (t=="ATTR" and o.get("key") in ("Pin Number","Pin Name","Pin Type","NO_CONNECT")):
            raise ValueError("mechanical locator: symbol contains electrical pin or NC marker")
        if t=="PART":parts.append(i)
        elif t in ("LINE","POLY","CIRCLE","ARC","RECT","ELLIPSE"):
            need(o.get("partId")==part,"foreign symbol graphic part")
            graphics.append((t,i,o))
        elif t=="ELE_PLACEHOLDER":
            need(set(o)=={"dataType","max"} and isinstance(o["dataType"],str)
                 and type(o["max"]) is int and o["max"]>=0,"unknown symbol placeholder")
        else:
            need(t in {"META","CANVAS"},"unsupported mechanical symbol atom")
    need(all(n==1 for n in ids.values()) and parts==[part] and bool(graphics),"no exact visible pinless source symbol part")
    return digest(rows)

def locators(index_or_board):
    """Return strictly proven source identities for all zero-electrical-pin components.

    May read a privately archived comparison with unlocked COMPONENTs, but
    'locked' is explicit; layout and route may consume only locked instances.
    Invalid empty components fail closed. Nothing here proves native drill CAM.
    """
    from native import read,records
    from pcb_review import inspect_project
    p=Path(index_or_board)
    if p.suffix.lower()==".epcb2":
        opts=list(p.parent.parent.glob("*.eprj3"))
        need(len(opts)==1,"board has no unique project index")
        idx,_,board,pages=inspect_project(opts[0])
        need(board.resolve()==p.resolve(),"board/project identity mismatch")
    else:
        idx,_,board,pages=inspect_project(p)
    saved=read(board);parts=saved["parts"]
    empty={r for r,q in parts.items() if q.get("pins")=={}}
    if not empty:return {}
    from legacy_pad_atoms import verified_receipt
    need(not saved.get("unnumbered_pad_atoms") or verified_receipt(saved) is not None,
         "unverified unnumbered source marker")
    # The schematic resolver is a read-only parser; it does not call audit.
    from crosscheck import sheet
    from native import decode
    sch={};sch_uids=Counter()
    for page in pages:
        for ref,item in sheet(page):
            uid=(item.get("unit_identity") or {}).get("uid")
            if uid:sch_uids[uid]+=1
            if ref in empty:
                need(ref not in sch,"duplicate mechanical source designator")
                sch[ref]=(page,item)
    need(set(sch)==empty,"missing source symbol identity")
    rows=list(records(board,"PCB"));comps={};attrs=defaultdict(dict);ids={}
    for t,i,o in rows:
        if t=="COMPONENT" and o:
            need(i not in comps,"duplicate component")
            comps[i]=o
        elif t=="ATTR" and o and o.get("key") in {"Designator","Device","Footprint","Unique ID"}:
            a=attrs[o.get("parentId")];k=o["key"]
            need(k not in a,"ambiguous component identity attribute");a[k]=o.get("value")
    for cid,a in attrs.items():
        r=a.get("Designator")
        if r in empty:
            need(cid in comps and r not in ids,"unbound/duplicate mechanical designator")
            ids[r]=cid
    need(set(ids)==empty,"mechanical component inventory mismatch")
    used_uids=set();out={};footcache={};symcache={}
    pcb_uids=Counter()
    for cid,c in comps.items():
        # Explicitly malformed metadata cannot prove UID uniqueness. Omission
        # is legitimate for legacy instances with direct ATTR identity.
        embedded=c.get("attrs",{})
        need(isinstance(embedded,dict),"malformed embedded component attributes")
        keys=set()
        for table in (embedded,attrs[cid]):
            if "Unique ID" in table:
                value=table["Unique ID"]
                need(isinstance(value,str),"malformed component UID")
                if value:keys.add(value)
        pcb_uids.update(keys)
    checked_layers(rows,{12:"MULTI"})
    for ref in sorted(empty):
        part=parts[ref];cid=ids[ref];c=comps[cid];a=attrs[cid];page,schitem=sch[ref]
        embedded=c.get("attrs",{})
        # The optional official pinSwapInfo is a pin-class mapping; any
        # actual entry contradicts a wholly non-electrical component.
        need("pinSwapInfo" not in c or (type(c["pinSwapInfo"]) is dict and c["pinSwapInfo"]=={}),
             "mechanical component has invalid or nonempty pin swap info")
        # footprintPrimitives was introduced in 3.3 with documented default
        # true. An explicit false/invalid value contradicts the actual hole.
        need("footprintPrimitives" not in c or c["footprintPrimitives"] is True,
             "mechanical component does not carry actual footprint primitives")
        uid=embedded.get("Unique ID")
        direct=a.get("Unique ID")
        need("Unique ID" not in a or (isinstance(direct,str) and bool(direct)),"invalid direct UID")
        need("Unique ID" not in embedded or (isinstance(uid,str) and bool(uid)),"invalid embedded UID")
        need(not direct or not uid or uid==direct,"conflicting UID")
        uid=direct or uid
        f=part.get("footprint");dev=a.get("Device")
        identity=schitem.get("unit_identity") or {}
        need(all(isinstance(x,str) and x for x in (uid,f,dev,identity.get("symbol"),identity.get("part")))
             and uid not in used_uids and pcb_uids[uid]==sch_uids[uid]==1 and a.get("Footprint")==f and identity.get("uid")==uid
             and identity.get("footprint")==f and identity.get("device")==dev and schitem.get("footprint")==f
             and schitem.get("pins")=={} and schitem.get("no_connect")==[],"source/PCB empty mechanical UID, footprint or symbol mismatch")
        # Source claims must agree across nested component metadata, direct
        # attributes and independently read symbolic/footprint identity.
        expected={"Unique ID":uid,"Footprint":f,"Device":dev,
                  "Symbol":identity["symbol"],"Designator":ref}
        need(all(key not in embedded or (isinstance(embedded[key],str) and embedded[key]==value)
                 for key,value in expected.items()),"conflicting embedded mechanical identity")
        used_uids.add(uid)
        # No other net-map record may turn the circle into an electrical pin.
        for t,i,o in rows:
            if t not in ("PAD_NET","FOOTPRINT_NET") or not o:continue
            key=decode(i)
            if not isinstance(key,list) or len(key)<2 or key[1]!=cid:continue
            if t=="PAD_NET":
                need(len(key)==4 and key[2]=="" and o.get("padNet")=="" and key[3],
                     "numbered or named mechanical pin assignment")
            else:
                raise ValueError("mechanical locator: unexpected footprint network mapping")
        if f not in footcache:footcache[f]=footprint(domain(board,"FOOTPRINT",f))
        spec=footcache[f]
        sp=footprint(domain(page,"FOOTPRINT",f))
        need(spec==sp,"PCB/SCH embedded mechanical footprint differs")
        sy=identity["symbol"];partid=identity["part"]
        k=(sy,partid)
        if k not in symcache:symcache[k]=symbol(domain(board,"SYMBOL",sy),partid)
        ss=symbol(domain(page,"SYMBOL",sy),partid)
        need(ss==symcache[k],"PCB/SCH embedded mechanical symbol differs")
        need(c.get("layerId")==part.get("layerId")==1 and type(c.get("locked")) is bool
             and (type(c.get("groupId")) is int and c["groupId"]==0 or c.get("groupId","")=="")
             and c.get("angle")==part.get("angle") and number(part["angle"])
             and part["angle"] in (0,90,180,270) and all(number(part[k]) for k in ("x","y")),
             "unsupported mechanical orientation/instance")
        x,y=spec["local_center_mil"];ang=math.radians(part["angle"])
        center=[part["x"]+x*math.cos(ang)-y*math.sin(ang),part["y"]+x*math.sin(ang)+y*math.cos(ang)]
        out[ref]=dict(spec,ref=ref,component_id=cid,uid=uid,footprint=f,symbol=sy,
                      symbol_identity_sha256=ss,center_mil=center,locked=c["locked"])
    vals=list(out.values())
    need(all(math.dist(a["center_mil"],b["center_mil"])>(a["diameter_mil"]+b["diameter_mil"])/2
             for i,a in enumerate(vals) for b in vals[:i]),"overlapping mechanical holes")
    return out
