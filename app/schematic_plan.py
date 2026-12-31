"""Read schematic groups independently of PCB coordinates, and pack a new board."""
import json,math,re,uuid
from collections import defaultdict
from pathlib import Path
from crosscheck import audit,library,endpoint,wire_topology
from native import records,decode
from local_design import replace
from edit import Document

def symbol_lines(page):
    shapes=defaultdict(list)
    symbol=None
    for row in page.read_text(encoding="utf-8-sig").splitlines():
        if not row.strip():continue
        header,body=row.split("||",1)
        tag=decode(header)["type"]
        if tag=="DOCHEAD":
            head=decode(body.rstrip("|"))
            symbol=head["uuid"] if head["docType"]=="SYMBOL" else None
        if not symbol or tag not in ("PIN","RECT","CIRCLE","POLY") or not body.rstrip("|"):continue
        o=decode(body.rstrip("|"))
        if not o:continue
        if tag=="PIN":
            angle=math.radians(o.get("rotation") or 0)
            x,y=o["x"],o["y"]
            points=[(x,y),(x+o["length"]*math.cos(angle),y+o["length"]*math.sin(angle))]
        elif tag=="RECT":
            x,y,u,v=[o[k] for k in ("dotX1","dotY1","dotX2","dotY2")]
            points=[(x,y),(u,y),(u,v),(x,v),(x,y)]
        elif tag=="CIRCLE":
            points=[(o["centerX"]+o["radius"]*math.cos(j*math.pi/8),o["centerY"]+o["radius"]*math.sin(j*math.pi/8)) for j in range(17)]
        else:
            points=[(pt["x"],pt["y"]) for pt in o.get("points",[]) if "x" in pt and "y" in pt]
            if o.get("closed"):points+=points[:1]
        shapes[symbol,o.get("partId")].append((points,o.get("yAxisDirection"),tag))
    return shapes

def reference(index,parts):
    checked=audit(index,pcb_scope=True)
    sch=checked["schematic"]
    drawings=[]
    positions=defaultdict(list)
    circuit={}
    peers=defaultdict(set)
    confirmed=set()
    blocked=set()
    conflicts=[]
    for page in sorted((Path(index).parent/"sch").rglob("*.esch2")):
        attrs=defaultdict(dict)
        components={}
        lines=[]
        ends=defaultdict(set)
        rows,owned_lines,_=wire_topology(page)
        for t,i,o in rows:
            if not o:continue
            if t=="ATTR":attrs[o["parentId"]][o["key"]]=o.get("value")
            if t=="COMPONENT":components[i]=o
        for _,o in owned_lines:
            x,y,u,v=[o[k] for k in ("startX","startY","endX","endY")]
            lines.append((o["lineGroup"],x,y,u,v))
            for pt in [(x,y),(u,v)]:ends[pt].add(o["lineGroup"])
        if not any(a.get("Designator") in parts for a in attrs.values()):continue
        symbols=library(page)
        shapes=symbol_lines(page)
        strokes=[]
        nodes=[]
        wires=defaultdict(list)
        for i,c in components.items():
            a=attrs[i]
            r=a.get("Designator")
            if r not in parts:continue
            positions[r].append((page.name,c["x"],c["y"]))
            circuit.setdefault(r,[]).append(dict(sheet=len(drawings),xy=[c["x"],c["y"]],
                attributes={k:str(a[k])[:100] for k in ("Manufacturer Part","Name","Value","型号","参数") if a.get(k)}))
            nodes.append((r,c["x"],c["y"],r in parts))
            sym=a.get("Symbol") or sch[r].get("unit_identity",{}).get("symbol")
            if sym not in symbols:continue
            # Exact family pin roles are read from the native embedded source unit,
            # never guessed from PCB coordinates, names of nets or a generic package.
            from power_device_roles import is_supported,symbol_pin_names
            if is_supported(a.get("Manufacturer Part")):
                uid=sch[r].get("unit_identity",{})
                if (uid.get("uid") and uid["uid"]==a.get("Unique ID") and uid.get("device") and
                    uid["device"]==a.get("Device") and uid.get("symbol")==sym and uid.get("part")==c.get("partId")):
                    labels=symbol_pin_names(page,sym,c["partId"])
                    if labels is not None:circuit[r][-1]["native_symbol_pin_names"]=labels
            for poly,axis,tag in shapes[sym,c["partId"]]:
                if tag=="PIN" and c.get("yAxisDirection")=="up" and axis in (None,"down"):
                    # Pin angle describes physical rotation and is not a coordinate sign.
                    # Keep the old all-unmarked drawing convention; only normalize mixed axes.
                    (x,y),(u,v)=poly;poly=[(x,y),(u,2*y-v)]
                pts=[endpoint(c,dict(x=x,y=y,yAxisDirection=axis),read_mirror=True) for x,y in poly]
                strokes.extend((*a,*b) for a,b in zip(pts,pts[1:]) if a and b)
            pins,numbers=symbols[sym]
            for pid,pin in pins.items():
                if pin["partId"]!=c["partId"]:continue
                num=str(numbers.get(pid))
                net=parts[r]["pins"].get(num)
                if not net:continue
                for group in ends.get(endpoint(c,pin,read_mirror=True),()):
                    wires[group].append((r,num,net))
        for group,pins in wires.items():
            nets={n for r,p,n in pins}
            label=attrs[group].get("NET")
            if len(nets)>1 or label and label not in nets:
                conflicts.append(page.name+"  "+" / ".join(f"{r}.{p}={n}" for r,p,n in pins))
                blocked.update(nets)
                continue
            if len(pins)>1 or label:
                for r,p,n in pins:
                    confirmed.add((r,p))
                    peers[n].add(r)
        drawings.append(dict(page=page.name,lines=[l[1:] for l in lines if l[0] in wires],nodes=nodes,strokes=strokes))
    for issue in checked["issues"]:
        if issue["issue"]=="net mismatch":blocked.add(issue["pcb"])
    common=sorted(parts.keys()&sch.keys())
    if not common:raise ValueError("原理图与 PCB 没有可对应的位号，停止自动布局布线。")
    anchors=[r for r in common if re.match(r"^(U|IC)\d",r)]
    if not anchors:anchors=[max(common,key=lambda r:len(parts[r]["pins"]))]
    def distance(r,q):
        return min((math.hypot(x-u,y-v) for f,x,y in positions[r] for h,u,v in positions[q] if f==h),default=1e6)
    groups=defaultdict(list)
    for r in common:
        def cost(q):
            shared=sum(1/len(v) for n,v in peers.items() if n not in blocked and r in v and q in v and len(v)<12)
            return distance(r,q)/(1+5*shared)
        owner=r if r in anchors else min(anchors,key=cost)
        if distance(r,owner)>=1e6:owner=positions[r][0][0]
        groups[owner].append(r)
    missing=sorted(sch.keys()-parts.keys())
    return dict(conflicts=conflicts,drawings=drawings,groups=dict(groups),missing=missing,unmapped=sorted(parts.keys()-sch.keys()),
                circuit=circuit,confirmed_pins=sorted(confirmed),matched=len(common),count=len(sch),confirmed=len(confirmed),blocked=sorted(blocked),
                verified=sorted(n for n,v in peers.items() if len(v)>1 and n not in blocked),
                passed=checked["passed"],issues=len(checked["issues"]),wire_diagnostics=checked["wire_diagnostics"])

