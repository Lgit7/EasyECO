"""Bound differential-input RC rows for one IC.

Each row is discovered from exact IC/capacitor/resistor/terminal pin incidence
AND explicit current-project critical pairs. No analog accuracy or matching
claim; actual route, physical return and independent electrical gates remain.
"""
import itertools,math,re
from collections import defaultdict


def infer(m,rules,policy):
    if m['fixed'] or m.get('static_mechanical') or m.get('mechanical_axis') or any(p.get('kind')=='side' for p in m['ports'].values()):return None
    parts=m['parts'];known=set(m['known']);signal=known-set(m['supply'])
    roots=[r for r in parts if re.fullmatch(r'(U|IC)\d+',r,re.I)]
    if len(roots)!=1:return None
    root=roots[0];ground=set(m['ground'])
    if parts[root]['layerId']!=1:return None
    exact={(q['net'],frozenset((tuple(q['from']),tuple(q['to'])))) for q in policy.get('critical_pairs',[])}
    def pin(r,n):
        pp=[str(p) for p,v in parts[r]['pins'].items() if v==n]
        return pp[0] if len(pp)==1 else None
    def witness(n,a,b):
        return pin(a,n) is not None and pin(b,n) is not None and (n,frozenset(((a,pin(a,n)),(b,pin(b,n))))) in exact
    groups=[];used={root}
    for cap in sorted(parts):
        ns=set(parts[cap]['pins'].values())
        if not re.fullmatch(r'C\d+',cap) or len(parts[cap]['pins'])!=2 or len(ns)!=2 or not ns<=signal:continue
        if not all(witness(n,root,cap) for n in ns):continue
        branches=[]
        for n in sorted(ns):
            peers=set(m['peers'].get(n,[]))-{root,cap}
            if len(peers)!=1:break
            r=next(iter(peers));rn=set(parts[r]['pins'].values())
            if not re.fullmatch(r'R\d+',r) or len(parts[r]['pins'])!=2 or len(rn)!=2 or not witness(n,cap,r):break
            raw=next(iter(rn-{n}))
            if raw not in signal:break
            rr=set(m['peers'].get(raw,[]))-{r}
            if len(rr)!=1:break
            j=next(iter(rr))
            if m['ports'].get(j,{}).get('kind')!='vertical' or not witness(raw,j,r):break
            branches.append(dict(net=n,res=r,raw=raw,port=j))
        if len(branches)!=2 or branches[0]['port']!=branches[1]['port']:continue
        port=branches[0]['port'];pn=set(parts[port]['pins'].values())&known
        if pn!={x['raw'] for x in branches}|(pn&ground):continue
        rs={cap,port,*[x['res'] for x in branches]}
        if used&rs or any(parts[r]['layerId']!=1 for r in rs):return None
        used.update(rs);groups.append(dict(cap=cap,port=port,branches=branches))
    if len(groups)<2 or len(groups)>8:return None
    return dict(root=root,groups=groups,refs=used)


def bound_bypass(m,policy):
    """Explicit single-peer capacitor pin ownership, not shared-rail guessing."""
    result={};parts=m['parts']
    for r,p in parts.items():
        if not re.fullmatch(r'C\d+',r) or len(p['pins'])!=2 or not set(p['pins'].values())&set(m['ground']):continue
        found={}
        for row in policy.get('critical_pairs',[]):
            a,b=tuple(row['from']),tuple(row['to']);net=row['net']
            if b[0]==r:a,b=b,a
            if a[0]!=r or not re.fullmatch(r'(U|IC)\d+',b[0]) or b[0] not in parts:continue
            if p['pins'].get(a[1])!=net or parts[b[0]]['pins'].get(b[1])!=net or net not in m['known']:continue
            found.setdefault(a[1],set()).add((b[0],b[1],net))
        if set(found)!=set(p['pins']) or any(len(q)!=1 for q in found.values()):continue
        exact=[(pin,*next(iter(rows))) for pin,rows in sorted(found.items())]
        if len({q[1] for q in exact})==1:result[r]=exact
    return result


