"""Read-only native PCB graphic inventory for the interactive preview.
No inferred component bodies. Actual footprint-local primitives are retained
with their source UUID/ID and instantiated in the board coordinate frame.
"""
import math
from collections import Counter
from native import decode
from region_preview import path_commands,number

SILK={3,4}
BODY={48,49}
GEOMETRY_TYPES={"LINE","ARC","POLY","FILL","STRING","ATTR","TEARDROP","PAD","VIA","COMPONENT","META"}
ORIGINS={f"{x}_{y}" for x in ("LEFT","CENTER","RIGHT") for y in ("BOTTOM","MIDDLE","TOP")}

def paths(o):
    p=o["path"]
    # Native slot records sometimes use one flat path instead of complex paths.
    if isinstance(p,list) and p and not isinstance(p[0],list):
        return [p]
    if not isinstance(p,list) or not p or not all(isinstance(x,list) and x for x in p):
        raise ValueError("missing shape")
    return p

def copper_layer(layer):
    return layer in (1,2) or isinstance(layer,int) and 15<=layer<=46

def text_meta(t,i,o,ref=None):
    if t=="ATTR":
        if not o.get("keyVisible") and not o.get("valueVisible"):
            return None
        # The editor emits key and value separately. Both visible -> key:value.
        text=(str(o["key"])+(": " if o.get("valueVisible") else "") if o.get("keyVisible") else "")+(str(o["value"]) if o.get("valueVisible") else "")
    else:
        text=o.get("text")
    if not isinstance(text,str) or not text:
        return None
    x,y=number(o.get("x")),number(o.get("y"))
    size=number(o.get("fontSize"))
    origin=o.get("origin")
    if size<=0 or origin not in ORIGINS or o.get("reverse"):
        raise ValueError("unsupported text origin/size/reverse")
    mirror=o.get("mirror",False)
    if mirror not in (False,True,0,1):
        raise ValueError("unsupported text mirror")
    return dict(kind="text",source_type=t,id=i,layer=o["layerId"],ref=ref,
                text=text,x=x,y=y,origin=origin,size=size,angle=number(o.get("angle",0)),
                mirror=bool(mirror),stroke_width=number(o.get("strokeWidth") or 0),
                font_family=o.get("fontFamily"),key=o.get("key"),font_status="系统字体近似字形")

def vector(t,i,o,local=False):
    z=o.get("layerId")
    if t in ("STRING","ATTR"):
        return text_meta(t,i,o)
    net=o.get("netName") if isinstance(o.get("netName"),str) else ""
    meta=dict(kind="vector",source_type=t,id=i,layer=z,net=net)
    if z in SILK:meta["category"]="silk"
    elif local and z in BODY:meta["category"]="body" if z==48 else "mark"
    elif local and z==13:meta["category"]="native_device_bound"
    elif t=="FILL" and z==12:meta["category"]="hole"
    elif copper_layer(z):meta["category"]="copper"
    else:raise ValueError("unsupported layer")
    if t=="LINE":
        a=[o["startX"],o["startY"],"L",o["endX"],o["endY"]]
        decoded=[path_commands(a,closed=False)];mode="stroke";width=number(o["width"])
    elif t=="ARC":
        if o.get("arcType")!="DOT":
            raise ValueError("only native DOT arc traced")
        a=[o["startX"],o["startY"],"ARC",o["angle"],o["endX"],o["endY"]]
        decoded=[path_commands(a,closed=False)];mode="stroke";width=number(o["width"])
    elif t=="POLY":
        if o.get("polyType")!="NORMAL":
            raise ValueError("not ordinary outline")
        decoded=[path_commands(o["path"],closed=False)];mode="stroke";width=number(o["width"])
    elif t=="FILL":
        if o.get("fillStyle")!="SOLID":
            raise ValueError("non-solid native fill")
        # FILL polygons are independent, not holes.
        decoded=[path_commands(p) for p in paths(o)];mode="solid";width=0
    elif t=="TEARDROP":
        decoded=[path_commands(o["path"])];mode="solid";width=0
    else:raise ValueError("unsupported primitive")
    if mode=="stroke" and width<=0:raise ValueError("nonpositive stroke")
    meta.update(paths=decoded,mode=mode,width=width)
    return meta

