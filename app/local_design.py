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
    doc.prepare_append()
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


def edit_board(board,mode,targets,width=6,clearance=6,*,preview_bindings=None):
    if not targets or len(set(targets))!=len(targets) or not all(math.isfinite(x) and x>0 for x in (width,clearance)):
        raise ValueError("invalid target or geometry")
    doc=Document(board,"PCB")
    parts=read(board)["parts"]
    if preview_bindings:
        for ref,uuid in preview_bindings.items():
            if not parts[ref]["footprint"]:parts[ref]["footprint"]=uuid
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

def plan_detour(doc, net, segment, offset, clearance, auto_side=False, *, ranked=False):
    """Replace the middle of an axial trace with a signed parallel detour."""
    from shapely.geometry import LineString, Point
    from edit import bounds as endpoints, one
    n, line = one(((n,o) for n,t,i,o in doc.rows if t=="LINE" and i==segment and o), "trace")
    if not net or line.get("netName") != net or line.get("locked") or line.get("groupId"):
        raise ValueError("wrong net, grouped or locked trace")
    if any(segment in o.get("refs",[]) for _,_,_,o in doc.rows):
        raise ValueError("referenced trace")
    a,b = endpoints(line)
    length = math.dist(a,b)
    d = abs(offset)
    if (not math.isfinite(d) or not math.isfinite(clearance) or clearance<=0 or
            d < line["width"] or length < 5*d or (a[0]!=b[0] and a[1]!=b[1])):
        raise ValueError("requires long axial trace and finite offset of at least one width")
    u,v = (b[0]-a[0])/length, (b[1]-a[1])/length
    def at(x,y):
        return (a[0]+u*x-v*y,a[1]+v*x+u*y)
    old = LineString([a,b])
    obstacles=[]
    for _,t,i,o in doc.rows:
        if not o or i==segment:
            continue
        if t=="LINE" and o["layerId"]==line["layerId"]:
            shape,width = LineString(endpoints(o)),o["width"]
        elif t=="VIA":
            shape,width = Point(o["centerX"],o["centerY"]),o["viaDiameter"]
        else:
            continue
        same = o.get("netName")==net
        if same:
            hit=old.intersection(shape)
            if not hit.is_empty and not (hit.equals(Point(a)) or hit.equals(Point(b))):
                raise ValueError("interior branch or self-crossing")
        obstacles.append((shape,(line["width"]+width)/2,same,i))

    def candidates():
        if not auto_side:
            yield offset,d,d
            return
        if offset<=0:
            raise ValueError("auto-side needs positive offset")
        # Keep a central plateau at least one offset long.
        extra=(length-5*d)/2
        for side in (d,-d):
            for left in sorted({d,d+extra/2,d+extra}):
                for right in sorted({d,d+extra/2,d+extra}):
                    yield side,left,right

    options=[]
    attempts=0
    for side,left,right in candidates():
        attempts+=1
        points=[a,at(left,0),at(left+d,side),at(length-right-d,side),at(length-right,0),b]
        trace=LineString(points)
        gap=math.inf
        for shape,radius,same,i in obstacles:
            if same:
                hit=trace.intersection(shape)
                if hit.is_empty or hit.equals(Point(a)) or hit.equals(Point(b)):
                    continue
            else:
                gap=min(gap,trace.distance(shape)-radius)
                if gap>=clearance-1e-7:
                    continue
            if not auto_side:
                raise ValueError("detour blocked by "+str(i))
            break
        else:
            options.append(((round(gap,6),left+right),side,points,trace))
    if not options:
        raise ValueError("no clear local detour")
    plans=[]
    for score,side,pts,path in sorted(options,key=lambda x:x[0],reverse=True):
        plans.append(dict(segment=segment,net=net,points=pts,offset_mil=side,
                auto_side=auto_side,attempts=attempts,feasible=len(options),
                min_trace_via_gap_mil=score[0] if math.isfinite(score[0]) else None,
                old_mil=length,new_mil=round(path.length,4)))
    return n,line,plans if ranked else plans[0]


def screen_detours(board, offset, clearance, nets=()):
    if not all(math.isfinite(x) and x>0 for x in (offset,clearance)):
        raise ValueError("positive finite offset and clearance required")
    doc=Document(board,"PCB")
    options,blocked=[],[]
    for _,t,i,o in doc.rows:
        if t!="LINE" or not o or (nets and o.get("netName") not in nets):
            continue
        net=o.get("netName")
        try:
            _,_,plan=plan_detour(doc,net,i,offset,clearance,True)
        except ValueError as exc:
            blocked.append(dict(segment=i,net=net,reason=str(exc)))
        else:
            options.append(dict(plan,layer=o["layerId"],width=o["width"]))
    return dict(native_checked=False,available=len(options),rejected=len(blocked),
                options=options,blocked=blocked)


