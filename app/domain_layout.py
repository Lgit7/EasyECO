"""Constrained multi-domain layout using actual pad positions, not sample coordinates."""
import math
from domain_copper import build,MM

def bind(index,policy):
    from skill_copper_stage import region_model,geom_commands
    from pcb_review import inspect_project
    model,outline=region_model(inspect_project(index)[2])
    domains,owners,barriers,_,ids=build(index,policy,model,outline,geom_commands)
    return {"zones":{g:tuple(v/MM for v in x["shape"].bounds) for g,x in domains.items()},"owners":owners,
            "reference_nets":list(domains),"barriers":[tuple(v/MM for v in a.bounds) for a in barriers],"ids":list(ids.values())}

def limits(d,orientation,clear):
    # Intersect feasible translation intervals for every actual pad. A package
    # spanning separate references may bridge only in insulating body geometry.
    lo=[-math.inf,-math.inf];hi=[math.inf,math.inf]
    for p in orientation["pads"]:
        zone=d["zones"].get(d["owners"].get(p["net"]))
        if zone is None:return None
        q=p["box"]
        for k in (0,1):
            lo[k]=max(lo[k],zone[k]+clear-q[k]);hi[k]=min(hi[k],zone[k+2]-clear-q[k+2])
    return (*lo,*hi) if all(lo[k]<=hi[k] for k in (0,1)) else None

def legal(d,orientation,pose,clear):
    a=limits(d,orientation,clear)
    return bool(a and all(a[k]-1e-6<=pose[k]<=a[k+2]+1e-6 for k in (0,1)))

def pack(m,frame,style,edge,spacing,realised,side_opening,gap,inside):
    d=m["domain_layout"];clear=float(m["domain_clear_mil"])
    pos=dict(m["fixed"]);bounds={r:realised(m,r,p)[0] for r,p in pos.items()}
    for r,p in pos.items():
        if not legal(d,m["o"][r][p[2]],p,clear):raise ValueError("locked component violates physical domain: "+r)
    def refs(r):return {d["owners"].get(x) for x in m["parts"][r]["pins"].values()}
    def group(r):return (0 if len(refs(r))>1 else 1 if r in m["ports"] else 2)
    order=sorted((r for r in m["parts"] if r not in pos),key=lambda r:(group(r),(-1 if style%2 else 1)*sum(ord(c) for c in r),r))
    corridor={}
    for r in order:
        group_refs=refs(r)
        if None in group_refs:raise ValueError("unknown component domain "+r)
        zones=[d["zones"][z] for z in sorted(group_refs)]
        centres=[((z[0]+z[2])/2,(z[1]+z[3])/2) for z in zones]
        target=[sum(x[k] for x in centres)/len(centres) for k in (0,1)]
        peers=[]
        for n in set(m["parts"][r]["pins"].values()):
            if n in m["supply"]:continue
            for q in m["peers"].get(n,[]):
                if q in pos:
                    peers.extend(p["xy"] for p in realised(m,q,pos[q])[2] if p["net"]==n)
        if peers:
            target=[(target[k]+3*sum(x[k] for x in peers)/len(peers))/4 for k in (0,1)]
        # Alternative ordering and goal shift, same exact frame and constraints.
        if style%3:target[1]+=(style%3-1.5)*.12*max(z[3]-z[1] for z in zones)
        candidates=[]
        for a,o in m["o"][r].items():
            q=limits(d,o,clear)
            if not q:continue
            b=o["box"];lo=list(q[:2]);hi=list(q[2:])
            if m["ports"].get(r,{}).get("kind")!="side":
                for k in (0,1):
                    lo[k]=max(lo[k],frame[k]+edge-b[k]);hi[k]=min(hi[k],frame[k+2]-edge-b[k+2])
            if any(lo[k]>hi[k] for k in (0,1)):continue
            coords=[]
            for k in (0,1):
                want=target[k]-(b[k]+b[k+2])/2
                values={lo[k],hi[k],(lo[k]+hi[k])/2,max(lo[k],min(hi[k],want))}
                for j in range(1,8):values.add(lo[k]+(hi[k]-lo[k])*j/8)
                for z in bounds.values():
                    values.update([z[k]-spacing-b[k+2],z[k+2]+spacing-b[k]])
                coords.append(sorted(x for x in values if lo[k]-1e-6<=x<=hi[k]+1e-6))
            side=m["ports"].get(r,{})
            if side.get("kind")=="side":
                # Side-port mechanical coordinates are explicit footprint evidence.
                from math import sin,cos,radians
                f=side.get("front_mil");v=side.get("direction")
                if not f or not v:raise ValueError("missing side port evidence")
                q0=radians(a);ca,sa=cos(q0),sin(q0)
                fx,fy=f[0]*ca-f[1]*sa,f[0]*sa+f[1]*ca;dx,dy=v[0]*ca-v[1]*sa,v[0]*sa+v[1]*ca
                over=side.get("overhang_mil",0)
                if dx<-.99:coords[0]=[frame[0]-over-fx]
                elif dx>.99:coords[0]=[frame[2]+over-fx]
                elif dy<-.99:coords[1]=[frame[1]-over-fy]
                elif dy>.99:coords[1]=[frame[3]+over-fy]
                else:continue
            for x in coords[0]:
                for y in coords[1]:
                    p=(x,y,a)
                    if not legal(d,o,p,clear):continue
                    bb,_,pads=realised(m,r,p)
                    mech=side_opening(m,r,p,frame,edge)
                    if side.get("kind")=="side" and not mech:continue
                    if not mech and not inside(bb,frame,edge):continue
                    if any(gap(bb,z)<spacing-1e-6 for z in bounds.values()):continue
                    if any(gap(bb,z)<1e-6 for z in corridor.values()):continue
                    if mech and any(gap(tuple(mech["corridor"]),z)<1e-6 for z in bounds.values()):continue
                    if len(group_refs)==1 and side.get("kind")!="side" and not inside(bb,zones[0],0):continue
                    c=((bb[0]+bb[2])/2,(bb[1]+bb[3])/2)
                    score=math.dist(c,target)
                    for pad in pads:
                        n=pad["net"]
                        if n in m["supply"]:continue
                        connected=[q["xy"] for ref in m["peers"].get(n,[]) if ref in pos for q in realised(m,ref,pos[ref])[2] if q["net"]==n]
                        if connected:score+=.2*min(math.dist(pad["xy"],q) for q in connected)
                    candidates.append((score,p,bb,mech))
        if not candidates:raise ValueError("no legal domain-bound placement "+r)
        _,p,b,mech=min(candidates,key=lambda v:(v[0],v[1]))
        pos[r]=p;bounds[r]=b
        if mech:corridor[r]=tuple(mech["corridor"])
    return pos