def dimensions(d):
    w,h=number(d["width"]),number(d["height"])
    if min(w,h)<=0:raise ValueError("invalid dimensions")
    return [w,h]

def shape(d):
    typ=d["padType"]
    if typ=="POLYGON":
        # Native polygon coordinates are already footprint local; no additional
        # center/angle offset (same convention as physical contact readback).
        return dict(type=typ,paths=[path_commands(d["path"])])
    if typ not in ("RECT","ELLIPSE","OVAL"):
        raise ValueError("unsupported pad shape "+str(typ))
    w,h=dimensions(d)
    radius=number(d.get("radius",0) or 0)
    if radius<0 or radius>min(w,h)/2 or (typ!="RECT" and radius!=0):
        raise ValueError("unsupported pad corner radius")
    return dict(type=typ,width=w,height=h,radius=radius)

def pad_meta(i,p,ref,part=None):
    z=p.get("layerId")
    physical=part.get("layerId") if part else None
    if physical not in (None,1,2) or z not in (1,2,12):
        raise ValueError("unsupported pad side")
    layer=(12 if z==12 else (3-z if physical==2 else z))
    known=False
    pin="" if p.get("num") is None else str(p["num"])
    if part is not None:
        known=pin in part["pins"] and isinstance(part["pins"].get(pin),str)
        net=part["pins"][pin] if known else ""
    else:
        net=p.get("netName") if isinstance(p.get("netName"),str) else ""
        known=bool(net)
    if p.get("specialPad"):
        raise ValueError("special per-layer pad shape not supported")
    d=dict(id=i,ref=ref or "",pin=pin,net=net,known=known,layer=layer,
        shape=shape(p["defaultPad"]),x=number(p["centerX"]),y=number(p["centerY"]),
        angle=number(p.get("padAngle",0)),plated=p.get("plated") in (True,1))
    hole=p.get("hole")
    if hole:
        htype=hole.get("holeType");w,h=number(hole["width"]),number(hole["height"])
        if w or h:
            if min(w,h)<=0 or htype not in ("ROUND","RECT","SLOT","ROUND_RECT"):
                raise ValueError("unsupported drill shape")
            if htype=="ROUND" and abs(w-h)>1e-6 or htype=="SLOT" and w<h:
                raise ValueError("invalid hole shape dimensions")
            radius=number(hole.get("cornerRadius",0) or 0)
            if htype=="ROUND_RECT" and not 0<=radius<=min(w,h)/2:
                raise ValueError("invalid drill corner radius")
            d["hole"]=dict(type=htype,width=w,height=h,radius=radius,
                dx=number(p.get("padOffsetX",0) or 0),dy=number(p.get("padOffsetY",0) or 0),
                relative_angle=number(p.get("relativeAngle",0) or 0))
    if part:
        d["instance"]=dict(x=part["x"],y=part["y"],angle=part["angle"] or 0,layer=physical)
    return d

