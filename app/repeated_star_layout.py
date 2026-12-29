"""Independent repeated-star placement candidates from actual pin incidence.

Only isomorphic same-footprint stars are recognized. Shared passive loads may
be allocated to physical lanes only when exactly interchangeable and balanced;
this is NOT evidence of a specific decoupling role or current rating. Geometry
is mil; ordinary layout, routing and native acceptance gates remain unchanged.
"""
from collections import defaultdict
import itertools, math, re


def infer(m,rules):
    parts=m['parts']; known=set(m['known'])
    try:
        from bom import inventory
        material=m.get('repeat_material')
        if material is None:material=inventory(m['index'])
    except (KeyError,ValueError,OSError):return None
    def material_key(r):
        row=material.get(r,{})
        # Device UUID is instance-specific. Match the actual manufacturer's
        # part, footprint/values and assembly state instead of the UUID.
        if not row.get('Manufacturer Part') or not row.get('Manufacturer'):return None
        return tuple(str(row.get(k) or '') for k in ('Manufacturer','Manufacturer Part','Value','Supplier Part','DNP','Add into BOM'))
    if any(material_key(r) is None for r in parts):return None
    shared=set(m['supply'])|{p['net'] for p in rules.get('power_copper_plan',[]) if p.get('net') in known}
    active=[r for r in sorted(parts) if re.fullmatch(r'(U|IC)\d+',r,re.I)]
    if len(active)<2 or len(active)>8 or m['fixed'] or m.get('static_mechanical') or m.get('mechanical_axis'):return None
    if any(p.get('kind')=='side' for p in m['ports'].values()):return None
    by={}
    for r in active:
        sig=(m['visual']['footprint_bindings'][r],parts[r]['layerId'],tuple(sorted(m['o'][r])),material_key(r))
        by.setdefault(sig,[]).append(r)
    # No re-packing a mixture based on merely partial similarity.
    if len(by)!=1:return None
    roots=next(iter(by.values())); rolemaps=[];used=set(roots)
    # Every signal incidence in each complete star must be distinct from all
    # other roots, and every peer must have exactly the same normalized graph.
    rootnets={r:{n for n in parts[r]['pins'].values() if n in known-shared} for r in roots}
    if any(rootnets[a]&rootnets[b] for a,b in itertools.combinations(roots,2)):return None
    if any(not x for x in rootnets.values()):return None
    def footprint(r):
        return (m['visual']['footprint_bindings'][r],parts[r]['layerId'],tuple(sorted(m['o'][r])),m['ports'].get(r,{}).get('kind'),material_key(r))
    for root in roots:
        ns=rootnets[root]; mapping={}
        signal={n:tuple(sorted(str(p) for p,v in parts[root]['pins'].items() if v==n)) for n in ns}
        root_sig=tuple(sorted((str(p),('signal',signal[n]) if n in ns else ('shared',n)) for p,n in parts[root]['pins'].items()))
        mapping[('root',footprint(root),root_sig)]=root
        for ref,component in parts.items():
            if ref in roots:continue
            rn=set(component['pins'].values())&known-shared
            if not (ns&rn):continue
            if ref in used or not rn<=ns:return None
            sig=tuple(sorted((str(p),('signal',signal[n]) if n in ns else ('shared',n)) for p,n in component['pins'].items()))
            key=('peer',footprint(ref),sig)
            if key in mapping:return None
            mapping[key]=ref;used.add(ref)
        if len(mapping)<3:return None
        rolemaps.append(mapping)
    if any(set(q)!=set(rolemaps[0]) for q in rolemaps[1:]):return None
    # Exactly interchangeable, shared-rail, two-pin capacitors, one or more per
    # lane; the netlist does not identify an individual local capacitor owner.
    bins=defaultdict(list)
    for r in sorted(set(parts)-used):
        ns=set(parts[r]['pins'].values())
        if re.fullmatch(r'C\d+',r,re.I) and len(parts[r]['pins'])==2 and ns<=shared and len(ns)==2 and ns&set(m['ground']):
            bins[(footprint(r),tuple(sorted((str(p),n) for p,n in parts[r]['pins'].items())))].append(r)
    for sig,refs in bins.items():
        if len(refs)<len(roots) or len(refs)%len(roots):continue
        per=len(refs)//len(roots)
        for i,root in enumerate(roots):
            for j in range(per):
                rr=refs[i*per+j];rolemaps[i][('shared_passive',sig,j)]=rr
    return dict(roots=roots,lanes=rolemaps,shared=shared)


