"""Read-only source, force staged copies, measure real pad geometry and bounded critical path trials.
Not an EDA DRC, EM, physical-assembly or release certification.
"""
from pathlib import Path
from collections import defaultdict
import hashlib, json, math, re, shutil, itertools
from types import SimpleNamespace

MM=.0254
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def dist(a,b): return math.dist(a,b)
def union(bb): return min(x[0] for x in bb),min(x[1] for x in bb),max(x[2] for x in bb),max(x[3] for x in bb)
def shift(b,x,y): return b[0]+x,b[1]+y,b[2]+x,b[3]+y
def center(b): return (b[0]+b[2])/2,(b[1]+b[3])/2
def gap(a,b): return math.hypot(max(0,a[0]-b[2],b[0]-a[2]),max(0,a[1]-b[3],b[1]-a[3]))
def inside(b,f,e=0): return min(b[0]-f[0],b[1]-f[1],f[2]-b[2],f[3]-b[3]) >= e-1e-6
def rot(x,y,a):
    q=math.radians(a);return (x*math.cos(q)-y*math.sin(q),x*math.sin(q)+y*math.cos(q))
def netvalid(n): return bool(n) and n.upper() not in ('NC','N/C') and not n.startswith('NoNet')
def rect(q,w=0): b=q.boundingRect();return b.left()-w,-b.bottom()-w,b.right()+w,-b.top()+w
def bboxdelta(b,f): return min(b[0]-f[0],b[1]-f[1],f[2]-b[2],f[3]-b[3])
def isport(r): return bool(re.match(r'^(CN|J|H|USB|CON|P|MH|SW|KEY)\d',r,re.I))
def ispassive(r): return bool(re.match(r'^(R|C|L|FB)\d',r,re.I))
def get_board(index):
    from pcb_review import inspect_project
    return Path(inspect_project(index)[2])

def electrical_identity(parts,footprints):
    return hashlib.sha256(json.dumps({r:{'pins':p['pins'],'footprint':footprints[r]} for r,p in parts.items()},sort_keys=True,ensure_ascii=False).encode('utf8')).hexdigest()

def model(index,context):
    from native import read
    from edit import Document
    from pcb_visual import collect_visual, pad_meta
    from pcb_visual_graphics import instance_transform,geometry_path,pad_shape,hole_shape
    from schematic_plan import reference
    pcb=get_board(index);doc=Document(pcb,'PCB');parts=read(pcb)['parts']
    visual,libs=collect_visual(pcb,parts)
    if visual['missing_footprints']: raise ValueError('missing physical footprints '+str(visual['missing_footprints']))
    ref=reference(index,parts);rules=context.get('rules',{});policy=context.get('policy',{})
    known={n for p in parts.values() for n in p['pins'].values() if netvalid(n) and n not in ref['blocked']}
    ground=[n for n in policy.get('ground',[]) if n in known]
    if not ground and 'GND' in known: ground=['GND']
    supply=set(ground)|{n for n in known if re.match(r'^(\+|-|V(?:CC|DD|SS|EE|BUS)|[0-9]+V)',n,re.I)}
    peers=defaultdict(list)
    for r,p in parts.items():
        for n in set(p['pins'].values())&known: peers[n].append(r)
    groups={};owner={}
    for g,rs in ref['groups'].items():
        for r in rs:
            if r not in parts: continue
            anchors=[q for q in parts if q!=r and re.match(r'^(U|IC)\d',q)]
            if ispassive(r):
                scored=[(sum(1/max(1,len(peers[n])-1) for n in set(parts[r]['pins'].values())&set(parts[q]['pins'].values())&known-supply),q) for q in anchors]
                best=max(scored,default=(0,g))
                if best[0]>0: g2=best[1]
                else: g2=g
            else:g2=g
            owner[r]=g2;groups.setdefault(g2,[]).append(r)
    for r in parts.keys()-owner.keys(): owner[r]=r;groups[r]=[r]
    links=rules.get('functional_links',{})
    if links and rules.get('functional_links_binding')!=electrical_identity(parts,visual['footprint_bindings']):raise ValueError('functional link evidence stale binding')
    for r,link in links.items():
        if r not in parts or link.get('peer') not in parts or link.get('peer')==r or link.get('net') not in set(parts[r]['pins'].values())&set(parts[link['peer']]['pins'].values())&known or not link.get('evidence'):
            raise ValueError('functional link must bind same real net and peer '+r)
    orientations={};fixed={};ports={};missing=[]
    for r,p in parts.items():
        cid=None
        try:cid,c=doc.target(r)
        except ValueError: fixed[r]=(p['x'],p['y'],p['angle'] or 0);c={}
        if c.get('groupId') or any(t=='ATTR' and o and o.get('parentId')==cid and o.get('locked') for _,t,_,o in doc.rows):fixed[r]=(p['x'],p['y'],p['angle'] or 0)
        fp=visual['footprint_bindings'][r]
        rule=rules.get('connectors',{}).get(r)
        if rule:
            if rule.get('footprint')!=fp or not rule.get('evidence') or rule.get('kind') not in ('side','vertical'):
                raise ValueError('connector rule must bind actual footprint and evidence: '+r)
            ports[r]=rule
        elif isport(r): missing.append(r)
        allowed=[p['angle'] or 0]
        if ispassive(r) and r not in fixed: allowed=sorted({(p['angle']+a)%360 for a in (0,90,180,270)})
        elif rule and rule['kind']=='side' and r not in fixed: allowed=sorted({(p['angle']+a)%360 for a in (0,90,180,270)})
        if rules.get('rotate_components') and r not in fixed and not isport(r):allowed=sorted({(p['angle']+a)%360 for a in (0,90,180,270)})
        choices={}
        for a in allowed:
            tr=instance_transform(dict(p,x=0,y=0,angle=a))
            bbs=[];padbbs=[];pads=[]
            for pid,pad in libs[fp].items():
                meta=pad_meta(pid,pad,r,p)
                shape=tr.map(pad_shape(meta))
                bb=rect(shape);bbs.append(bb);padbbs.append(bb)
                hole=hole_shape(meta)
                if not hole.isEmpty():
                    hb=rect(tr.map(hole));bbs.append(hb);padbbs.append(hb)
                q=tr.map(__import__('PyQt6.QtCore',fromlist=['QPointF']).QPointF(meta['x'],-meta['y']))
                layers=(1,2) if meta['layer']==12 else (meta['layer'],)
                pads.append(dict(ref=r,pin=meta['pin'],net=meta['net'],xy=(q.x(),-q.y()),box=bb,layers=layers))
            for v in visual['footprints'][fp]:
                if v.get('category') in ('body','silk','hole'):
                    bbs.append(rect(tr.map(geometry_path(v)),v.get('width',0)/2))
            choices[a]=dict(box=union(bbs),padbox=union(padbbs),pads=pads)
        orientations[r]=choices
    frame=None
    outlines=[o for _,t,i,o in doc.rows if t=='POLY' and o and o.get('polyType')=='BOARD_OUTLINE']
    if outlines:
        p=outlines[0]['path']
        if len(outlines)!=1 or p[:1]!=['R'] or len(p)<5 or any(p[5:]):raise ValueError('complex/rounded outline requires exact mechanical geometry; no bounding-box substitution')
        frame=(p[1],p[2]-p[4],p[1]+p[3],p[2])
        for r in missing:fixed[r]=(parts[r]['x'],parts[r]['y'],parts[r]['angle'] or 0)
    from edit import geometry
    hasp=any(t=='POUR' and o for _,t,_,o in doc.rows)
    if any(geometry(t,o) and (t!='POURED' or hasp) for _,t,_,o in doc.rows):
        raise ValueError('existing active copper/regions protected: this global placement tool will not move them')
    return dict(index=index,pcb=pcb,parts=parts,o=orientations,groups=groups,owner=owner,peers=peers,known=known,
                ground=ground,supply=supply,ports=ports,missing=missing,fixed=fixed,frame=frame,reference=ref,visual=visual,links=links)