def place_bypass(m,pos,frame,edge,spacing,policy):
    from skill_layout_stage import realised,inside,gap,center
    pos=dict(pos);boxes={r:realised(m,r,p)[0] for r,p in pos.items()}
    bound=bound_bypass(m,policy)
    items=sorted(bound.items(),key=lambda x:(not any(n not in m['supply'] for _,_,_,n in x[1]),x[0]))
    for r,pairs in items:
        root=pairs[0][1]
        if r in pos or root not in pos:continue
        rootpad=realised(m,root,pos[root])[2]
        target={}
        for pin,peer,peerpin,net in pairs:
            rr=[p['xy'] for p in rootpad if p['pin']==peerpin and p['net']==net]
            if len(rr)!=1:break
            target[pin]=rr[0]
        if len(target)!=2:continue
        aim=tuple(sum(z)/2 for z in zip(*target.values()))
        best=None
        for a,v in m['o'][r].items():
            b=v['box'];cx,cy=center(b)
            xx={aim[0]-cx};yy={aim[1]-cy}
            for pp in v['pads']:
                if pp['pin'] in target:
                    x,y=target[pp['pin']];xx.add(x-pp['xy'][0]);yy.add(y-pp['xy'][1])
            for q in boxes.values():
                xx.update((q[0]-b[0],q[2]-b[2],q[2]+spacing-b[0],q[0]-spacing-b[2]))
                yy.update((q[1]-b[1],q[3]-b[3],q[3]+spacing-b[1],q[1]-spacing-b[3]))
            xx=sorted(xx,key=lambda x:abs(x+cx-aim[0]))[:16];yy=sorted(yy,key=lambda y:abs(y+cy-aim[1]))[:16]
            for x,y in itertools.product(xx,yy):
                z,_,pp=realised(m,r,(x,y,a))
                if not inside(z,frame,edge) or any(gap(z,q)<spacing-1e-6 for q in boxes.values()):continue
                score=sum(math.dist(p['xy'],target[p['pin']]) for p in pp if p['pin'] in target)
                key=(score,a,x,y)
                if best is None or key<best[0]:best=(key,(x,y,a),z)
        if best is None:continue
        _,pos[r],boxes[r]=best
    return pos


