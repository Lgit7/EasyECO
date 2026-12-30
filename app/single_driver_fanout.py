"""Pin-derived radial fanout candidates for single ICs with adjacent local bypass pairs.
Offline diagnostic; no acceptance or restrictions come from this hypothesis.
"""
import math,re,itertools
from collections import defaultdict
def stage_rules(filtered_rules, validated_policy):
    # The standard workflow filters the geometry rule subset; pin pairs live
    # in its separately validated engineering policy. Do not admit execution
    # or approval fields, nor synthesize critical pairs when omitted.
    # This specialist only proposes ordinary unconstrained, grounded layouts.
    unsupported = ('keepout_plan','zones','reserved_corridors','mechanical_keepouts',
                   'mechanical_axis','external_module_envelope','differential_pairs',
                   'route_paths','route_paths_pcb_sha256','locked_routes','fixed_paths')
    for p in (filtered_rules,validated_policy):
        if any(p.get(k) for k in unsupported) or p.get('preserve_routes') or p.get('lock_routes') or p.get('route_engine') not in (None,'local'):
            return dict(filtered_rules,critical_pairs=[])
        for k in ('ground_nets','ground'):
            if k in p and (not isinstance(p[k],list) or len(p[k])!=1):
                return dict(filtered_rules,critical_pairs=[])
        cp=p.get('copper_plan',{})
        if not isinstance(cp,dict) or cp.get('excluded_regions_mm'):
            return dict(filtered_rules,critical_pairs=[])
    return dict(filtered_rules, critical_pairs=validated_policy.get('critical_pairs', []))

def bound_pairs(m,policy):
    # Only explicit, distinct, physically bound same-net endpoint pairs can
    # drive new proposals. Reject an ambiguous model instead of guessing.
    raw=policy.get('critical_pairs')
    if not isinstance(raw,list) or not 1<=len(raw)<=64 or not 1<=len(m['parts'])<=32:return None
    seen=set()
    for row in raw:
        if not isinstance(row,dict) or set(row)!= {'from','to','net'}:return None
        n=row['net']
        if not isinstance(n,str) or not n or n not in m['known']:return None
        ends=[]
        for endpoint in (row['from'],row['to']):
            if not isinstance(endpoint,(list,tuple)) or len(endpoint)!=2 or any(not isinstance(z,str) or not z for z in endpoint):return None
            ref,pin=endpoint
            if ref not in m['parts'] or m['parts'][ref]['pins'].get(pin)!=n or not m['o'].get(ref):return None
            for orient in m['o'][ref].values():
                pads=orient['pads'];ids=[str(p['pin']) for p in pads]
                if len(ids)!=len(set(ids)):return None
                matching=[p for p in pads if str(p['pin'])==pin]
                if len(matching)!=1 or matching[0].get('net')!=n:return None
                xy=matching[0].get('xy')
                if not isinstance(xy,(list,tuple)) or len(xy)!=2 or not all(type(z) in (int,float) and math.isfinite(z) for z in xy):return None
            ends.append(tuple(endpoint))
        key=(n,tuple(sorted(ends)))
        if ends[0]==ends[1] or key in seen:return None
        seen.add(key)
    return raw

