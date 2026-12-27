"""Bounded local layout, direct routing and width ECO for EasyEDA Pro."""
from collections import defaultdict
from itertools import permutations
import json
import math
from pathlib import Path
import uuid

from edit import Document, geometry
from native import decode, read


def pads(path):
    library = {}
    current = None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        head, raw = line.split("||",1)
        h = decode(head)
        if h["type"]=="DOCHEAD":
            item = decode(raw.rstrip("|"))
            current = item["uuid"] if item["docType"]=="FOOTPRINT" else None
        elif current and h["type"]=="PAD" and raw.rstrip("|"):
            library.setdefault(current,{})[h["id"]] = decode(raw.rstrip("|"))
    return library


def bounds(doc, parts):
    library = pads(doc.path)
    groups = defaultdict(list)
    for ref, part in parts.items():
        if part["layerId"]!=1 or part["angle"]!=0:
            raise ValueError("only unrotated top placement supported")
        for pad in library[part["footprint"]].values():
            num = str(pad["num"])
            shape = pad["defaultPad"]
            # Circumscribed square also covers rotated rectangular pads.
            radius = math.hypot(shape["width"],shape["height"])/2
            x = part["x"]+pad["centerX"]
            y = part["y"]+pad["centerY"]
            groups[part["pins"].get(num,"")].append((ref,x,y,radius))
    return groups


def place(doc, parts, refs):
    if not 3<=len(refs)<=6 or len(set(refs))!=len(refs):
        raise ValueError("select three to six distinct passives")
    if any(not r.startswith(("R","C")) for r in refs) or len({parts[r]["footprint"] for r in refs})!=1:
        raise ValueError("select interchangeable placement sites of one footprint")
    groups = bounds(doc,parts)
    sites = [(parts[r]["x"],parts[r]["y"]) for r in refs]
    def offset(order):
        return {r:(x-u,y-v) for r,(x,y),(u,v) in zip(refs,order,sites)}
    def score(order):
        delta = offset(order)
        total = 0
        for net, pins in groups.items():
            if not net or net=="NC" or not any(r in delta for r,*_ in pins):
                continue
            xs,ys = zip(*[(x+delta.get(r,(0,0))[0],y+delta.get(r,(0,0))[1]) for r,x,y,_ in pins])
            total += max(xs)-min(xs)+max(ys)-min(ys)
        return round(total,5)
    best = min(permutations(sites),key=score)
    if score(best)>=score(sites):
        raise ValueError("no bounding-box wirelength improvement")
    for ref,(dx,dy) in offset(best).items():
        cid,_ = doc.target(ref)
        if not (dx or dy):
            continue
        for n,t,i,o in doc.rows:
            if (t=="COMPONENT" and i==cid) or (t=="ATTR" and o.get("parentId")==cid):
                if o.get("locked"):
                    raise ValueError("locked placement")
                if o.get("x") is not None and o.get("y") is not None:
                    replace(doc,n,dict(o,x=o["x"]+dx,y=o["y"]+dy))
    return dict(before_mil=score(sites),after_mil=score(best),candidates=math.factorial(len(refs)),moves=offset(best))


def replace(doc,n,obj):
    raw = doc.lines[n]
    header = raw.split(b"||",1)[0]
    doc.changes[n] = header+b"||"+json.dumps(obj,separators=(",",":"),ensure_ascii=False).encode()+b"|\n"


def paths(start, end, step):
    """Shortest octilinear alternatives followed by bounded parallel detours."""
    a,b=start
    c,d=end
    if start==end:
        return
    if abs(d-b)>abs(c-a):
        for path in paths((b,a),(d,c),step):
            yield [(y,x) for x,y in path]
        return
    sign=1 if c>a else -1
    span=abs(c-a)
    def offsets(length):
        yield 0
        if length>1e-6:
            yield length
            count=min(64,math.ceil(length/step))
            for i in range(1,count):
                yield length*i/count
    delta=abs(d-b)
    for x in offsets(span-delta if delta else 0):
        yield list(dict.fromkeys([start,(a+sign*x,b),(a+sign*(x+delta),d),end]))
    if delta>0:
        for x in offsets(delta):
            y=b+math.copysign(x,d-b)
            yield list(dict.fromkeys([start,(a+sign*x,y),(c-sign*(delta-x),y),end]))
    for i in range(1,17):
        gap=step*i
        if delta+2*gap+step>span:
            break
        for y in (max(b,d)+gap,min(b,d)-gap):
            yield [start,(a+sign*abs(y-b),y),(c-sign*abs(y-d),y),end]