def realised(m,r,pos):
    x,y,a=pos;o=m['o'][r][a]
    return shift(o['box'],x,y),shift(o['padbox'],x,y),[dict(p,xy=(p['xy'][0]+x,p['xy'][1]+y),box=shift(p['box'],x,y)) for p in o['pads']]
def side_opening(m,r,pos,frame,edge):
    rule=m['ports'].get(r,{})
    if rule.get('kind')!='side': return None
    x,y,a=pos
    front=rule.get('front_mil');direction=rule.get('direction')
    if len(front or [])!=2 or len(direction or [])!=2 or not all(math.isfinite(v) for v in front+direction):raise ValueError('invalid mechanical vector '+r)
    dx,dy=rot(*direction,a);fx,fy=rot(*front,a);fx+=x;fy+=y
    if abs(dx)>=abs(dy) and abs(dy)<1e-5: wall='right' if dx>0 else 'left'; offset=frame[2]-fx if dx>0 else fx-frame[0]; axis=fy
    elif abs(dx)<1e-5:wall='top' if dy>0 else 'bottom';offset=frame[3]-fy if dy>0 else fy-frame[1];axis=fx
    else:return None
    if wall not in rule.get('edges',['left','right','top','bottom']): return None
    if not (-rule.get('overhang_mil',0)-1e-5<=offset<=rule.get('recess_mil',0)+1e-5):return None
    b,pb,_=realised(m,r,pos)
    if not inside(pb,frame,rule.get('pad_edge_mil',edge)):return None
    depth=rule.get('mating_keepout_mil',0)
    if depth<0:raise ValueError('negative mating keepout')
    if wall=='left':corridor=(frame[0],b[1]-edge,max(frame[0]+depth,fx),b[3]+edge)
    elif wall=='right':corridor=(min(frame[2]-depth,fx),b[1]-edge,frame[2],b[3]+edge)
    elif wall=='top':corridor=(b[0]-edge,min(frame[3]-depth,fy),b[2]+edge,frame[3])
    else:corridor=(b[0]-edge,frame[1],b[2]+edge,max(frame[1]+depth,fy))
    return dict(edge=wall,offset_mm=offset*MM,pad_edge_mm=bboxdelta(pb,frame)*MM,corridor=list(corridor),evidence=rule['evidence'])
