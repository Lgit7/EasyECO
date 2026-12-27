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


def route(doc,parts,nets,width,clearance):
    from shapely.geometry import box,LineString
    groups = bounds(doc,parts)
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
    for net in nets:
        if net in ("","NC") or len(groups[net])!=2:
            raise ValueError("requires two physical pads per named net")
        (_,a,b,_),(_,c,d,_) = groups[net]
        dx,dy=c-a,d-b
        s=min(abs(dx),abs(dy))
        u,v=math.copysign(s,dx),math.copysign(s,dy)
        obstacles=[box(px-r,py-r,px+r,py+r) for name,pins in groups.items() if name!=net for _,px,py,r in pins]
        for mid in [(a+u,b+v),(c-u,d-v)]:
            points=list(dict.fromkeys([(a,b),mid,(c,d)]))
            if len(points)<2:
                continue
            line=LineString(points)
            if (not area.contains(line) or any(line.distance(z)<clearance+width/2 for z in obstacles)
                    or any(line.distance(z)<clearance+width for z in tracks)):
                continue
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
            raise ValueError("blocked direct route: "+net)
    if not result:
        raise ValueError("no routes")

    doc.path.write_bytes(b"".join(doc.lines))
    return dict(length_mil=result)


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