def reroute(board, net, segment, offset, clearance, auto_side=False):
    doc=Document(board,"PCB")
    n,line,plan=plan_detour(doc,net,segment,offset,clearance,auto_side)
    write_detours(doc,[(n,line,plan)])
    return plan


def joint_reroute(board,nets,segments,offset,clearance,auto_side):
    from shapely.geometry import LineString
    from edit import one
    if not segments or len(set(segments))!=len(segments):
        raise ValueError("missing or duplicate trace ID")
    doc=Document(board,"PCB")
    tasks=[]
    for segment in segments:
        net=one((o.get("netName") for _,t,i,o in doc.rows if t=="LINE" and i==segment and o),"trace")
        if net not in nets:
            raise ValueError("unapproved trace net")
        tasks.append(plan_detour(doc,net,segment,offset,clearance,auto_side,ranked=True))
    if set(nets)!={line["netName"] for _,line,_ in tasks}:
        raise ValueError("requested nets differ from trace nets")
    tasks.sort(key=lambda task:len(task[2]))
    selected=[]
    trials=0
    def search():
        nonlocal trials
        if len(selected)==len(tasks):
            return True
        n,line,plans=tasks[len(selected)]
        for rank,plan in enumerate(plans,1):
            trials+=1
            if trials>10000:
                raise ValueError("joint search budget exhausted")
            shape=LineString(plan["points"])
            gaps=[]
            for _,other,prior in selected:
                if other["layerId"]!=line["layerId"]:
                    continue
                gap=shape.distance(LineString(prior["points"]))-(other["width"]+line["width"])/2
                if gap<clearance-1e-7:
                    break
                gaps.append(round(gap,6))
            else:
                selected.append((n,line,dict(plan,rank=rank,prior_gap_mil=min(gaps,default=None))))
                if search():
                    return True
                selected.pop()
        return False
    if not search():
        raise ValueError("no jointly clear detours")
    write_detours(doc,selected)
    return dict(detours=[plan for _,_,plan in selected],trials=trials)


def write_detours(doc,selected):
    ticket = max(decode(l.split(b"||",1)[0].decode("utf-8-sig")).get("ticket",0)
                 for l in doc.lines if l.strip())
    for n,line,plan in selected:
        pts=plan["points"]
        for j,((x,y),(xx,yy)) in enumerate(zip(pts,pts[1:])):
            obj = dict(line,startX=x,startY=y,endX=xx,endY=yy)
            if not j:
                replace(doc,n,obj)
            else:
                head = dict(type="LINE",ticket=ticket+j,id=uuid.uuid4().hex[:16])
                doc.changes[n] += (json.dumps(head)+"||"+json.dumps(obj)+"|\n").encode()
        ticket+=len(pts)-2
    doc.save()


def verify_detour(source, candidate, edits):
    """Compare actual copper after native repour, including the selected net."""
    from collections import Counter
    from native import records
    def tracks(board):
        return [(t,i,o) for t,i,o in records(board,"PCB") if t in ("LINE","VIA","TEARDROP") and o]
    def key(t,o):
        return t,tuple(sorted((k,repr(v) if isinstance(v,(dict,list)) else v) for k,v in o.items()))
    rows=tracks(source)
    plans=edits.get("detours",[edits])
    ids={plan["segment"] for plan in plans}
    expected=Counter(key(t,o) for t,i,o in rows if not (t=="LINE" and i in ids))
    for plan in plans:
        line, = [o for t,i,o in rows if t=="LINE" and i==plan["segment"]]
        points=plan["points"]
        for (x,y),(xx,yy) in zip(points,points[1:]):
            expected[key("LINE",dict(line,startX=x,startY=y,endX=xx,endY=yy))]+=1
    actual=tracks(candidate)
    if "slide_mil" in edits:
        for plan in plans:
            changed,=[o for t,i,o in actual if t=="LINE" and i==plan["segment"]]
            from edit import bounds as endpoints
            if endpoints(changed)!=[tuple(pt) for pt in plan["points"]]:
                raise ValueError("slide trace ID or endpoint mismatch")
    if expected!=Counter(key(t,o) for t,i,o in actual):
        raise ValueError("post-repour trace, via or teardrop mismatch")