def collect_visual(board,parts):
    """One source pass, retaining only the PCB and native footprint domains."""
    docs={};doc=None;dupes=set()
    def native_lines():
        with board.open(encoding="utf-8-sig") as source:
            yield from source
    for line in native_lines():
        if not line.strip() or "||" not in line:continue
        hs,raw=line.split("||",1);h=decode(hs);t=h["type"];i=h.get("id")
        raw=raw.strip().removesuffix("|")
        if t=="DOCHEAD":
            d=decode(raw);kind=d.get("docType")
            doc=("PCB","") if kind=="PCB" else ("FOOTPRINT",d.get("uuid")) if kind=="FOOTPRINT" else ("DEVICE",d.get("uuid")) if kind=="DEVICE" else None
            if doc:docs.setdefault(doc,{})
            continue
        if doc is None:continue
        # Unknown *local* primitives can still carry a physical layer ID.
        # Retain a live layer-13 record (also an id-less one) as an explicit
        # blocker; consume tombstones and layer moves before declaring a gap.
        # META/LAYER declarations identify a document/layer; they are not a shape.
        if doc[0]=="FOOTPRINT" and t not in GEOMETRY_TYPES:
            if t in ("LAYER","META"):continue
            table=docs[doc];key=(t,i if i is not None else "<unbound native ID>")
            if raw in ("",'""',"null","{}"):
                if i is not None:
                    table.pop(key,None);dupes.discard((doc,key))
                continue
            candidate=decode(raw)
            if not isinstance(candidate,dict) or candidate.get("layerId")!=13:
                if i is not None:
                    table.pop(key,None);dupes.discard((doc,key))
                continue
            if key in table:dupes.add((doc,key))
            table[key]=candidate
            continue
        if t not in GEOMETRY_TYPES:continue
        if not i:
            if doc[0]=="FOOTPRINT" and t!="META" and raw not in ("",'""',"null","{}"):
                candidate=decode(raw)
                if isinstance(candidate,dict) and candidate.get("layerId")==13:
                    docs[doc][("UNBOUND_"+t,"<unbound native ID>")]=candidate
            continue
        key=(t,i);table=docs[doc]
        if raw in ("",'""',"null","{}"):
            table.pop(key,None);dupes.discard((doc,key));continue
        o=decode(raw)
        if not isinstance(o,dict):continue
        if key in table:dupes.add((doc,key))
        table[key]=o
    boarddoc=docs.get(("PCB",""),{})
    refs={};devices={}
    for (t,i),o in boarddoc.items():
        if t=="ATTR" and o.get("key")=="Designator" and o.get("value") in parts:
            refs[o.get("parentId")]=o["value"]
        elif t=="ATTR" and o.get("key")=="Device" and isinstance(o.get("value"),str):
            devices[o.get("parentId")]=o["value"]
    device_bounds={};bound_errors={};footprints={};lib={};omitted=[];board_g=[];texts=[];vpads=[];vias=[]
    counts=Counter()
    def miss(domain,t,i,reason):
        omitted.append(dict(domain=domain,source_type=t,id=i,reason=str(reason)))
    for doc,table in docs.items():
        if doc[0]!="FOOTPRINT":continue
        uuid=doc[1]
        if not uuid:continue
        prim=[];lib[uuid]={};device_bounds[uuid]=[]
        for (t,i),o in table.items():
            z=o.get("layerId")
            if z==13 and t not in ("LINE","ARC","POLY","FILL","STRING","ATTR"):
                if t!="META":bound_errors.setdefault(uuid,[]).append(dict(source_type=t,id=i,reason="unsupported local layer-13 primitive; device extent unverified"))
                continue
            if t=="PAD":
                if (doc,(t,i)) not in dupes:lib[uuid][i]=o
                else:miss(uuid,t,i,"duplicate pad ID")
                continue
            if t not in ("LINE","ARC","POLY","FILL","STRING","ATTR"):continue
            if z==13:
                # Footprint-local documentation vectors can expand the native
                # DEVICE clearance envelope. Never reclassify them as board
                # copper, drawn silk, a placement restriction or a thermal model.
                # A shared unsupported native item is not silently discarded.
                if t in ("LINE","POLY","ARC","FILL"):
                    try:
                        if (doc,(t,i)) in dupes:raise ValueError("duplicate native device-bound primitive")
                        entry=vector(t,i,o,local=True)
                        # A native comparison attributed a documented NORMAL stroked
                        # circle to a DEVICE spacing failure. Other vectors are only
                        # conservative planning inputs, not certified assembly outlines.
                        canonical_circle=t=='POLY' and o.get('polyType')=='NORMAL' and isinstance(o.get('path'),list) and len(o['path'])==4 and o['path'][0]=='CIRCLE' and entry['mode']=='stroke'
                        entry['clearance_basis']='stroked_circle_reference_example' if canonical_circle else 'conservative_vector_estimate_unverified'
                        device_bounds[uuid].append(entry)
                    except (ValueError,KeyError,TypeError,AttributeError) as exc:
                        bound_errors.setdefault(uuid,[]).append(dict(source_type=t,id=i,reason=str(exc)))
                elif t=="STRING" or (t=="ATTR" and (o.get("keyVisible") or o.get("valueVisible"))):
                    bound_errors.setdefault(uuid,[]).append(dict(source_type=t,id=i,reason="native device text extents unknown"))
                continue
            if z not in SILK|BODY and not (t=="FILL" and z==12):continue
            try:
                if (doc,(t,i)) in dupes:raise ValueError("duplicate native primitive ID")
                # Library ATTR placeholders are not actual board designators.
                if t=="ATTR":continue
                v=vector(t,i,o,local=True)
                if v:prim.append(v);counts["library_"+v.get("category",v["kind"])]+=1
            except (ValueError,KeyError,TypeError,AttributeError) as exc:miss(uuid,t,i,exc)
        footprints[uuid]=prim
    for (t,i),o in boarddoc.items():
        z=o.get("layerId")
        try:
            if (("PCB",""),(t,i)) in dupes:raise ValueError("duplicate PCB primitive ID")
            if t in ("STRING","ATTR") and z in SILK:
                ref=refs.get(o.get("parentId")) if t=="ATTR" else None
                v=text_meta(t,i,o,ref)
                if v:texts.append(v);counts["board_text"]+=1
            elif (t in ("LINE","ARC","POLY","FILL") and z in SILK) or (t=="FILL" and z==12) or (t in ("ARC","TEARDROP") and copper_layer(z)):
                v=vector(t,i,o)
                board_g.append(v);counts["board_"+v["category"]]+=1
            elif t=="PAD":
                vpads.append(pad_meta(i,o,None));counts["board_pad"]+=1
            elif t=="VIA":
                if o.get("viaType","NORMAL")!="NORMAL" or o.get("startLayer") or o.get("endLayer"):
                    raise ValueError("unsupported blind/buried via")
                d=number(o["viaDiameter"]);h=number(o["holeDiameter"])
                if not 0<h<=d:raise ValueError("invalid via dimensions")
                vias.append(dict(id=i,x=number(o["centerX"]),y=number(o["centerY"]),diameter=d,hole=h,
                                 net=o.get("netName") or "",unused_layers=o.get("unusedInnerLayers",[])))
                counts["via"]+=1
        except (ValueError,KeyError,TypeError,AttributeError) as exc:miss("PCB",t,i,exc)
    missing=[];bindings={};device_fallback={}
    refs_to_ids={ref:i for i,ref in refs.items()}
    for ref,part in parts.items():
        uuid=part.get("footprint")
        if not uuid:
            # A legacy component may omit its Footprint ATTR. Only resolve an
            # exact saved DEVICE UUID -> DEVICE META.attributes.Footprint UUID;
            # never guess geometry using value, part number, or pad count.
            device=devices.get(refs_to_ids.get(ref))
            meta=docs.get(("DEVICE",device),{}).get(("META","META"),{})
            linked=meta.get("attributes",{}).get("Footprint")
            if isinstance(linked,str) and linked in lib and (("DEVICE",device),("META","META")) not in dupes:
                uuid=linked;device_fallback[ref]=dict(device=device,footprint=uuid)
        if not uuid or uuid not in lib:
            missing.append(ref);continue
        bindings[ref]=uuid
        for pid,o in lib[uuid].items():
            try:
                vpads.append(pad_meta(pid,o,ref,part));counts["component_pad"]+=1
            except (ValueError,KeyError,TypeError,AttributeError) as exc:miss(ref,"PAD",pid,exc)
    return dict(native_device_bounds=device_bounds,native_device_bound_errors=bound_errors,footprints=footprints,board_graphics=board_g,texts=texts,pads=vpads,vias=vias,
                omitted=omitted,missing_footprints=missing,footprint_bindings=bindings,device_fallback=device_fallback,counts=dict(counts),
                source_status="原生矢量预览：封装/丝印来源文件，文字为系统字体近似；非制造Gerber"),lib