def route(doc,parts,nets,width,clearance):
    from shapely.geometry import box,LineString
    from shapely.strtree import STRtree
    groups = bounds(doc,parts)
    shapes=[]
    names=[]
    library=pads(doc.path)
    for ref,part in parts.items():
        for pad in library[part["footprint"]].values():
            shape=pad["defaultPad"]
            if (pad.get("specialPad") or pad.get("padOffsetX") or pad.get("padOffsetY")
                    or pad["padAngle"]%180 or shape["padType"] not in ("RECT","ELLIPSE")):
                raise ValueError("unsupported pad geometry")
            x=part["x"]+pad["centerX"]
            y=part["y"]+pad["centerY"]
            w,h=shape["width"]/2,shape["height"]/2
            shapes.append(box(x-w,y-h,x+w,y+h))
            names.append(part["pins"].get(str(pad["num"]),""))
    tree=STRtree(shapes)
    outline, = [o["path"] for _,t,i,o in doc.rows if t=="POLY" and o.get("polyType")=="BOARD_OUTLINE"]
    if outline[0]!="R" or any(outline[5:]):
        raise ValueError("rectangular board required")
    _,x,y,w,h,*_ = outline
    area = box(x,y-h,x+w,y).buffer(-clearance-width/2)
    ticket = max(decode(l.split(b"||",1)[0].decode("utf-8-sig")).get("ticket",0) for l in doc.lines if l.strip())
    if not doc.lines[-1].endswith(b"\n"):
        doc.lines[-1] += b"\n"
    tracks = []
    result = {}
    strategies = {}
    for net in nets:
        if net in ("","NC") or len(groups[net])!=2:
            raise ValueError("requires two physical pads per named net")
        (_,a,b,_),(_,c,d,_) = groups[net]
        margin=clearance+width/2
        def candidates():
            from grid_route import search
            for path in paths((a,b),(c,d),clearance+width):
                yield "direct",path
            obstacles=[shape for name,shape in zip(names,shapes) if name!=net]
            for step in (12,6):
                for path in search((a,b),(c,d),step,area,obstacles,tracks,margin,
                                   clearance+width,paths):
                    yield f"grid-{step}",path
        for strategy, points in candidates():
            line=LineString(points)
            if not area.contains(line) or not line.is_simple:
                continue
            nearby=tree.query(line,predicate="dwithin",distance=margin)
            if any(names[i]!=net for i in nearby) or any(line.distance(z)<clearance+width for z in tracks):
                continue
            if any(math.dist(p,q)<1e-5 for p,q in zip(points,points[1:])):
                continue
            strategies[net]=strategy
            tracks.append(line)
            result[net]=round(line.length,4)
            for (x1,y1),(x2,y2) in zip(points,points[1:]):
                ticket+=1
                head=dict(type="LINE",ticket=ticket,id=uuid.uuid4().hex[:16])
                obj=dict(partitionId="",groupId=0,netName=net,layerId=1,startX=x1,startY=y1,
                         endX=x2,endY=y2,width=width,locked=False,zIndex=-1)
                doc.lines.append((json.dumps(head)+"||"+json.dumps(obj)+"|\n").encode())
            break
        else:
            raise ValueError("no clear bounded path: "+net)
    if not result:
        raise ValueError("no routes")

    doc.path.write_bytes(b"".join(doc.lines))
    return dict(length_mil=result,strategies=strategies)


def edit_board(board,mode,targets,width=6,clearance=6):
    if not targets or len(set(targets))!=len(targets) or not all(math.isfinite(x) and x>0 for x in (width,clearance)):
        raise ValueError("invalid target or geometry")
    doc=Document(board,"PCB")
    parts=read(board)["parts"]
    if mode=="width":
        if len(targets)!=1 or not targets[0]:
            raise ValueError("select one routed net")
        refs={k for _,t,i,o in doc.rows if t=="TEARDROP" for k in o.get("refs",[])}
        for n,t,i,o in doc.rows:
            if t=="LINE" and o.get("netName")==targets[0] and o["width"]!=width:
                if i in refs or o.get("locked"):
                    raise ValueError("locked or teardrop-referenced line")
                doc.replace(n,o,"width",o["width"],width)
        result=dict(segments=len(doc.changes),width_mil=width)
    else:
        if any(geometry(t,o) for _,t,i,o in doc.rows):
            raise ValueError("layout and direct routing require an unrouted board")
        if mode=="route":
            return route(doc,parts,targets,width,clearance)
        if mode!="place":
            raise ValueError("unsupported mode")
        result=place(doc,parts,targets)
    doc.save()
    return result