def plan_slide(doc,net,segments,offset,clearance):
    """Slide an axial segment along its 45-degree neighbors, preserving IDs."""
    from edit import one,bounds as endpoints
    from shapely.geometry import LineString,Point
    if (len(segments)!=3 or len(set(segments))!=3 or not net or not offset
            or not math.isfinite(offset) or not math.isfinite(clearance) or clearance<=0):
        raise ValueError("slide needs three distinct traces and finite nonzero offset")
    rows=[one(((n,o) for n,t,i,o in doc.rows if t=="LINE" and i==s and o),"trace")
          for s in segments]
    mid=rows[1][1]
    for _,o in rows:
        if (o.get("netName")!=net or o.get("locked") or o.get("groupId")
                or o["layerId"]!=mid["layerId"] or o["width"]!=mid["width"]):
            raise ValueError("protected or incompatible chain")
    if any(set(segments).intersection(o.get("refs",[])) for _,_,_,o in doc.rows):
        raise ValueError("referenced chain")
    a,b=endpoints(mid)
    if (a[0]==b[0])==(a[1]==b[1]):
        raise ValueError("axial center required")
    length=math.dist(a,b)
    u,v=(b[0]-a[0])/length,(b[1]-a[1])/length
    def shift(row,joint,direction):
        ends=endpoints(row)
        if joint not in ends:
            raise ValueError("disconnected chain")
        outer=ends[1-ends.index(joint)]
        dx,dy=joint[0]-outer[0],joint[1]-outer[1]
        if abs(dx)!=abs(dy) or direction*(dx*u+dy*v)<=0:
            raise ValueError("expected forward 45 degree neighbors")
        scale=1+offset/(dy*u-dx*v)
        if scale<=0:
            raise ValueError("collapsed or reversed diagonal")
        delta=offset if dy*u-dx*v>0 else -offset
        moved=(joint[0]+(delta if dx>0 else -delta),joint[1]+(delta if dy>0 else -delta))
        ends[ends.index(joint)]=moved
        return outer,moved,ends
    start,p,left=shift(rows[0][1],a,1)
    end,q,right=shift(rows[2][1],b,-1)
    if (q[0]-p[0])*u+(q[1]-p[1])*v<=0:
        raise ValueError("collapsed or reversed center")
    old=LineString([start,a,b,end])
    new=LineString([start,p,q,end])
    for _,t,i,o in doc.rows:
        if not o or i in segments:
            continue
        if t=="LINE" and o["layerId"]==mid["layerId"]:
            shape,width=LineString(endpoints(o)),o["width"]
        elif t=="VIA":
            shape,width=Point(o["centerX"],o["centerY"]),o["viaDiameter"]
        else:
            continue
        if o.get("netName")==net:
            for trace in (old,new):
                hit=trace.intersection(shape)
                if not hit.is_empty and not (hit.equals(Point(start)) or hit.equals(Point(end))):
                    raise ValueError("interior branch or crossing")
            if shape.distance(new)<(width+mid["width"])/2 and not shape.intersects(new):
                raise ValueError("same-net copper overlap")
        elif shape.distance(new)<clearance+(width+mid["width"])/2-1e-7:
            raise ValueError("chain blocked by "+str(i))
    selected=[(n,o,dict(segment=s,net=net,points=pts))
              for (n,o),s,pts in zip(rows,segments,[left,[p,q],right])]
    return selected,dict(detours=[plan for _,_,plan in selected],slide_mil=offset,
                old_mil=round(old.length,4),new_mil=round(new.length,4))

def slide_chain(board,net,segments,offset,clearance):
    doc=Document(board,"PCB")
    selected,plan=plan_slide(doc,net,segments,offset,clearance)
    write_detours(doc,selected)
    return plan


def screen_slides(board,offset,clearance,nets=()):
    from edit import bounds as endpoints
    if not offset or not math.isfinite(offset) or not math.isfinite(clearance) or clearance<=0:
        raise ValueError("finite nonzero offset and positive clearance required")
    doc=Document(board,"PCB")
    neighbors=defaultdict(list)
    centers=[]
    for _,t,i,o in doc.rows:
        if t!="LINE" or not o or not o.get("netName") or (nets and o["netName"] not in nets):
            continue
        a,b=endpoints(o)
        key=o["netName"],o["layerId"]
        for pt in (a,b):
            neighbors[key,pt].append(i)
        if (a[0]==b[0])!=(a[1]==b[1]):
            centers.append((key,i,a,b))
    options,blocked=[],[]
    for key,i,a,b in centers:
        left,right=[[j for j in neighbors[key,pt] if j!=i] for pt in (a,b)]
        if len(left)!=1 or len(right)!=1:
            blocked.append(dict(net=key[0],center=i,reason="missing or ambiguous neighbors"))
            continue
        segments=[left[0],i,right[0]]
        try:
            _,plan=plan_slide(doc,key[0],segments,offset,clearance)
        except ValueError as exc:
            blocked.append(dict(net=key[0],center=i,reason=str(exc)))
        else:
            options.append(dict(plan,net=key[0],layer=key[1],segments=segments))
    return dict(native_checked=False,available=len(options),rejected=len(blocked),
                options=options,blocked=blocked)
