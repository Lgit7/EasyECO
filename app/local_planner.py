"""Offline two-layer planner. Every path is recompiled against exact native pads."""
import math, subprocess, json
from pathlib import Path
from directed_paths import compile_paths
from skill_route_stage import physical_pair_gaps, metrics, pair_distance, normalize_policy, board_model, sha, LAYER

GRID=.16
MM=.0254
def key(a):return [a['des'],a['num']]
def mask(a):return sum(1<<LAYER.index(z) for z in a['layers'])

def branches(m,p):
    result=[]
    for n in m['nets']:
        pads=[a for a in m['refs'] if a['net']==n]
        group=[pads.pop(0)]
        while pads:
            dist,i,k=min((math.dist(a['center'],b['center']),i,k) for i,a in enumerate(group) for k,b in enumerate(pads))
            a,b=group[i],pads.pop(k)
            group.append(b)
            result.append((a,b,dist))
    if not 0<len(result)<=512:raise ValueError('local planner supports 1..512 branches')
    return result

def grid(m,p,edges,attempt):
    left,bottom,right,top=[v*MM for v in m['bounds']]
    W,H=[int(round(v/GRID))+1 for v in (right-left,top-bottom)]
    if min(W,H)<8 or W*H>2000000:raise ValueError('unsupported local grid dimensions')
    ox=left+(.035,.09,.062,.015)[attempt%4]
    oy=top-(.008,.032,.065,.105)[attempt%4]
    nums={n:i+1 for i,n in enumerate(m['nets'])}
    gap=p['clearance_mil']*MM
    if gap>.4 or max([p['width_mil'],*p['widths'].values()])>36:raise ValueError('local grid supports clearance up to 0.4 mm and widths up to 36 mil')
    rows=[[W,H,gap,p['edge_mil']*MM,46+attempt*3]]
    def rect(x,y,u,v,layers,n=0,r=0,n2=0):
        rows.append([0,n,x-ox,oy-v,u-ox,oy-y,layers,r,n2])
    for a in m['refs']:
        x,y=a['poly'][0];u,v=a['poly'][2]
        rect(x,y,u,v,mask(a),nums.get(a['net'],0))
    for ref,layer,own,shape in physical_pair_gaps(m):
        ns=sorted(nums.get(n,0) for n in own)+[0,0]
        rect(*shape.bounds,1<<LAYER.index(layer),ns[0],-.8*gap,ns[1])
    for r in p['rectangles']:
        if r['kind']=='keepout':rect(*r['rect_mm'],sum(1<<(i-1) for i in r['layers']))
    for a,b,_ in edges:
        x,y=a['center'];u,v=b['center'];n=a['net']
        if not all(left<=xx<=right and bottom<=yy<=top for xx,yy in ((x,y),(u,v))):
            raise ValueError('pad center outside rectangular board')
        rows.append([1,nums[n],x-ox,oy-y,u-ox,oy-v,mask(a),mask(b),p['widths'].get(n,p['width_mil'])*MM/2])
    data=''.join(' '.join(map(str,row))+'\n' for row in rows)
    result=subprocess.run([str(Path(__file__).with_name('LocalGrid.exe'))],input=data,
        text=True,capture_output=True,check=True,timeout=100,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    lines=result.stdout.splitlines()
    if len(lines)!=len(edges):raise ValueError('incomplete grid response')
    def point(t):return [t%W*GRID+ox,oy-t//W%H*GRID,1+t//W//H]
    rays={}
    paths=[]
    failed=[]
    for line,edge in zip(lines,edges):
        a,b,_=edge
        if line=='fail':
            failed.append(edge)
            continue
        pts=[]
        for t in map(int,line.split()):
            v=point(t)
            if pts and v[:2]==pts[-1][:2]:pts[-1]=v
            else:pts.append(v)
        if len(pts)<2:raise ValueError('coincident grid endpoints')
        l=pts[0][2]
        adj(pts,a,rays)
        pts.reverse()
        adj(pts,b,rays)
        pts.reverse()
        smooth(pts)
        paths.append({'from':key(a),'to':key(b),'net':a['net'],'layer':l,'bends':pts[1:-1]})
    return paths,failed

def smooth(pts):
    # Bevel right angles within one layer, preserving all via centers and pad endpoints.
    i=1
    while i<len(pts)-1:
        a,b,c=pts[i-1:i+2]
        i+=1
        if b[2]!=a[2]:continue
        x,y,l=b
        u,v=a[0]-x,a[1]-y
        s,t=c[0]-x,c[1]-y
        first,second=math.hypot(u,v),math.hypot(s,t)
        if min(first,second)<.004 or abs(u*s+v*t)>1e-6*first*second:continue
        h=min(.12,first*.45,second*.45)
        pts[i-1:i]=[[x+h*u/first,y+h*v/first,l],[x+h*s/second,y+h*t/second,l]]
        i+=1

def adj(pts,a,rays):
 x,y=a['center'];u,v,_=pts[1];l=pts[0][2]
 dx=u-x;dy=v-y
 pts[0]=[x,y,l]
 k=(*key(a),l)
 old=rays.get(k,[])
 options=[]
 for i in range(8):
  A,B=round(math.cos(i*math.pi/4)),round(math.sin(i*math.pi/4))
  for j2 in [-1,1]:
   C,D=round(math.cos((i+j2)*math.pi/4)),round(math.sin((i+j2)*math.pi/4))
   det=A*D-B*C
   t=(dx*D-dy*C)/det;z=(dy*A-dx*B)/det
   if min(t,z)<-.0000001 or t<.0011:continue
   if z<1e-7:opts=[[]]
   elif z>.0011:
    opts=[[[x+A*t,y+B*t,l]]]
    if t>.04:
     w=min(t/2,.17)
     opts.append([[x+A*w,y+B*w,l],[x+A*w+C*z,y+B*w+D*z,l]])
   else:continue
   for opt in opts:
    score=30*sum(A*a1+B*b1==0 for a1,b1 in old)
    if len(pts)>2 and pts[1][2]==l:
     e,f=pts[2][0]-u,pts[2][1]-v
     g,h=(C,D) if len(opt)==1 else (A,B)
     if g*e+h*f<.000001:score+=40
    score+=len(opt)*.15+(1 if t<z else 0)+2*sum(math.dist(a1[:2],a2[:2])<.1 for a1,a2 in zip([pts[0]]+opt,opt+[pts[1]]))
    options.append((score,opt,A,B))
 if not options:
  sx=math.copysign(1,dx);sy=math.copysign(1,dy)
  if min(abs(dx),abs(dy))>.05:
   a1=min(.13,min(abs(dx),abs(dy))/4)
   pts[1:1]=[[x+a1*sx,y,l],[u,y+sy*(abs(dx)-a1),l]]
  elif abs(dx)>abs(dy):
   pts[1:1]=[[x+.09*sx,y+.09*sy,l],[u-(.09-abs(dy))*sx,y+.09*sy,l]]
  else:
   pts[1:1]=[[x+.09*sx,y+.09*sy,l],[x+.09*sx,v-(.09-abs(dx))*sy,l]]
  return
 _,opt,A,B=min(options)
 rays.setdefault(k,[]).append((A,B))
 pts[1:1]=opt

def chains(m,pairs):
    """Continue specified connector branches across a series resistor to the IC."""
    result=[]
    for pair in pairs:
        result.append(pair)
        start,end=pair['from'],pair['to']
        if start[0].startswith('R'):start,end=end,start
        if not end[0].startswith('R'):continue
        for a in m['refs']:
            if a['des']!=end[0] or a['net']==pair['net'] or a['net'] not in m['nets']:continue
            pins=[b for b in m['refs'] if b['net']==a['net'] and b['des'].startswith(('U','IC'))]
            if len(pins)==1:
                result.append({'net':a['net'],'from':key(a),'to':key(pins[0]),'series':end[0]})
    return result

def solve(m,policy,attempts=5):
    pairs=[{k:a[k] for k in ('net','from','to')} for a in policy.get('critical_pairs',[])]
    targets=chains(m,pairs)
    priority={a['net'] for a in targets}|set(policy.get('critical_nets',[]))
    q=normalize_policy(dict(policy,route_engine='specified',route_paths=[],critical_pairs=targets_without_tags(targets),
        critical_nets=m['nets']),m)
    edges=branches(m,q)
    def rank(edge):
        a,b,length=edge
        return (length>3,a['net'] not in priority,length,m['counts'][a['net']])
    edges.sort(key=rank)
    log=[]
    for attempt in range(attempts):
        row={'round':attempt+1}
        log.append(row)
        paths,failed=grid(m,q,edges,attempt)
        if failed:
            row['unrouted']=[(a['net'],key(a),key(b)) for a,b,_ in failed]
            edges=failed+[e for e in edges if e not in failed]
            continue
        q['route_paths']=paths
        try:
            try:
                improved=polish(m,q,paths)
                t,v=compile_paths(m,dict(q,route_paths=improved))
                test=metrics(m,q,t,v,m['nets'])
                if test['right_angles'] or test['clearance_violations'] or test['gap_violations']:
                    excluded={a[0][0] for a in test['right_angle_records']}|{a['net'] for a in test['gap_violations']}
                    for violation in test['clearance_violations']:
                        excluded.update(label[2:] for label in violation[1:3] if label.startswith(('T:','V:')))
                    improved=[a if a['net'] in excluded else b for a,b in zip(paths,improved)]
                    t,v=compile_paths(m,dict(q,route_paths=improved))
                    test=metrics(m,q,t,v,m['nets'])
                if not test['errors']:paths=improved
                else:row['polish_rejected']=test['errors']
            except ValueError as exc:row['polish_rejected']=[str(exc)]
            q['route_paths']=paths
            t,v=compile_paths(m,q)
            stats=metrics(m,q,t,v,m['nets'])
        except ValueError as exc:
            row['errors']=[str(exc)]
            continue
        row.update({k:stats[k] for k in ('errors','right_angles','clearance_violations','short_segments','segments','vias','total_length_mm','critical_chains','layer_length_mm')})
        if row['errors']:
            row['corners']=stats['right_angle_records'][:3]
            row['gaps']=stats['gap_violations'][:3]
            continue
        critical_length=sum(z['route_length_mm'] for z in stats['critical_chains'])
        critical_vias=sum(x['net'] in priority for x in v)
        score=stats['total_length_mm']+4*critical_length+6*stats['vias']+10*critical_vias+.4*stats['layer_length_mm'].get('BottomLayer',0)+.12*stats['short_segments']
        return dict(paths=paths,score=score,critical_length_mm=critical_length,critical_vias=critical_vias,attempts=log)
    return dict(paths=[],score=None,attempts=log)

def targets_without_tags(pairs):
    return [{k:p[k] for k in ('net','from','to')} for p in pairs]
def polish(m,p,paths):
    """Replace short grid entry/exit stubs using exact ray intersections.
    Query original obstacles, then recheck all new paths together.
    All changes also go through the normal whole-board checks.
    """
    from shapely import STRtree
    from shapely.geometry import Point,LineString,Polygon
    from skill_route_stage import line
    tracks,vias=compile_paths(m,dict(p,route_paths=paths))
    gaps=physical_pair_gaps(m)
    shapes=[];owners=[]
    def add(shape,net,layers,radius):
        shapes.append(shape)
        owners.append((net,layers,radius))
    for pad in m['refs']:add(Polygon(pad['poly']),[pad['net']],pad['layers'],0)
    for v in vias:add(Point(v['x'],v['y']),[v['net']],LAYER,.3048)
    for t in tracks:add(line(t),[t['net']],[t['layer']],t['w']/2)
    for ref,z,own,shape in gaps:add(shape,own,[z],-p['clearance_mil']*MM)
    tree=STRtree(shapes)
    pins={(a['des'],a['num']):a['center'] for a in m['refs']}
    used={}
    out=[]
    for row in paths:
        n=row['net'];width=p['widths'].get(n,p['width_mil'])*MM/2
        pts=[[*pins[tuple(row['from'])],row['layer']],*row['bends']]
        pts.append([*pins[tuple(row['to'])],pts[-1][2]])
        for flip in (False,True):
            if flip:pts.reverse()
            x,y,z=pts[0];known=used.get((n,x,y,z),[])
            options=[]
            for k in range(1,min(len(pts),5)):
                if pts[k-1][2]!=z or (flip and pts[k][2]!=z):break
                u,v,l=pts[k];dx=u-x;dy=v-y
                if max(abs(dx),abs(dy))<.01:continue
                for i in range(8):
                    A,B=round(math.cos(i*math.pi/4)),round(math.sin(i*math.pi/4))
                    if any(A*a+B*b==0 for a,b in known):continue
                    for sign in (-1,1):
                        C,D=round(math.cos((i+sign)*math.pi/4)),round(math.sin((i+sign)*math.pi/4))
                        det=A*D-B*C
                        t=(dx*D-dy*C)/det;h=(dy*A-dx*B)/det
                        if t<.0011 or h<0 or 1e-8<h<.0011:continue
                        if k+1<len(pts) and l==z:
                            aa,bb=(C,D) if h>1e-8 else (A,B)
                            if aa*(pts[k+1][0]-u)+bb*(pts[k+1][1]-v)<.00001:continue
                        bend=[[x+t*A,y+t*B,z]] if h>1e-8 else []
                        path=LineString([(x,y),*[q[:2] for q in bend],(u,v)])
                        if path.length>sum(math.dist(a[:2],b[:2]) for a,b in zip(pts[:k],pts[1:k+1]))+.0001:continue
                        short=int(t*math.hypot(A,B)<.1)+int(1e-8<h*math.hypot(C,D)<.1)
                        options.append((len(bend)+1-k+short*2,k,bend,path))
            for _,k,bend,path in sorted(options,key=lambda x:x[0]):
                if any(n not in owners[i][0] and LAYER[z-1] in owners[i][1] and
                       path.distance(shapes[i]) < width+owners[i][2]+p['clearance_mil']*MM+.002
                       for i in tree.query(path,predicate='dwithin',distance=1.5)):
                    continue
                pts[1:k]=bend
                break
            used.setdefault((n,x,y,z),[]).append((round((pts[1][0]-x)/max(abs(pts[1][0]-x),abs(pts[1][1]-y))),round((pts[1][1]-y)/max(abs(pts[1][0]-x),abs(pts[1][1]-y)))))
            if flip:pts.reverse()
        out.append(dict(row,bends=pts[1:-1]))
    return out
def compare(candidates,policy,pairs,context,stage,feedback):
    """Screen complete routing on physical candidates. Only the winning plan is committed."""
    from skill_pipeline import layout_route_updates
    from native_authority import saved_identity
    from transaction import binding
    from skill_route_stage import save
    from skill_layout_stage import get_board
    from subprocess import SubprocessError
    import sys
    ranked=[]
    def trial(c,number):
        if c['issues'] or not c['trial_paths'] or any(t['status']!='geometry_trial' for t in c['trial_paths']):
            c['route_screen']={'error':'placement or branch trial incomplete'}
            return
        try:
            index=Path(c['candidate'])
            print('EASYECO_PROGRESS 本地整板试布 · 方案 '+str(number),file=sys.stderr,flush=True)
            m=board_model(index)
            if sha(m['pcb'])!=c['pcb_sha256'] or saved_identity(index)[0]!=saved_identity(Path(context['baseline_index']))[0]:
                raise ValueError('candidate pad/footprint identity changed')
            m['source_verified']=True
            q=dict(context['routing_policy'])
            keep=layout_route_updates(dict(mechanical_keepouts=[v['corridor'] for v in c['mechanical'].values()]),
                dict(candidates=[c],selected=c['candidate']),m['pcb'])['mechanical_keepouts']
            q['mechanical_keepouts']=q.get('mechanical_keepouts',[])+keep
            q['critical_pairs']=pairs
            result=solve(m,q,4)
            rows=result.pop('paths')
            if binding(index)!=m['files']:raise ValueError('layout changed during planning')
            c['route_screen']=result
            if rows:
                save(stage/f'plan-{number}.json',dict(pcb_sha256=c['pcb_sha256'],paths=rows))
                ranked.append((result['score']+.1*c['study_cost'],number,c,rows))
        except (OSError,SubprocessError,ValueError,KeyError) as exc:
            c['route_screen']={'error':str(exc)}
    for i,c in enumerate(candidates,1):trial(c,i)
    reference=min(ranked)[2] if ranked else min(candidates,key=lambda c:(len(c['issues']),c['study_cost']))
    try:
        improved=feedback(reference)
        if improved:
            candidates.append(improved)
            trial(improved,len(candidates))
    except (ValueError,RuntimeError) as exc:
        reference['feedback_error']=str(exc)
    if not ranked:return None
    _,i,winner,rows=min(ranked)
    winner['local_plan']=dict(route_paths_pcb_sha256=winner['pcb_sha256'],route_paths=rows)
    return winner
