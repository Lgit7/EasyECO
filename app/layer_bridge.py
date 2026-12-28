"""Bounded outer-layer bridge using a same-net through via template."""
import math
import json
import uuid
from collections import Counter
from edit import Document, bounds, one
from native import decode
from local_design import replace


def pad_obstacles(doc):
    from native import read
    from local_design import pads
    from shapely.geometry import box
    from shapely.affinity import rotate
    if not any(t=="COMPONENT" and o for _,t,i,o in doc.rows):
        return []
    library=pads(doc.path)
    result=[]
    for part in read(doc.path)["parts"].values():
        if part["layerId"]!=1 or part["footprint"] not in library:
            raise ValueError("unsupported placement or missing footprint")
        for pad in library[part["footprint"]].values():
            shape=pad["defaultPad"]
            if pad.get("specialPad") or shape["padType"] not in ("OVAL","ELLIPSE","RECT"):
                raise ValueError("unsupported pad geometry")
            # Enclose rounded ends and pad offsets conservatively.
            extra=math.hypot(pad.get("padOffsetX",0),pad.get("padOffsetY",0))
            w,h=shape["width"]/2+extra,shape["height"]/2+extra
            x,y=part["x"]+pad["centerX"],part["y"]+pad["centerY"]
            rect=rotate(box(x-w,y-h,x+w,y+h),pad["padAngle"],origin=(x,y))
            rect=rotate(rect,part["angle"],origin=(part["x"],part["y"]))
            result.append((rect,0,1 if pad["layerId"]==1 and not pad.get("hole") else None))
    return result


def plan(doc,net,segment,clearance):
    from shapely.geometry import LineString,Point
    n,line=one(((n,o) for n,t,i,o in doc.rows if t=="LINE" and i==segment and o),"trace")
    layer=line["layerId"]
    if (not net or line["netName"]!=net or layer not in (1,2) or line.get("locked")
            or line.get("groupId") or not math.isfinite(clearance) or clearance<=0):
        raise ValueError("invalid outer trace or clearance")
    if any(segment in o.get("refs",[]) for _,_,_,o in doc.rows):
        raise ValueError("referenced trace")
    layers={o["layerId"] for _,t,i,o in doc.rows if t=="LAYER" and o.get("use") and not o.get("locked")}
    if not {1,2}<=layers:
        raise ValueError("both outer layers must be enabled and editable")
    vias=[o for _,t,i,o in doc.rows if t=="VIA" and o.get("netName")==net
          and o.get("viaType")=="NORMAL" and not any(o.get(k) for k in
          ("groupId","partitionId","locked","unusedInnerLayers","startLayer","endLayer"))]
    if not vias or len({(v["viaDiameter"],v["holeDiameter"]) for v in vias})!=1:
        raise ValueError("requires unambiguous same-net through via dimensions")
    via=vias[0]
    diameter=via["viaDiameter"]
    if not 0<via["holeDiameter"]<diameter or not 0<line["width"]<diameter:
        raise ValueError("unsupported via geometry")
    a,b=bounds(line)
    old=LineString([a,b])
    length=old.length
    pitch=diameter+clearance
    if length<3*pitch or (a[0]!=b[0] and a[1]!=b[1]):
        raise ValueError("requires long axial trace")
    if not hasattr(doc,"bridge_pads"):
        doc.bridge_pads=pad_obstacles(doc)
    obstacles=list(doc.bridge_pads)
    for _,t,i,o in doc.rows:
        if not o or i==segment:
            continue
        if t=="LINE":
            shape,width,z=LineString(bounds(o)),o["width"],o["layerId"]
        elif t=="VIA":
            shape,width,z=Point(o["centerX"],o["centerY"]),o["viaDiameter"],None
        else:
            continue
        if z in (None,layer) and o.get("netName")==net:
            hit=old.intersection(shape)
            if not hit.is_empty and not (hit.equals(Point(a)) or hit.equals(Point(b))):
                raise ValueError("interior connection")
        obstacles.append((shape,width/2,z))
    def margin(shape,radius,allowed):
        return min((shape.distance(s)-radius-r for s,r,z in obstacles if allowed(z)),default=math.inf)
    options=[]
    for step in (range(13) if length>3*pitch else (0,)):
        span=pitch+(length-3*pitch)*step/12
        p,q=[old.interpolate((length+sign*span)/2) for sign in (-1,1)]
        gap=min(margin(p,diameter/2,lambda z:True),margin(q,diameter/2,lambda z:True),
                margin(LineString([p,q]),line["width"]/2,lambda z:z in (None,3-layer)))
        if gap>=clearance-1e-7:
            options.append((gap,-span,p,q))
    if not options:
        raise ValueError("no clear through via pair")
    gap,_,p,q=max(options,key=lambda x:x[:2])
    pts=[a,p.coords[0],q.coords[0],b]
    lines=[dict(line,startX=x,startY=y,endX=xx,endY=yy,layerId=z)
           for (x,y),(xx,yy),z in zip(pts,pts[1:],[layer,3-layer,layer])]
    holes=[dict(via,centerX=x,centerY=y) for x,y in pts[1:3]]
    return n,dict(net=net,segment=segment,lines=lines,vias=holes,
                  gap_mil=round(gap,5),feasible=len(options))


