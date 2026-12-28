"""Electrical proximity evidence for unambiguous pins. Hints never authorize edits."""
import re,math
from collections import defaultdict
from itertools import combinations

def links(ref,parts,pads):
    from role_bins import DISTANCE
    owners={r:q for q,rs in ref["groups"].items() for r in rs}
    verified=set(map(tuple,ref["confirmed_pins"]))
    rails=re.compile(r"^(?:[+-]?\d+(?:[.]\d+)?V\d*|VCC|VEE|VDD|AVDD|DVDD|VBAT|VSS)$",re.I)
    ground={"GND","AGND","DGND","PGND","0V"}
    points=defaultdict(list)
    for r,n,(a,b,c,d),pin,layers in pads:
        if (r,pin) in verified and n and n not in ref["blocked"] and (n in ref["verified"]):
            points[r].append((n,pin,((a+c)/2,(b+d)/2)))
    out=[]
    for r,pp in sorted(points.items()):
        if len(pp)!=2 or len(parts[r]["pins"])!=2 or not re.fullmatch(r"(R|C|L|Y|X)\d+",r):continue
        nets={a[0] for a in pp}
        if len(nets)!=2:continue
        for n,p,xy in pp:
            if n.upper() in ground:continue
            other=next(iter(nets-{n}))
            anchors=[(q,num,pos) for q,items in points.items() if re.fullmatch(r"(U|IC)\d+",q)
                     for net,num,pos in items if net==n]
            if rails.fullmatch(n):
                if r[0]!="C" or other.upper() not in ground:continue
                anchors=[a for a in anchors if a[0]==owners.get(r)]
                role="供电旁路候选"
            else:
                if len(anchors)!=1:continue
                role="晶振候选" if r[0] in "YX" else "串联支路"
                if any(net==other for net,_,_ in points[anchors[0][0]]) and other.upper() not in ground and not rails.fullmatch(other):
                    role="同芯片跨脚支路"
            if len(anchors)!=1:continue
            q,num,pos=anchors[0]
            kind=("bypass" if role=="供电旁路候选" else "inductor" if r[0]=="L" else
                  "load" if r[0]=="C" and other.upper() in ground and re.search("XTAL|OSC",n,re.I) else
                  "shunt" if other.upper() in ground else "bridge" if r[0]=="C" else "series" if r[0]=="R" else None)
            if kind=="shunt":role="对地支路"
            if kind=="load":role="晶振负载候选"
            if kind=="inductor":role="电感支路"
            if kind=="bridge" and role=="串联支路":role="跨节点电容"
            out.append(dict(template=kind,reference_mm=DISTANCE.get(kind),ref=r,pin=p,anchor=q,target=num,net=n,role=role,a=xy,b=pos))
    return out

def gap(pair,moves):
    a,b=pair["a"],pair["b"]
    x,y=moves.get(pair["ref"],(0,0))
    u,v=moves.get(pair["anchor"],(0,0))
    return math.hypot(a[0]+x-b[0]-u,a[1]+y-b[1]-v)

def cost(pair,moves):
    d=gap(pair,moves)
    reference=pair.get("reference_mm")
    return d+.4*max(0,d-reference/.0254) if reference else d

def report(pairs,moves):
    return [dict({k:v for k,v in pair.items() if k not in ("a","b")},mm=round(gap(pair,moves)*.0254,3)) for pair in pairs]

def refine(pairs,modules,boxes,moves,length):
    if not pairs:return
    by_ref=defaultdict(list)
    for p in pairs:by_ref[p["ref"]].append(p)
    def shape(r):
        a,b,c,d=boxes[r]
        return round(c-a,4),round(d-b,4)
    ceiling=length(moves)*1.02
    for _ in range(2):
        changed=False
        for members in modules.values():
            for r,q in combinations(members,2):
                if not all(re.fullmatch("[RCL][0-9]+",v) for v in (r,q)) or shape(r)!=shape(q):continue
                local=by_ref[r]+by_ref[q]
                if not local:continue
                old=[cost(p,moves) for p in local]
                a,b=moves[r],moves[q]
                dx,dy=boxes[q][0]-boxes[r][0],boxes[q][1]-boxes[r][1]
                moves[r]=(b[0]+dx,b[1]+dy)
                moves[q]=(a[0]-dx,a[1]-dy)
                new=[cost(p,moves) for p in local]
                if sum(new)+1<sum(old) and max(new)<=max(old) and length(moves)<=ceiling:
                    changed=True
                else:moves[r],moves[q]=a,b
        if not changed:break