def choose_frames(m,rules):
    if m['frame']:return [m['frame']]*3
    size=rules.get('board_mm')
    if size:
        w,h=[float(x)/MM for x in size];return [(0,-h,w,0)]*3
    area=sum((b['box'][2]-b['box'][0]+75)*(b['box'][3]-b['box'][1]+75) for b in [next(iter(o.values())) for o in m['o'].values()])
    return [(0,-math.ceil(math.sqrt(area/f)*1.18*MM)/MM,math.ceil(math.sqrt(area*f)*1.18*MM)/MM,0) for f in (1.3,1.65,1.05)]

def pack(m,frame,style,edge,spacing):
    left,bottom,right,top=frame;W=right-left;H=top-bottom
    pos=dict(m['fixed']);bounds={r:realised(m,r,p)[0] for r,p in pos.items()};corridors={}
    groups=list(m['groups'])
    # Real net graph drives group order. Different seeds change functional adjacency and physical orientation.
    def weight(g,h):
        a=set(m['groups'][g]);b=set(m['groups'][h])
        return sum(1/max(1,len(rs)-1) for n,rs in m['peers'].items() if n not in m['supply'] and a&set(rs) and b&set(rs))
    ordered=[]
    if groups:ordered=[sorted(groups)[(style*max(1,len(groups)//3))%len(groups)]]
    while len(ordered)<len(groups):
        ordered.append(max((g for g in groups if g not in ordered),key=lambda g:(weight(g,ordered[-1]),g)))
    nx=max(1,math.ceil(math.sqrt(len(groups)*W/H)));ny=max(1,math.ceil(len(groups)/nx))
    goals={g:(left+W*((i%nx)+.5)/nx,top-H*((i//nx)+.5)/ny) for i,g in enumerate(ordered)}
    # Power headers: only actual vertical connectors with all connected pins on supply/ground.
    # Preserve original pad order and orientation; group them along one edge if mechanically feasible.
    power=[r for r in m['ports'] if r not in pos and m['ports'][r]['kind']=='vertical' and set(m['parts'][r]['pins'].values())&m['known'] and (set(m['parts'][r]['pins'].values())&m['known'])<=m['supply']]
    def power_order(r):
        ns=set(m['parts'][r]['pins'].values())&m['known']
        negative=any(n.upper() in ('VEE','VSS') or n.startswith('-') for n in ns)
        return (2 if negative else 0 if ns-set(m['ground']) else 1,r)
    power.sort(key=power_order)
    if len(power)>=2:
        info=[(r,m['parts'][r]['angle'] or 0,m['o'][r][m['parts'][r]['angle'] or 0]) for r in power]
        total=sum(v['box'][2]-v['box'][0] for _,_,v in info)+spacing*(len(info)-1)
        yline=bottom+edge+max(center(v['padbox'])[1]-v['box'][1] for _,_,v in info)
        l=left+(W-total)/2
        row={}
        for r,a,v in info:
            b=v['box'];p=(l-b[0],yline-center(v['padbox'])[1],a);z=realised(m,r,p)[0]
            if not inside(z,frame,edge) or any(gap(z,q)<spacing-1e-6 for q in bounds.values()):row={};break
            row[r]=(p,z);l+=b[2]-b[0]+spacing
        if len(row)==len(power):
            for r,(p,z) in row.items():pos[r]=p;bounds[r]=z
    order=sorted((r for r in m['parts'] if r not in pos),key=lambda r:(0 if m['ports'].get(r,{}).get('kind')=='side' else 1 if r in ordered else 2,ordered.index(m['owner'][r]),r))
    for r in order:
        goal=goals[m['owner'][r]]
        target=[]
        link=m['links'].get(r)
        if link and link['peer'] in pos:target.extend(p['xy'] for p in realised(m,link['peer'],pos[link['peer']])[2] if p['net']==link['net'])
        for n in set(m['parts'][r]['pins'].values())&m['known']-m['supply']:
            for q in m['peers'][n]:
                if q==r or q not in pos:continue
                target.extend(p['xy'] for p in realised(m,q,pos[q])[2] if p['net']==n)
        if target:
            goal=((goal[0]+2*sum(t[0] for t in target)/len(target))/3,(goal[1]+2*sum(t[1] for t in target)/len(target))/3)
        best=None
        for angle,v in m['o'][r].items():
            b=v['box'];rw=b[2]-b[0];rh=b[3]-b[1]
            X={max(left+edge,min(right-edge-rw,goal[0]-rw/2)),left+edge,right-edge-rw};Y={max(bottom+edge,min(top-edge-rh,goal[1]-rh/2)),bottom+edge,top-edge-rh}
            for q in bounds.values():
                X.update([q[0],q[0]-spacing-rw,q[2]+spacing,q[2]-rw]);Y.update([q[1],q[1]-spacing-rh,q[3]+spacing,q[3]-rh])
            rule=m['ports'].get(r,{})
            if rule.get('kind')=='side':
                fx,fy=rot(*rule['front_mil'],angle);dx,dy=rot(*rule['direction'],angle);over=rule.get('overhang_mil',0)
                if dx<-0.99:X={left-over-fx+b[0]}
                elif dx>0.99:X={right+over-fx+b[0]}
                elif dy<-0.99:Y={bottom-over-fy+b[1]}
                elif dy>0.99:Y={top+over-fy+b[1]}
            for l in sorted(X,key=lambda l:abs(l+rw/2-goal[0])):
                if best and abs(l+rw/2-goal[0])>best[0]:break
                for d in sorted(Y,key=lambda d:abs(d+rh/2-goal[1])):
                    p=(l-b[0],d-b[1],angle);box=(l,d,l+rw,d+rh)
                    base=dist(center(box),goal)
                    if best and base>best[0]:break
                    if rule.get('kind')=='side':
                        mechanical=side_opening(m,r,p,frame,edge)
                        if not mechanical:continue
                        z=mechanical['edge'];margins=[l-left,d-bottom,right-box[2],top-box[3]]
                        margins[['left','bottom','right','top'].index(z)]=edge
                        if min(margins)<edge-1e-6:continue
                    elif not inside(box,frame,edge):continue
                    if any(gap(box,q)<spacing-1e-6 for q in bounds.values()):continue
                    if any(gap(box,q)<1e-6 for q in corridors.values()):continue
                    if rule.get('kind')=='side' and any(gap(tuple(mechanical['corridor']),q)<1e-6 for q in bounds.values()):continue
                    score=base
                    if target:
                        # Real pad locations; never align by nominal component centers alone.
                        pp=realised(m,r,p)[2]
                        for n in set(m['parts'][r]['pins'].values())&m['known']-m['supply']:
                            own=[t['xy'] for t in pp if t['net']==n]
                            other=[t['xy'] for q in m['peers'][n] if q in pos for t in realised(m,q,pos[q])[2] if t['net']==n]
                            if own and other:score+=.18*min(dist(a,b) for a in own for b in other)
                    if ispassive(r):
                        # Reward alignment only after clearance; never override a large electrical span.
                        aligned=any(m['owner'].get(q)==m['owner'][r] and ispassive(q) and abs(pos[q][2]-angle)%180<1e-6 and min(abs(center(box)[0]-center(v)[0]),abs(center(box)[1]-center(v)[1]))<2 for q,v in bounds.items())
                        if aligned:score-=min(4,score*.03)
                    if best is None or score<best[0]:best=(score,p,box)
        if best is None:raise ValueError('no legal position for '+r)
        _,pos[r],bounds[r]=best
        if m['ports'].get(r,{}).get('kind')=='side':corridors[r]=tuple(side_opening(m,r,pos[r],frame,edge)['corridor'])
    return pos

def refine(m,frame,pos,pairs,edge,spacing,focus=()):
    """Actual pad-offset local search. Reject overlap and electrical regressions of critical pairs."""
    pos=dict(pos)
    fixed=set(m['fixed'])|set(m['ports'])
    boxes={r:realised(m,r,p)[0] for r,p in pos.items()}
    pads={r:realised(m,r,p)[2] for r,p in pos.items()}
    protected=[tuple(side_opening(m,r,pos[r],frame,edge)['corridor']) for r in m['ports'] if m['ports'][r]['kind']=='side' and side_opening(m,r,pos[r],frame,edge)]
    def electrical(r,newpads):
        score=0
        nets={p['net'] for p in newpads}&m['known']
        for n in nets:
            actual=[p['xy'] for p in newpads if p['net']==n]+[p['xy'] for q in m['peers'][n] if q!=r for p in pads[q] if p['net']==n]
            if len(actual)>1:score+=sum(max(v)-min(v) for v in zip(*actual))
        critical=[]
        for p in pairs:
            a,b=p['from'],p['to']
            if r not in (a[0],b[0]):continue
            pp=newpads if a[0]==r else pads[a[0]];qq=newpads if b[0]==r else pads[b[0]]
            x=next((x['xy'] for x in pp if x['pin']==a[1]),None);y=next((y['xy'] for y in qq if y['pin']==b[1]),None)
            if x and y:critical.append(dist(x,y))
        return score+(6*sum(critical) if r in focus else 0),critical
    for iteration in range(2):
        order=sorted([r for r in pos if r not in fixed],key=lambda r:(-sum(len(m['peers'][n]) for n in set(m['parts'][r]['pins'].values())&m['known']),r),reverse=bool(iteration))
        for r in order:
            if focus and r not in focus:continue
            oldscore,oldcrit=electrical(r,pads[r]);oldpos=pos[r];best=(oldscore,oldpos,boxes[r],pads[r])
            connected=[p['xy'] for n in set(m['parts'][r]['pins'].values())&m['known']-m['supply'] for q in m['peers'][n] if q!=r for p in pads[q] if p['net']==n]
            if not connected:continue
            aim=(sum(x for x,y in connected)/len(connected),sum(y for x,y in connected)/len(connected))
            # Nearby actual obstacles and electrical anchor, sample bounded set of legal slots.
            neighbors=sorted((q for q in boxes if q!=r),key=lambda q:dist(center(boxes[q]),aim))[:12]
            for a,v in m['o'][r].items():
                b=v['box'];w=b[2]-b[0];h=b[3]-b[1]
                xx={oldpos[0]+b[0],aim[0]-w/2,frame[0]+edge,frame[2]-edge-w}
                yy={oldpos[1]+b[1],aim[1]-h/2,frame[1]+edge,frame[3]-edge-h}
                for q in neighbors:
                    l,d,u,t=boxes[q];xx.update((l,u+spacing,l-spacing-w,u-w));yy.update((d,t+spacing,d-spacing-h,t-h))
                xx=sorted(xx,key=lambda l:abs(l+w/2-aim[0]))[:18];yy=sorted(yy,key=lambda d:abs(d+h/2-aim[1]))[:18]
                for l,d in itertools.product(xx,yy):
                    box=(l,d,l+w,d+h)
                    if not inside(box,frame,edge) or any(gap(box,q)<spacing-1e-6 for z,q in boxes.items() if z!=r) or any(gap(box,q)<1e-6 for q in protected):continue
                    p=(l-b[0],d-b[1],a);_,_,pp=realised(m,r,p);score,crit=electrical(r,pp)
                    if any(v>u+1e-6 for u,v in zip(oldcrit,crit)):continue
                    if score < best[0]-1e-6:best=(score,p,box,pp)
                    elif abs(score-best[0])<=1e-6 and ispassive(r):
                        # Equal electrical score: align same-functional actual same-footprint passives.
                        def alignment(z):return sum(min(abs(center(z)[0]-center(boxes[q])[0]),abs(center(z)[1]-center(boxes[q])[1]))<2 for q in neighbors if ispassive(q) and m['owner'][q]==m['owner'][r] and m['visual']['footprint_bindings'][q]==m['visual']['footprint_bindings'][r])
                        if alignment(box)>alignment(best[2]):best=(score,p,box,pp)
            _,pos[r],boxes[r],pads[r]=best
    return pos

def critical(m,policy):
    asked=policy.get('critical_pairs',[])
    nets=policy.get('critical_nets',policy.get('priority',[]))
    if any(n not in m['known'] for n in nets):raise ValueError('critical policy includes unknown/blocked net')
    endpoints=defaultdict(list)
    for r,p in m['parts'].items():
        for pin,n in p['pins'].items():
            if n in m['known']:endpoints[n].append([r,str(pin)])
    if asked:
        for v in asked:
            n=v['net']
            if v['from'] not in endpoints[n] or v['to'] not in endpoints[n] or v['from']==v['to']:raise ValueError('critical endpoints not same verified PCB net')
        return asked
    if not nets:
        nets=[n for n,p in endpoints.items() if len(p)==2 and n not in m['supply'] and m['owner'][p[0][0]]!=m['owner'][p[1][0]]]
    output=[]
    for n in nets[:8]:
        p=endpoints[n]
        if len(p)==2:output.append(dict(net=n,**{'from':p[0],'to':p[1]}))
        elif len(p)>2:
            # Explicitly trial one branch; no assertion of entire multi-terminal net.
            output.append(dict(net=n,**{'from':p[0],'to':p[-1]},branch_only=True))
    return output

def probe(pads,frame,pairs,width,clear,keepouts):
    import shapely
    from shapely.geometry import box,LineString
    from grid_route import search
    routes=[];prior=[]
    area=box(*frame).buffer(-(width/2+clear))
    def finish(a,b,step):
        x,y=a;u,v=b;dx=u-x;dy=v-y;q=min(abs(dx),abs(dy))
        sx=1 if dx>=0 else -1;sy=1 if dy>=0 else -1
        yield [a,(x+sx*q,y+sy*q),b]
        yield [a,(u-sx*q,v-sy*q),b]
    for pair in pairs:
        net=pair['net'];a=next((p for p in pads if [p['ref'],p['pin']]==pair['from']),None);b=next((p for p in pads if [p['ref'],p['pin']]==pair['to']),None)
        if a is None or b is None:routes.append(dict(pair=pair,status='missing_endpoint'));continue
        best=None
        for layer in set(a['layers'])&set(b['layers']):
            obstacles=[box(*p['box']) for p in pads if layer in p['layers'] and p['net']!=net]+[box(*k) for k in keepouts if k[0]<k[2] and k[1]<k[3]]
            allob=shapely.union_all(obstacles)
            other=[g for n,z,g in prior if z==layer and n!=net]
            def legal(points):
                points=[tuple(p) for p in points]
                clean=[p for j,p in enumerate(points) if j==0 or p!=points[j-1]]
                if len(clean)<2:return None
                line=LineString(clean)
                if not area.covers(line) or line.distance(allob)<width/2+clear-1e-7 or any(line.distance(s)<width+clear-1e-7 for s in other):return None
                return line
            proposals=list(finish(a['xy'],b['xy'],8));tested=0
            for pts in proposals:
                line=legal(pts)
                if line is not None and (best is None or line.length<best[0]):best=(line.length,layer,line)
            if best is None:
                for pts in search(a['xy'],b['xy'],12,area,obstacles,other,width/2+clear,width+clear,finish,limit=9500):
                    tested+=1;line=legal(pts)
                    if line is not None:best=(line.length,layer,line);break
                    if tested>12:break
        if best:
            length,layer,line=best;prior.append((net,layer,line))
            routes.append(dict(pair=pair,status='geometry_trial',layer=layer,length_mm=length*MM,path_mil=list(line.coords),vias=0))
        else:routes.append(dict(pair=pair,status='not_routed_by_bounded_trial'))
    return routes

def assess(m,frame,pos,pairs,rules):
    bb={};pads=[];mechanical={};issues=[];edge=rules.get('edge_mm',3)/MM;spacing=rules.get('assembly_gap_mm',1.0)/MM
    for r,p in pos.items():
        b,pb,pp=realised(m,r,p);bb[r]=b;pads.extend(pp)
        mech=side_opening(m,r,p,frame,edge)
        if mech:mechanical[r]=mech
        elif not inside(b,frame,edge):issues.append('edge/body '+r)
        if m['ports'].get(r,{}).get('kind')=='side' and not mech:issues.append('connector opening '+r)
    for r,q in itertools.combinations(bb,2):
        if gap(bb[r],bb[q])<spacing-1e-6:issues.append('assembly gap '+r+' '+q)
    for r,v in mechanical.items():
        for q,b in bb.items():
            if q!=r and gap(tuple(v['corridor']),b)<1e-6:issues.append('connector clearance '+r+' '+q)
    bynet=defaultdict(list)
    for p in pads:
        if p['net'] in m['known']:bynet[p['net']].append(p['xy'])
    lens={n:sum(max(v)-min(v) for v in zip(*pts))*MM for n,pts in bynet.items()}
    groups={}
    for a,rs in m['groups'].items():
        groups[a]={'refs':rs,'bbox_mm':[v*MM for v in union([bb[r] for r in rs])]}
    passives={}
    for r in pos:
        if not ispassive(r):continue
        a=m['owner'][r]
        shared=set(m['parts'][r]['pins'].values())&set(m['parts'].get(a,{}).get('pins',{}).values())&m['known']-m['supply']
        pp=[p for p in pads if p['ref']==r and p['net'] in shared]
        qq=[p for p in pads if p['ref']==a and p['net'] in shared]
        spans=[dist(p['xy'],q['xy'])*MM for p in pp for q in qq if p['net']==q['net']]
        link=m['links'].get(r)
        if link:
            q=link['peer'];n=link['net'];lp=[p for p in pads if p['ref']==r and p['net']==n];lq=[p for p in pads if p['ref']==q and p['net']==n]
            lpdist=min((dist(p['xy'],v['xy'])*MM for p in lp for v in lq),default=None)
        else:lpdist=None
        passives[r]=dict(anchor=a,shared=sorted(shared),nearest_pin_mm=min(spans,default=None),functional_link=link,link_pin_mm=lpdist)
    def try_order(order):
        return probe(pads,frame,order,float(rules.get('width_mil',6)),float(rules.get('clearance_mil',6)),[v['corridor'] for v in mechanical.values()])
    paths=try_order(pairs) if not issues else []
    trials=[paths]
    if paths and any(p['status']!='geometry_trial' for p in paths):
        failed=[p['pair'] for p in paths if p['status']!='geometry_trial']
        # Actual rip-up in memory, route the blocked branch first; no final copper is written.
        retry=try_order(failed+[p for p in pairs if p not in failed])
        trials.append(retry)
        if sum(p['status']=='geometry_trial' for p in retry)>sum(p['status']=='geometry_trial' for p in paths):paths=retry
    from functional import links,report,cost
    from study_rules import weights
    verified=links(m["reference"],m["parts"],[(p["ref"],p["net"],p["box"],str(p["pin"]),p["layers"]) for p in pads])
    bias=weights(lens)
    study_cost=sum(cost(p,{})*MM for p in verified)+sum(v*bias.get(k,1) for k,v in lens.items())
    return dict(study_cost=study_cost,pin_pairs=report(verified,{}),issues=issues,board_mm=[(frame[2]-frame[0])*MM,(frame[3]-frame[1])*MM],positions=pos,hpwl_mm=sum(lens.values()),net_spans_mm=lens,groups=groups,passives=passives,mechanical=mechanical,trial_paths=paths,trial_orders=[[{'pair':p['pair'],'status':p['status']} for p in trial] for trial in trials],body_enclosure_utilisation=sum((b[2]-b[0])*(b[3]-b[1]) for b in bb.values())/((frame[2]-frame[0])*(frame[3]-frame[1])))

def save_candidate(m,pos,frame,out):
    from edit import Document
    from local_design import replace
    from schematic_plan import add_frame
    from native import read
    from output_paths import copy_project
    out.mkdir();copy_project(m['index'].parent,out/'Project',symlinks=False)
    index=out/'Project'/m['index'].name;pcb=get_board(index);doc=Document(pcb,'PCB')
    ids={}
    for r in pos:
        if r in m['fixed']:continue
        cid,c=doc.target(r);ids[cid]=(r,c)
    for i,t,id,o in doc.rows:
        key=id if t=='COMPONENT' else o.get('parentId') if o else None
        if key not in ids or t not in ('COMPONENT','ATTR') or o.get('x') is None or o.get('y') is None:continue
        r,c=ids[key];x,y,a=pos[r];delta=a-(c['angle'] or 0)
        if t=='COMPONENT':new=dict(o,x=x,y=y,angle=a)
        else:
            dx,dy=rot(o['x']-c['x'],o['y']-c['y'],delta);new=dict(o,x=x+dx,y=y+dy)
            if o.get('angle') is not None:
                new['angle']=(o['angle']+delta)%360
                if o.get('key')=='Designator':new['angle']%=180
        if new!=o:replace(doc,i,new)
    if doc.changes:doc.save()
    if not m['frame']:add_frame(Document(pcb,'PCB'),frame)
    before=read(m['pcb'])['parts'];after=read(pcb)['parts']
    if before.keys()!=after.keys() or any(dict(before[r],x=after[r]['x'],y=after[r]['y'],angle=after[r]['angle'])!=after[r] for r in before):raise ValueError('saved part identity/pad net changed')
    for r,(x,y,a) in pos.items():
        if any(abs(after[r][k]-v)>1e-5 for k,v in zip(('x','y','angle'),(x,y,a))):raise ValueError('saved geometry differs')
    original={(t,i):o for _,t,i,o in Document(m['pcb'],'PCB').rows}
    saved={(t,i):o for _,t,i,o in Document(pcb,'PCB').rows}
    for k,o in original.items():
        q=saved.get(k)
        if q is None:raise ValueError('original object disappeared '+str(k))
        if k[0] in ('COMPONENT','ATTR'):
            o={z:v for z,v in o.items() if z not in ('x','y','angle')}
            q={z:v for z,v in q.items() if z not in ('x','y','angle')}
        if o!=q:raise ValueError('other object modified '+str(k))
    for k in saved.keys()-original.keys():
        if k[0]!='POLY' or saved[k].get('polyType')!='BOARD_OUTLINE' or m['frame']:raise ValueError('unexpected new object '+str(k))
    for source in m['index'].parent.rglob('*'):
        if source.is_file() and source.resolve()!=m['pcb'].resolve():
            copy=index.parent/source.relative_to(m['index'].parent)
            if not copy.is_file() or sha(source)!=sha(copy):raise ValueError('other project file changed: '+source.name)
    return index,pcb

def run(index:Path,context:dict):
    index=Path(index).resolve();stage=Path(context['stage_dir']).resolve()
    # The input is a staging copy. This module never writes to it.
    if stage==index.parent or index.parent in stage.parents:raise ValueError('stage_dir must be outside input project')
    stage.mkdir(parents=True,exist_ok=True)
    before=sha(get_board(index));issues=[];evidence={};candidates=[]
    rules=dict(context.get('rules',{}));policy=dict(context.get('policy',{}))
    try:
        from skill_study_evidence import capture,unchanged,layout_reference
        study_profile=capture()
        if context.get('study_snapshot') is not None:unchanged(context['study_snapshot'])
        m=model(index,context);pairs=critical(m,policy)
        native_bound=False
        if context.get('native_baseline') and context.get('baseline_index'):
            from native_authority import require_current,saved_identity
            from transaction import binding
            baseline=Path(context['baseline_index']).resolve()
            require_current(baseline,context['native_baseline']['native_authority'])
            native_bound=saved_identity(index)[0]==saved_identity(baseline)[0]
            if not native_bound:raise ValueError('native baseline identity differs')
            if context.get('source_binding'):
                nonpcb=lambda b:{k:v for k,v in b.items() if not str(k).lower().endswith('.epcb2')}
                if nonpcb(binding(index))!=nonpcb(context['source_binding']):raise ValueError('non-PCB source binding changed')
        edge=rules.get('edge_mm',3)/MM;spacing=rules.get('assembly_gap_mm',1.0)/MM
        for j,frame in enumerate(choose_frames(m,rules)):
            try:
                pos=pack(m,frame,j,edge,spacing);pos=refine(m,frame,pos,pairs,edge,spacing);metrics=assess(m,frame,pos,pairs,rules)
                candidate,pcb=save_candidate(m,pos,frame,stage/f'candidate-{j+1}')
                metrics.update(candidate=str(candidate),pcb_sha256=sha(pcb))
                candidates.append(metrics)
            except (RuntimeError,ValueError) as exc:issues.append('candidate %d: %s'%(j+1,exc))
        if m['missing']:issues.append('unverified connector/structure type '+', '.join(m['missing']))
        if m['visual']['device_fallback'] and not (native_bound and context['native_baseline']['native_authority'].get('exact_embedded_footprint_fallback')==m['visual']['device_fallback'] and saved_identity(index)[1]==m['visual']['device_fallback']):issues.append('device footprint fallback '+','.join(m['visual']['device_fallback']))
        if not m['reference']['passed'] and not native_bound:issues.append('native schematic/PCB evidence unresolved')
        if len(candidates)!=3 or len({json.dumps(c['positions'],sort_keys=True) for c in candidates})!=3:issues.append('three distinct feasible candidates not established')
        best=min(candidates,key=lambda c:(len(c['issues']),sum(p['status']!='geometry_trial' for p in c['trial_paths']),c['study_cost'],c['hpwl_mm'])) if candidates else None
        benchmark=None
        benchmark_index=context.get('layout_benchmark') or (index if policy.get('preserve_layout') is True and m['frame'] else None)
        if benchmark_index and best:
            benchmark_index=Path(benchmark_index).resolve()
            bm=model(benchmark_index,context)
            if set(bm['parts'])!=set(m['parts']) or any(dict(m['parts'][r],x=bm['parts'][r]['x'],y=bm['parts'][r]['y'],angle=bm['parts'][r]['angle'])!=bm['parts'][r] for r in m['parts']):
                raise ValueError('benchmark is not electrically/footprint/side identical')
            if bm['visual']['footprint_bindings']!=m['visual']['footprint_bindings'] or not bm['frame']:
                raise ValueError('benchmark footprint/frame identity incomplete')
            bp={r:(p['x'],p['y'],p['angle'] or 0) for r,p in bm['parts'].items()}
            benchmark=assess(bm,bm['frame'],bp,pairs,rules)
            benchmark.update(index=str(benchmark_index),pcb_sha256=sha(bm['pcb']))
            better=not benchmark['issues'] and all(p['status']=='geometry_trial' for p in benchmark['trial_paths']) and benchmark['hpwl_mm']<best['hpwl_mm'] and math.prod(benchmark['board_mm'])<=math.prod(best['board_mm'])
            if better or (policy.get('preserve_layout') is True and not benchmark['issues'] and all(p['status']=='geometry_trial' for p in benchmark['trial_paths'])):
                accepted_size=rules.get('board_mm') is None or all(abs(x-y)<.01 for x,y in zip(rules['board_mm'],benchmark['board_mm'])) or rules.get('allow_benchmark_board_mm')==benchmark['board_mm']
                if (context.get('prefer_verified_benchmark') is True or policy.get('preserve_layout') is True) and accepted_size:
                    from output_paths import copy_project
                    target=stage/'benchmark-retained'
                    target.mkdir()
                    copy_project(benchmark_index.parent,target/'Project',symlinks=False)
                    ci=target/'Project'/benchmark_index.name
                    if sha(get_board(ci))!=benchmark['pcb_sha256']:raise ValueError('benchmark staged copy differs')
                    best=dict(benchmark,candidate=str(ci),selection='retained_same_source_benchmark')
                    # Preserve unresolved evidence; selecting an existing candidate is not an approval.
                    candidates.append(best) # selected retained benchmark remains in candidate evidence
                else:issues.append('existing benchmark is better; preserve it, automatic re-layout not recommended')
        if best and policy.get('route_engine')=='local' and native_bound and not m['missing'] and not m['reference']['blocked'] and not benchmark_index:
            from local_planner import compare
            def feedback(c):
                review=c.get('route_screen',{}).get('attempts',[])
                chains=review[-1].get('critical_chains',[]) if review else []
                worst=sorted(chains,key=lambda x:x.get('route_length_mm') or 0,reverse=True)[:4] or pairs
                focus={z[k][0] for z in worst for k in ['from','to']}
                frame=choose_frames(m,rules)[next(i for i,v in enumerate(candidates) if v is c)]
                pos=refine(m,frame,c['positions'],worst,edge,spacing,focus)
                if any(pos==old['positions'] for old in candidates):
                    c['feedback']='no improved legal move'
                    return None
                updated=assess(m,frame,pos,pairs,rules)
                idx,pcb=save_candidate(m,pos,frame,stage/'feedback')
                updated.update(candidate=str(idx),pcb_sha256=sha(pcb),feedback_from=c['pcb_sha256'],
                               moved=[r for r in pos if pos[r]!=c['positions'][r]])
                return updated
            routed=compare(candidates,policy,pairs,context,stage,feedback)
            if routed:best=routed
            else:issues.append('本地试布未找到通过全板几何复核的布局，详见 route_screen')
        if best:
            issues+=best['issues']
            if not pairs or any(p['status']!='geometry_trial' for p in best['trial_paths']):issues.append('critical path trial incomplete')
            if len([r for r,p in best['passives'].items() if not p['shared'] and not p.get('functional_link')]):issues.append('passive functional ownership requires review for '+', '.join(r for r,p in best['passives'].items() if not p['shared'] and not p.get('functional_link')))
        limitations=['Trial is bounded single-layer branch geometry, not a full-net or physical return-path check.','Native DRC, actual reference copper, physical assembly, and final independent visual/DFM review are separate gates.','Bottom side changes require explicit footprint/assembly and routing evidence; this stage keeps existing side.']
        evidence=dict(source_pcb_sha256=before,candidates=candidates,critical_pairs=pairs,selected=best['candidate'] if best else None,blocked_nets=m['reference']['blocked'],known_nets=sorted(m['known']),limitations=limitations,benchmark=benchmark,native_baseline_verified=native_bound)
        unchanged(study_profile)
        evidence['study_reference']=layout_reference(study_profile,m,best,context.get('authorization',{}))
        policy_updates=dict(critical_nets=list(dict.fromkeys(policy.get('critical_nets',policy.get('priority',[]))+[p['net'] for p in pairs])),critical_pairs=pairs,ground=m['ground'],mechanical_keepouts=[v['corridor'] for v in best['mechanical'].values()] if best else [],route_probe=best['trial_paths'] if best else [])
    except (ValueError,KeyError,TypeError) as exc:
        issues.append(str(exc));best=None;policy_updates={};native_bound=False
    if sha(get_board(index))!=before:raise ValueError('source was modified')
    diagnostic_safe=bool(best and not best['issues'] and native_bound and not m['missing'] and not m['reference']['blocked'] and pairs and all(p['status']=='geometry_trial' for p in best['trial_paths']))
    result=dict(diagnostic_safe=diagnostic_safe,status=('passed' if not issues else 'needs_review') if best and not best['issues'] else 'blocked',candidate=best['candidate'] if best and not best['issues'] else str(index),issues=issues,evidence=evidence,policy_updates=policy_updates)
    (stage/'layout-stage.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    return result