def bridge(board,net,segment,clearance):
    doc=Document(board,"PCB")
    n,edits=plan(doc,net,segment,clearance)
    ticket=max(decode(l.split(b"||",1)[0].decode("utf-8-sig")).get("ticket",0)
               for l in doc.lines if l.strip())
    replace(doc,n,edits["lines"][0])
    for tag,items in (("LINE",edits["lines"][1:]),("VIA",edits["vias"])):
        for obj in items:
            ticket+=1
            head=dict(type=tag,ticket=ticket,id=uuid.uuid4().hex[:16])
            doc.changes[n]+=(json.dumps(head)+"||"+json.dumps(obj)+"|\n").encode()
    doc.save()
    return edits


def verify(source,candidate,edits):
    def stack(path):
        return {i:o for _,t,i,o in Document(path,"PCB").rows if t=="LAYER_PHYS" and o}
    if stack(source)!=stack(candidate):
        raise ValueError("stack changed after repour")
    def copper(path,skip=None):
        return Counter((t,tuple(sorted((k,repr(v) if isinstance(v,list) else v) for k,v in o.items())))
                       for _,t,i,o in Document(path,"PCB").rows
                       if t in ("LINE","VIA","TEARDROP") and o and not (t=="LINE" and skip and i==skip))
    expected=copper(source,edits["segment"])
    for tag,items in (("LINE",edits["lines"]),("VIA",edits["vias"])):
        for obj in items:
            expected[tag,tuple(sorted((k,repr(v) if isinstance(v,list) else v) for k,v in obj.items()))]+=1
    if expected!=copper(candidate):
        raise ValueError("unexpected bridge copper after repour")


def electrical(board,edits,plating_um=None):
    phys=sorted((o["zIndex"],decode(i)[1],o["thickness"]) for _,t,i,o in
                Document(board,"PCB").rows if t=="LAYER_PHYS" and o and 1000<=o["zIndex"]<=9000)
    if (len(phys)<3 or len({z for z,_,_ in phys})!=len(phys) or phys[0][1]!=1 or phys[-1][1]!=2
            or any(not math.isfinite(h) or h<=0 for _,_,h in phys)):
        raise ValueError("incomplete stack thickness")
    span=(sum(h for _,_,h in phys)-(phys[0][2]+phys[-1][2])/2)*0.0254
    report=dict(estimated=True,added_vertical_mm=2*span,via_count_delta=2,
                impedance_checked=False,return_path_checked=False,dc_delta_mohm=None)
    if plating_um is not None:
        if not math.isfinite(plating_um) or plating_um<=0:
            raise ValueError("positive barrel plating required")
        # Uniform copper at 20 C. Hole treated as finished bore. Ignore pads and spreading.
        via=edits["vias"][0]
        t=plating_um/1000
        bore=via["holeDiameter"]*0.0254
        if bore+2*t>=via["viaDiameter"]*0.0254:
            raise ValueError("invalid barrel thickness")
        area=math.pi*t*(bore+t)
        mid=edits["lines"][1]
        copper={z:h for _,z,h in phys}
        change=math.dist(*bounds(mid))/mid["width"]*(1/copper[mid["layerId"]]-1/copper[3-mid["layerId"]])/0.0254
        report.update(plating_um_assumed=plating_um,copper_resistivity_ohm_m=1.724e-8,
                      temperature_c=20,dc_delta_mohm=0.01724*(2*span/area+change))
    return report


def budgets(report,max_added_mm=None,max_delta_mohm=None):
    checks={}
    for key,limit in (("added_vertical_mm",max_added_mm),("dc_delta_mohm",max_delta_mohm)):
        if limit is None:
            continue
        if not math.isfinite(limit) or limit<0 or report[key] is None:
            raise ValueError("invalid limit or missing model input: "+key)
        if not math.isfinite(report[key]) or report[key]>limit:
            raise ValueError("bridge budget exceeded: "+key)
        checks[key]=limit
    report["limits_passed"]=checks


def screen(board,nets,clearance,plating_um=None,max_added_mm=None,max_delta_mohm=None):
    doc=Document(board,"PCB")
    options,blocked=[],[]
    for _,t,i,o in doc.rows:
        if t!="LINE" or not o or (nets and o["netName"] not in nets):
            continue
        try:
            _,candidate=plan(doc,o["netName"],i,clearance)
            report=electrical(board,candidate,plating_um)
            budgets(report,max_added_mm,max_delta_mohm)
        except ValueError as exc:
            blocked.append(dict(segment=i,net=o["netName"],reason=str(exc)))
        else:
            options.append(dict(candidate,electrical=report))
    return dict(native_checked=False,available=len(options),rejected=len(blocked),
                options=options,blocked=blocked)