def infer(m,policy):
    if any(m.get(k) for k in ('domain_layout','assembly_envelopes','missing')) or m.get('reference',{}).get('blocked') or len(m.get('ground',[]))!=1:return None
    raw=bound_pairs(m,policy)
    if raw is None:return None
    roots=[r for r in m['parts'] if re.fullmatch(r'(?:U|IC)\d+',r,re.I)]
    if len(roots)!=1 or m['fixed'] or m.get('static_mechanical') or m.get('mechanical_axis') or any(v.get('kind')!='vertical' or v.get('vertical_edge') for v in m['ports'].values()):return None
    root=roots[0]; links=defaultdict(list)
    for row in raw:
        aa,bb=(tuple(str(z) for z in row[k]) for k in ('from','to')); n=row['net']
        if any(ref not in m['parts'] or m['parts'][ref]['pins'].get(pin)!=n for ref,pin in (aa,bb)):return None
        if aa[0]==root:links[bb[0]].append((bb[1],aa[1],n))
        elif bb[0]==root:links[aa[0]].append((aa[1],bb[1],n))
    # Explicit output connector and at least two physically distinct direct bypass/sense pairs.
    if not any(r in m['ports'] and len(set(x[2] for x in rr))>=3 for r,rr in links.items()):return None
    if sum(len({x[2] for x in rr})==2 and len(m['parts'][r]['pins'])==2 and r not in m['ports'] for r,rr in links.items())<2:return None
    # A two-pin peer being connected somewhere to the IC is not by itself a
    # local loop. Bind two unambiguous, collinear neighboring exterior pins on
    # one face, and require a return to an actual ground/power rail.
    import math
    rootshape=next(iter(m['o'][root].values()))
    bb=rootshape['box']; c=((bb[0]+bb[2])/2,(bb[1]+bb[3])/2)
    def face(p):
        x,y=p['xy']; dx=(x-c[0])/max(1e-9,bb[2]-bb[0]);dy=(y-c[1])/max(1e-9,bb[3]-bb[1])
        if max(abs(dx),abs(dy))<.10:return None
        k=0 if abs(dx)>abs(dy) else 1
        return (k,1 if (dx,dy)[k]>0 else -1)
    by={}
    for p in rootshape['pads']:
        key=str(p['pin'])
        if key in by:return None
        by[key]=p
    rails=set(m.get('ground',[]))|{r.get('net') for r in policy.get('power_copper_plan',[]) if r.get('net') in m.get('known',[])}
    adjacent_count=0
    for ref,ll in links.items():
        if ref in m['ports'] or len(ll)!=2 or len(m['parts'][ref]['pins'])!=2:continue
        if len({z[0] for z in ll})!=2 or len({z[1] for z in ll})!=2 or len({z[2] for z in ll})!=2 or not (rails & {z[2] for z in ll}):continue
        if any(pin not in by or by[pin]['net']!=n for _,pin,n in ll):return None
        pa,pb=[by[z[1]] for z in ll]
        f=face(pa)
        if not f or f!=face(pb):continue
        ax=f[0];other=1-ax
        if abs(pa['xy'][ax]-pb['xy'][ax])>.05:continue
        lo,hi=sorted((pa['xy'][other],pb['xy'][other]))
        if hi-lo<.05:continue
        if any(face(p)==f and abs(p['xy'][ax]-pa['xy'][ax])<=.05 and lo+.01<p['xy'][other]<hi-.01 for p in by.values()):continue
        adjacent_count+=1
    if adjacent_count<2:return None

    return root,dict(links)