def variants(m,frame,edge,spacing,rules,policy,graph=None,limit=8):
    from skill_layout_stage import realised,inside,gap,center,pack
    g=graph or infer(m,rules,policy)
    if not g:return []
    root=g['root'];out=[]
    def getpad(r,a,n):
        pp=[p for p in m['o'][r][a]['pads'] if p['net']==n]
        if len(pp)!=1:raise ValueError('nonunique differential pad')
        return pp[0]['xy']
    for a in sorted(m['o'][root]):
      try:
        z=m['o'][root][a]['box'];c=center(z)
        sides=[]
        for ch in g['groups']:
            pts=[getpad(root,a,b['net']) for b in ch['branches']]
            # Exact same-row pins. Reject ambiguous corner/cross-side groups.
            if abs(pts[0][0]-pts[1][0])<1e-5:axis=0
            elif abs(pts[0][1]-pts[1][1])<1e-5:axis=1
            else:raise ValueError('cross-row pair')
            val=pts[0][axis]-c[axis]
            if abs(val)<(z[axis+2]-z[axis])*.15:raise ValueError('not on physical side')
            sign=1 if val>0 else -1
            sides.append((axis,sign))
        if len(set(sides))!=1:continue
        axis,sign=sides[0];tan=1-axis
        def proj(p):return (p[tan],sign*p[axis])
        def unproj(p):
            res=[0.,0.];res[tan]=p[0];res[axis]=sign*p[1];return tuple(res)
        def rect(b):
            v=[proj(p) for p in ((b[0],b[1]),(b[0],b[3]),(b[2],b[1]),(b[2],b[3]))]
            return min(x for x,y in v),min(y for x,y in v),max(x for x,y in v),max(y for x,y in v)
        f=rect(frame);rootbox=rect(z);n=len(g['groups'])
        chans=[]
        for ch in g['groups']:
            branches=sorted(ch['branches'],key=lambda b:proj(getpad(root,a,b['net']))[0])
            cap=ch['cap'];port=ch['port']
            # Capacitor pad order must match the real IC pair, no crossing built in.
            cas=[ca for ca in m['o'][cap] if proj(getpad(cap,ca,branches[0]['net']))[0]<proj(getpad(cap,ca,branches[1]['net']))[0] and abs(proj(getpad(cap,ca,branches[0]['net']))[1]-proj(getpad(cap,ca,branches[1]['net']))[1])<1e-5]
            if len(cas)!=1:raise ValueError('ambiguous capacitor axis')
            ca=cas[0];cb=rect(m['o'][cap][ca]['box']);rs={}
            for br in branches:
                r=br['res']
                ra=[u for u in m['o'][r] if proj(getpad(r,u,br['net']))[1]<proj(getpad(r,u,br['raw']))[1] and abs(proj(getpad(r,u,br['net']))[0]-proj(getpad(r,u,br['raw']))[0])<1e-5]
                if len(ra)!=1:raise ValueError('ambiguous series orientation')
                u=ra[0];rs[r]=(u,rect(m['o'][r][u]['box']))
            # Vertical ports keep original authorized angle, but actual two
            # signal terminals must be along the tangential axis.
            pa=m['parts'][port]['angle'] or 0
            p0,p1=[proj(getpad(port,pa,x['raw'])) for x in branches]
            if abs(p0[1]-p1[1])>1e-5:raise ValueError('port contact axis incompatible')
            pb=rect(m['o'][port][pa]['box'])
            chans.append(dict(branches=branches,cap=cap,cap_angle=ca,cap_box=cb,res=rs,port=port,port_angle=pa,port_box=pb,port_contact_mean=(p0[0]+p1[0])/2,root_axis=sum(proj(getpad(root,a,b['net']))[0] for b in branches)/2))
        chans.sort(key=lambda c:c['root_axis'])
        # Three distinct real pitch/margin alternatives. Preserve exact frame.
        cp=max(c['cap_box'][2]-c['cap_box'][0] for c in chans)+spacing
        rw=max(v[1][2]-v[1][0] for c in chans for v in c['res'].values())
        rp=2*rw+2*spacing
        jp=max(c['port_box'][2]-c['port_box'][0] for c in chans)+spacing
        for factor,extra,offset in itertools.product((1.,1.2),(0.,.5),(-.3,.15)):
          for phase in (0,1):
            root_t=(f[0]+f[2])/2+offset*(f[2]-f[0])*.25
            root_v=(f[1]+f[3])/2
            cap_v=root_v+rootbox[3]+spacing*(1+extra)
            cap_end=cap_v+max(c['cap_box'][3]-c['cap_box'][1] for c in chans)
            r_v=cap_end+spacing*(1+extra)
            r_end=r_v+max(v[1][3]-v[1][1] for c in chans for v in c['res'].values())
            j_v=r_end+spacing*(2+extra)
            pos={root:(*unproj((root_t,root_v)),a)}
            # Boundary centres along tangent, ordered according to actual IC pins.
            for i,ch in enumerate(chans):
                c=ch['cap'];cb=ch['cap_box'];ca=ch['cap_angle']
                mean=sum(proj(getpad(c,ca,b['net']))[0] for b in ch['branches'])/2
                cu=root_t+(i-(n-1)/2)*cp*factor-mean
                pos[c]=(*unproj((cu,cap_v-cb[1])),ca)
                for j,b in enumerate(ch['branches']):
                    r=b['res'];ra,rb=ch['res'][r]
                    target=root_t+(i-(n-1)/2)*rp*factor+(j-.5)*(rw+spacing)
                    rt=target-proj(getpad(r,ra,b['net']))[0]
                    pos[r]=(*unproj((rt,r_v-rb[1])),ra)
                p=ch['port'];pb=ch['port_box'];pa=ch['port_angle']
                pt=root_t+(i-(n-1)/2)*jp*factor-ch['port_contact_mean']
                pos[p]=(*unproj((pt,j_v-pb[1])),pa)
            bb={r:realised(m,r,p)[0] for r,p in pos.items()}
            if not all(inside(x,frame,edge) for x in bb.values()) or any(gap(x,y)<spacing-1e-6 for x,y in itertools.combinations(bb.values(),2)):continue
            # Decoupling and remaining actual branches are placed using existing
            # electrical objective; analog input row not moved afterwards.
            # Both ordinary residual packing and exact pin-owned bypass
            # placement are genuine alternatives; retain a legal baseline.
            for fixed in (pos,place_bypass(m,pos,frame,edge,spacing,policy)):
                try:full=pack(dict(m,fixed=fixed),frame,phase,edge,spacing)
                except ValueError:continue
                if full not in out:out.append(full)
                if len(out)>=limit:return out
      except (KeyError,ValueError,TypeError,StopIteration):continue
    return out