def dimensions(args):
    values=[getattr(args,k,None) for k in ("board_width","board_height","edge_mm")]
    w,h,e=values
    if any(v is not None and (not math.isfinite(v) or v<=0) for v in values) or bool(w)!=bool(h):
        raise ValueError("请同时填写正数板宽、板高（mm），或同时留空自动估算。")
    return (w or 0)/.0254,(h or 0)/.0254,(e or 3)/.0254

def add_frame(doc,bounds):
    x,y,u,v=bounds
    obj=dict(partitionId="",groupId=0,netName="",layerId=11,width=10,path=["R",x,v,u-x,v-y,0,0],
             locked=False,zIndex=-1,polyType="BOARD_OUTLINE")
    ticket=max(decode(l.split(b"||",1)[0].decode("utf-8-sig")).get("ticket",0) for l in doc.lines if l.strip())+1
    doc.prepare_append()
    head=dict(type="POLY",ticket=ticket,id=uuid.uuid4().hex[:16])
    doc.lines.append((json.dumps(head)+"||"+json.dumps(obj)+"|\n").encode())
    doc.path.write_bytes(b"".join(doc.lines))
    return obj

def compact(doc,args,parts,boxes,pins,ref,g,physical):
    # Only for a board with no existing mechanical outline or fixed components.
    ids={}
    for r in parts:
        try:cid,c=doc.target(r)
        except ValueError:return None
        if c.get("groupId"):return None
        ids[cid]=r
    if ref["unmapped"] or any(o and o.get("locked") and o.get("parentId") in ids for _,t,i,o in doc.rows if t=="ATTR"):return None
    width,height,edge=dimensions(args)
    gap=(48,60,72)[getattr(args,"retry",0)]
    bias=dict(getattr(args,"study_weights",{}))
    for n in getattr(args,"focus",[]):bias[n]=2
    def size(r):
        a,b,c,d=boxes[r]
        return c-a,d-b
    def shelf(items,limit):
        x=y=high=w=0
        pos={}
        for r,a,b in items:
            if x and x+a>limit:x=0;y+=high+gap;high=0
            pos[r]=(x,y)
            w=max(w,x+a);x+=a+gap;high=max(high,b)
        return w,y+high,pos
    def length(m,weighted=False):
        total=0
        for n,v in pins.items():
            if len(v)<2:continue
            a,b,c,d=g.bbox_of([(x+m.get(r,(0,0))[0],y+m.get(r,(0,0))[1]) for r,x,y,_ in v])
            total+=(c-a+d-b)*(bias.get(n,1) if weighted else 1)
        return total
    ports=sorted(r for r in parts if re.match(r"^(CN|MH|USB|CON|SW|KEY)\d",r,re.I))
    modules={}
    for k,refs in ref["groups"].items():
        members=sorted((r for r in refs if r not in ports),key=lambda r:(r!=k,-size(r)[1],r))
        if members:modules[k]=members
    candidates=[]
    for style,factor in enumerate((1.05,1.4,1.8)):
        blocks={}
        for k,members in modules.items():
            area=sum((size(r)[0]+gap)*(size(r)[1]+gap) for r in members)
            blocks[k]=shelf([(r,*size(r)) for r in members],math.sqrt(area)*factor)
        order=sorted(blocks,key=lambda k:(-blocks[k][1],k) if style!=1 else (0,k))
        area=sum((a+gap)*(b+gap) for a,b,_ in blocks.values())
        portwidth=sum(size(r)[0]+gap for r in ports)
        limit=width-2*edge if width else max(math.sqrt(area)*(1.15+style*.22),portwidth/2+gap,max((size(r)[0] for r in ports),default=0))
        mw,mh,grid=shelf([(k,*blocks[k][:2]) for k in order],limit)
        top,bottom=ports[::2],ports[1::2]
        rows=[shelf([(r,*size(r)) for r in seq],limit) for seq in (top,bottom)]
        w=max(mw,*(row[0] for row in rows))+2*edge
        h=mh+sum(row[1] for row in rows)+2*edge+2*gap
        if width and (w>width or h>height):continue
        w=width or math.ceil(w*.0254)/.0254
        h=height or math.ceil(h*.0254)/.0254
        locations={}
        for j,(rw,rh,points) in enumerate(rows):
            for r,(x,y) in points.items():
                locations[r]=((w-rw)/2+x,edge+y if j==0 else h-edge-rh+y)
        for k,(x,y) in grid.items():
            for r,(u,v) in blocks[k][2].items():
                locations[r]=((w-mw)/2+x+u,edge+rows[0][1]+gap+y+v)
        moves={r:(x-boxes[r][0],-y-boxes[r][3]) for r,(x,y) in locations.items()}
        if set(moves)!=set(parts):raise ValueError("原理图分组未覆盖全部 PCB 器件")
        # Improve positions within each schematic group without changing envelope sizes.
        def footprint_key(r):return tuple(round(v,4) for v in size(r))
        for members in modules.values():
            for j,r in enumerate(members):
                for q in members[j+1:]:
                    if footprint_key(r)!=footprint_key(q):continue
                    old=length(moves,True)
                    a,b=moves[r],moves[q]
                    dx,dy=boxes[q][0]-boxes[r][0],boxes[q][1]-boxes[r][1]
                    moves[r]=(b[0]+dx,b[1]+dy)
                    moves[q]=(a[0]-dx,a[1]-dy)
                    if length(moves,True)>=old:moves[r],moves[q]=a,b
        from functional import refine,cost as pin_gap
        refine(args.links,modules,boxes,moves,length)
        final={}
        for r,(dx,dy) in moves.items():
            a,b,c,d=boxes[r]
            rect=(a+dx,b+dy,c+dx,d+dy)
            if min(rect[0],rect[1]+h,w-rect[2],-rect[3])<edge-1e-3:
                raise ValueError("器件超出边距 "+r)
            if any(g.rect_gap(rect,z)<gap-1e-3 for z in final.values()):
                raise ValueError("器件间距不足 "+r)
            final[r]=rect
        candidates.append((length(moves),w,h,moves))
    if not candidates:raise ValueError("三种分组排布都无法装入指定板框。请增大尺寸或留空查看自动建议。")
    score,w,h,moves=min(candidates,key=lambda c:length(c[3],True)+sum(pin_gap(p,c[3]) for p in args.links))
    for n,t,i,o in doc.rows:
        if not o or t not in ("COMPONENT","ATTR"):continue
        r=ids.get(i if t=="COMPONENT" else o.get("parentId"))
        if r and o.get("x") is not None and o.get("y") is not None:
            dx,dy=moves[r]
            replace(doc,n,dict(o,x=o["x"]+dx,y=o["y"]+dy))
    doc.save()
    return (0,-h,w,0),dict(moves=moves,plans=[round(c[0],2) for c in candidates],before_mil=length({}),
                           after_mil=score,eligible=len(parts),fixed=[],compact=True)