def variants(m,frame,policy,limit=8):
    from skill_layout_stage import realised,inside,gap,center
    info=infer(m,policy)
    if info is None:return []
    root,links=info;edge=policy.get('edge_mm',3)/.0254;sp=policy.get('assembly_gap_mm',1)/.0254
    allpairs=[(tuple(r['from']),tuple(r['to']),r['net']) for r in policy['critical_pairs']]
    nets=defaultdict(list)
    for ref,p in m['parts'].items():
        for pin,n in p['pins'].items():
            if n in m['known']:nets[n].append((ref,str(pin)))
    mat=[(a,b,4. if len(nets[n])<=4 else 2.) for a,b,n in allpairs]
    for n,ends in nets.items():
        wt=.25 if n in m['ground'] or len(ends)>6 else .60
        for a,b in itertools.combinations(ends,2):mat.append((a,b,wt/max(1,len(ends)-1)))

    def crosses(a,b,c,d):
        def orient(a,b,c):return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
        return (orient(a,b,c)*orient(a,b,d)<-1e-8 and orient(c,d,a)*orient(c,d,b)<-1e-8)
    out=[]
    for ra in sorted(m['o'][root]):
      for style in range(2):
        pos={root:(*center(frame),ra)}
        rb,_,rows=realised(m,root,pos[root]); boxes={root:rb};rc=center(rb)
        pc={(p['ref'],str(p['pin'])):p['xy'] for p in rows}
        def rank(r):
            ll=links.get(r,[]); connected=sum(w for a,b,w in mat if (a[0]==r and b in pc) or (b[0]==r and a in pc))
            return (0 if len({x[2] for x in ll})>=2 and len(m['parts'][r]['pins'])==2 else 1 if len(m['parts'][r]['pins'])==2 and ll else 2 if ll else 3,
                    -len(ll),-connected,(r if not style else tuple(-ord(c) for c in r)))
        pending=set(m['parts'])-{root}
        while pending:
            r=min(pending,key=rank); pending.remove(r)
            active=[]
            for a,b,w in mat:
                if a[0]==r and b in pc:active.append((a[1],b,pc[b],w))
                elif b[0]==r and a in pc:active.append((b[1],a,pc[a],w))
            if not active:break
            total=sum(w for _,_,_,w in active); aim=tuple(sum(q[i]*w for _,_,q,w in active)/total for i in (0,1))
            prior=[(a,b,n) for a,b,n in allpairs if a in pc and b in pc]
            L=links.get(r,[])
            side=None
            if L:
                a0=[pc[(root,pin)] for _,pin,n in L];target=tuple(sum(i)/len(i) for i in zip(*a0)); vec=((target[0]-rc[0])/(rb[2]-rb[0]),(target[1]-rc[1])/(rb[3]-rb[1]));axis=max((0,1),key=lambda i:abs(vec[i]))
                if abs(vec[axis])>.15:side=(axis,1 if vec[axis]>0 else -1)
            best=None
            for ang,v in m['o'][r].items():
                b=v['box'];pad={str(p['pin']):p['xy'] for p in v['pads']}
                if len(pad)!=len(v['pads']) or any(i not in pad for i,_,_,_ in active):continue
                xx={aim[0]-center(b)[0]};yy={aim[1]-center(b)[1]}
                for pin,_,xy,w in active:
                    xx.add(xy[0]-pad[pin][0]);yy.add(xy[1]-pad[pin][1])
                for q in boxes.values():
                    xx.update((q[0]-sp-b[2],q[2]+sp-b[0]));yy.update((q[1]-sp-b[3],q[3]+sp-b[1]))
                # Geometric constraint positions: no project coordinates or reference placement.
                if r in m['ports']:
                    xx.update((frame[0]+edge-b[0],frame[2]-edge-b[2]));yy.update((frame[1]+edge-b[1],frame[3]-edge-b[3]))
                for x,y in itertools.product(sorted(xx),sorted(yy)):
                    z=(x+b[0],y+b[1],x+b[2],y+b[3])
                    if not inside(z,frame,edge) or any(gap(z,q)<sp-1e-6 for q in boxes.values()):continue
                    if side:
                        axis,sgn=side
                        if sgn>0 and z[axis]<rb[axis+2]+sp-1e-6:continue
                        if sgn<0 and z[axis+2]>rb[axis]-sp+1e-6:continue
                    xy={pin:(q[0]+x,q[1]+y) for pin,q in pad.items()}
                    sc=sum(w*math.dist(xy[pin],pt) for pin,_,pt,w in active)
                    involved=[(xy[a[1]],pc[b],n) if a[0]==r else (xy[b[1]],pc[a],n) for a,b,n in allpairs if (a[0]==r and b in pc) or (b[0]==r and a in pc)]
                    crossing=sum(crosses(a,b,pc[c],pc[d]) for a,b,n in involved for c,d,n2 in prior if n!=n2)
                    crossing+=sum(crosses(a,b,c,d) for (a,b,n),(c,d,n2) in itertools.combinations(involved,2) if n!=n2)
                    sc+=crossing*100
                    if r in m['ports']:
                        off=min(z[0]-frame[0],z[1]-frame[1],frame[2]-z[2],frame[3]-z[3])-edge
                        sc+= (.08 if not style else .35)*max(0,off)
                    key=(round(sc,6),ang,x,y)
                    if best is None or key<best[0]:best=(key,(x,y,ang),z,xy)
            if best is None:break
            _,pos[r],boxes[r],xy=best
            pc.update({(r,k):v for k,v in xy.items()})
        if len(pos)==len(m['parts']) and all(pos!=old for old in out):out.append(pos)
    return out[:limit]