def candidates(m,frame,edge,spacing,rules,graph=None,limit=8):
    from skill_layout_stage import realised, gap, inside, center, pack
    graph=graph or infer(m,rules)
    if graph is None:return []
    lanes=graph['lanes']; root=graph['roots'][0];template=lanes[0];shared=graph['shared']
    allref=set(r for q in lanes for r in q.values())
    out=[]
    for rootangle in sorted(m['o'][root]):
      for extra in (0.,.5,1.2):
        pos={root:(0.,0.,rootangle)}
        boxes={root:realised(m,root,pos[root])[0]}
        pads={root:realised(m,root,pos[root])[2]}
        rootbox=boxes[root]
        def direct(r):
            ns=(set(m['parts'][r]['pins'].values())-shared)&m['known']
            if ns:return ns
            return (set(m['parts'][r]['pins'].values())&shared)-set(m['ground'])
        def direction(r):
            rp=[x['xy'] for x in pads[root] if x['net'] in direct(r)]
            if not rp:return None
            x,y=tuple(sum(v)/len(v) for v in zip(*rp))
            cx,cy=center(rootbox);a=(x-cx)/max(1e-6,(rootbox[2]-rootbox[0])/2);b=(y-cy)/max(1e-6,(rootbox[3]-rootbox[1])/2)
            if max(abs(a),abs(b))<.05:return None
            return (0,1 if a>0 else -1) if abs(a)>abs(b) else (1,1 if b>0 else -1)
        def sortkey(r):
            d=direction(r) or (0,0)
            xy=[p['xy'][1-d[0]] for p in pads[root] if p['net'] in direct(r)]
            # Place small branches before terminal headers, so the connector
            # does not occupy the first short pad escape slots.
            return (r in m['ports'],d,sum(xy)/len(xy) if xy else 0,r)
        legal=True
        for r in sorted((q for q in template.values() if q!=root),key=sortkey):
            side=direction(r)
            if side is None:legal=False;break
            axis,sign=side;ns=direct(r)
            matched={n:[p['xy'] for q in pos for p in pads[q] if p['net']==n] for n in ns}
            target=[v for pts in matched.values() for v in pts]
            aim=tuple(sum(v)/len(v) for v in zip(*target))
            best=None
            for a,v in m['o'][r].items():
                b=v['box'];w=b[2]-b[0];h=b[3]-b[1]
                # Target exact pad offsets plus aligned legal bounding-box slots.
                xx={aim[0]-center(b)[0]}; yy={aim[1]-center(b)[1]}
                for p in v['pads']:
                    for x,y in matched.get(p['net'],[]):
                        xx.add(x-p['xy'][0]);yy.add(y-p['xy'][1])
                for z in boxes.values():
                    xx.update((z[0]-b[0],z[2]-b[2],z[2]+spacing-b[0],z[0]-spacing-b[2]))
                    yy.update((z[1]-b[1],z[3]-b[3],z[3]+spacing-b[1],z[1]-spacing-b[3]))
                # Reserve a little extra in some genuine alternative lanes.
                if axis==0:
                    xx.add(rootbox[2]+spacing*(1+extra)-b[0] if sign>0 else rootbox[0]-spacing*(1+extra)-b[2])
                else:
                    yy.add(rootbox[3]+spacing*(1+extra)-b[1] if sign>0 else rootbox[1]-spacing*(1+extra)-b[3])
                for x,y in itertools.product(xx,yy):
                    z,_,pp=realised(m,r,(x,y,a))
                    if (z[axis]<rootbox[axis+2]+spacing*(1+extra)-1e-6 if sign>0 else z[axis+2]>rootbox[axis]-spacing*(1+extra)+1e-6):continue
                    if any(gap(z,q)<spacing-1e-6 for q in boxes.values()):continue
                    # Actual pin-pair span (not component centroid) within the
                    # correct side; if multiple endpoints exist prefer the
                    # direct root and nearby branch instead of a crossing.
                    value=sum(sum(math.dist(p['xy'],v) for v in matched[p['net']])/len(matched[p['net']])
                              for p in pp if p['net'] in matched and matched[p['net']])
                    value+=.07*math.dist(center(z),aim)
                    # Same-role passive directions are encouraged only after
                    # legal spacing and real span evaluation.
                    similar=[q for q in pos if q!=root and direction(q)==side and q not in m['ports'] and m['visual']['footprint_bindings'][q]==m['visual']['footprint_bindings'][r]]
                    if similar:
                        value+=.1*min(abs(center(z)[axis]-center(boxes[q])[axis]) for q in similar)
                        value+=sum(2. for q in similar if pos[q][2]!=a)
                    key=(value,a,x,y)
                    if best is None or key<best[0]:best=(key,(x,y,a),z,pp)
            if not best:legal=False;break
            _,pos[r],boxes[r],pads[r]=best
        if not legal:continue
        bb=(min(v[0] for v in boxes.values()),min(v[1] for v in boxes.values()),max(v[2] for v in boxes.values()),max(v[3] for v in boxes.values()))
        for axis in (0,1):
          for spread in (.6,2.):
            dim=bb[axis+2]-bb[axis];pitch=dim+spacing*(1+spread)
            span=dim+(len(lanes)-1)*pitch
            if span>frame[axis+2]-frame[axis]-2*edge:continue
            if bb[3-axis]-bb[1-axis]>frame[3-axis]-frame[1-axis]-2*edge:continue
            trial={}
            for i,lane in enumerate(lanes):
                z=[(frame[k]+frame[k+2]-bb[k]-bb[k+2])/2 for k in (0,1)]
                z[axis]+=(i-(len(lanes)-1)/2)*pitch
                for role,q in lane.items():
                    x,y,a=pos[template[role]]
                    if a not in m['o'][q]:legal=False;break
                    trial[q]=(x+z[0],y+z[1],a)
            if not legal or set(trial)!=allref:continue
            body={r:realised(m,r,p)[0] for r,p in trial.items()}
            if not all(inside(v,frame,edge) for v in body.values()) or any(gap(a,b)<spacing-1e-6 for a,b in itertools.combinations(body.values(),2)):continue
            # Ordinary pack places only the remaining genuinely shared refs;
            # repeated lanes are frozen for this alternative.
            try:trial=pack(dict(m,fixed=trial),frame,int(extra*2),edge,spacing)
            except ValueError:continue
            if all(trial!=v for v in out):out.append(trial)
            if len(out)>=limit:return out
    return out


def measure(m,pos,graph):
    """Exact translated-role spread; cannot claim return, routes or approval."""
    if graph is None:return {'status':'not_applicable','penalty_mm':0.}
    lanes=graph['lanes'];roots=graph['roots'];rows=[]
    for role,first in lanes[0].items():
        offsets=[(pos[q[role]][0]-pos[r][0],pos[q[role]][1]-pos[r][1]) for q,r in zip(lanes,roots)]
        delta=max((math.dist(a,b) for a,b in itertools.combinations(offsets,2)),default=0)*.0254
        mismatch=len({pos[q[role]][2] for q in lanes})-1
        rows.append(dict(refs=[q[role] for q in lanes],offset_spread_mm=delta,orientation_mismatch=mismatch))
    return dict(status='geometry_only',rows=rows,penalty_mm=sum(r['offset_spread_mm']+r['orientation_mismatch'] for r in rows))
