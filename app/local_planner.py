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
        # Preserve physically meaningful critical endpoint edges before the
        # remaining generic minimum-spanning tree. Avoid cycles but do not
        # silently replace the critical return loop with arbitrary first/last pins.
        nodes={tuple(key(a)):a for a in pads}
        parent={k:k for k in nodes}
        def find(x):
            while x!=parent[x]:x=parent[x]
            return x
        def join(x,y):
            a,b=find(x),find(y)
            if a==b:return False
            parent[b]=a;return True
        for q in p.get('critical_pairs',[]):
            if q['net']!=n:continue
            x,y=tuple(q['from']),tuple(q['to'])
            if x in nodes and y in nodes and join(x,y):
                a,b=nodes[x],nodes[y];result.append((a,b,math.dist(a['center'],b['center'])))
        edges=sorted((math.dist(a['center'],b['center']),x,y) for i,(x,a) in enumerate(nodes.items()) for y,b in list(nodes.items())[i+1:])
        for length,x,y in edges:
            if join(x,y):result.append((nodes[x],nodes[y],length))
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
        allowed=sum(1<<(i-1) for i in p['net_layers'].get(n,[1,2]))
        am,bm=mask(a)&allowed,mask(b)&allowed
        if not am or not bm:raise ValueError('net layer policy cannot contact endpoint '+str((n,key(a),key(b))))
        rows.append([1,nums[n],x-ox,oy-y,u-ox,oy-v,am,bm,p['widths'].get(n,p['width_mil'])*MM/2,allowed])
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

def bank_anchor_evidence(m,bank_report):
    """Use only unique pad/coordinate/layer identities from current geometry.
    A prospective polygon is not evidence that its main route reaches anchors.
    """
    groups=[]
    for rail in (bank_report or {}).get('rails',[]):
        n,l=rail.get('net'),rail.get('layer')
        anchors=rail.get('anchors',[])
        group=dict(net=n,layer=l,centres=[],unbound=[])
        seen=set()
        for a in anchors:
            k=(a.get('ref'),a.get('pin'))
            rows=[r for r in m['refs'] if (r['des'],r['num'])==k and r['net']==n]
            xy=a.get('xy_mm')
            if (k in seen or len(rows)!=1 or l not in (1,2) or
                LAYER[l-1] not in rows[0]['layers'] or not isinstance(xy,(list,tuple))
                or len(xy)!=2 or math.dist(xy,rows[0]['center'])>1e-5):
                group['unbound'].append(list(k))
            else:
                group['centres'].append(dict(ref=k[0],pin=k[1],xy=rows[0]['center']))
            seen.add(k)
        groups.append(group)
    return groups


def bank_layer_preferences(m,q,groups):
    # Constrain one alternative only. Never widen or override explicit layers,
    # even when the bank wishes for a different layer.
    wants={}
    for group in groups:
        n,l=group['net'],group['layer']
        if group['unbound'] or len(group['centres'])<2 or l not in (1,2):continue
        pads=[r for r in m['refs'] if r['net']==n]
        if not pads or any(LAYER[l-1] not in a['layers'] for a in pads):continue
        if l not in q['net_layers'].get(n,[1,2]):continue
        wants.setdefault(n,set()).add(l)
    return {n:[next(iter(ls))] for n,ls in wants.items() if len(ls)==1}


def bank_anchor_screen(groups,tracks):
    """Call the same noded centreline proof as the downstream copper stage.
    Diagnostic on compiled geometry only; not a native or CAM acceptance.
    """
    from shapely.geometry import LineString
    from power_copper import main_path_lines
    rows=[]
    for group in groups:
        n,l=group['net'],group['layer']; centres=group['centres']
        row=dict(net=n,layer=l,anchor_count=len(centres),unbound=group['unbound'])
        try:
            if group['unbound'] or len(centres)<2 or l not in (1,2):
                raise ValueError('bank anchor evidence unresolved')
            lines=[LineString([(r['x1'],r['y1']),(r['x2'],r['y2'])]) for r in tracks
                   if r['net']==n and r['layer']==LAYER[l-1]]
            connected=main_path_lines(lines,centres)
            row.update(status='compiled_same_layer_connected',length_mm=sum(z.length for z in connected))
        except ValueError as exc:
            row.update(status='unresolved',error=str(exc))
        rows.append(row)
    return dict(status='compiled_geometry_not_acceptance',rows=rows,
                failure_count=sum(r['status']=='unresolved' for r in rows))


def solve(m,policy,attempts=5,*,bank_report=None,order_strategy='normal'):
    pairs=[{k:a[k] for k in ('net','from','to')} for a in policy.get('critical_pairs',[])]
    if order_strategy=='restricted_first':
        strict={n for n,ls in policy.get('net_layers',{}).items() if len(ls)==1}
        # The same exact pair list, reordered for a real alternate grid trial.
        pairs=sorted(pairs,key=lambda p:(p['net'] not in strict,p['net']))
    elif order_strategy!='normal':raise ValueError('unknown route order strategy')
    targets=chains(m,pairs)
    priority={a['net'] for a in targets}|set(policy.get('critical_nets',[]))
    q=normalize_policy(dict(policy,route_engine='specified',route_paths=[],critical_pairs=targets_without_tags(targets),
        critical_nets=m['nets']),m)
    edges=branches(m,q)
    priority_edges={(a['net'],tuple(sorted((tuple(a['from']),tuple(a['to']))))):i for i,a in enumerate(targets)}
    def rank(edge):
        a,b,length=edge
        idx=priority_edges.get((a['net'],tuple(sorted((tuple(key(a)),tuple(key(b)))))))
        # Power/critical exact edges first, then nets with selected roles, before
        # unrelated short links. Sorting by net length alone starved hot loops.
        return (idx is None,idx if idx is not None else 100000,a['net'] not in priority,length,m['counts'][a['net']])
    edges.sort(key=rank)
    log=[];valid=[];restricted_tried=False
    groups=bank_anchor_evidence(m,bank_report)
    preferred=bank_layer_preferences(m,q,groups)
    for attempt in range(attempts):
        row={'round':attempt+1,'routing_order':order_strategy}
        base_layers=q['net_layers']
        # Reserve a search after the first feasible baseline for a bank-aware route retaining the
        # baseline route, then resume ordinary attempts. More restrictive
        # alternatives are scored against the original policy after compilation.
        restricted=dict(base_layers,**preferred) if valid and preferred and not restricted_tried else base_layers
        trial_policy=dict(q,net_layers=restricted)
        if restricted!=base_layers:
            row['trial_net_layers']=restricted;restricted_tried=True
        log.append(row)
        from task_feedback import progress
        progress(f"路径搜索 {attempt+1}/{attempts} · {len(edges)} 条连接")
        trial_edges=(sorted(edges,key=lambda e:(e[0]['net'] not in preferred,rank(e))) if restricted!=base_layers else edges)
        paths,failed=grid(m,trial_policy,trial_edges,attempt)
        if failed:
            row['unrouted']=[(a['net'],key(a),key(b)) for a,b,_ in failed]
            if restricted==base_layers:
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
        contact=bank_anchor_screen(groups,t)
        row['bank_anchor_screen']=contact
        result=dict(paths=paths,score=score,critical_length_mm=critical_length,critical_vias=critical_vias,
                    bank_anchor_screen=contact)
        if bank_report and bank_report.get('rails'):
            from power_bank_route_alignment import route_bank_alignment
            try:result['bank_route_alignment']=route_bank_alignment(bank_report,t,clearance_mm=float(q['clearance_mil'])*MM)
            except (ValueError,TypeError,KeyError) as exc:
                result['bank_route_alignment']={'scope':'diagnostic_unresolved','error':str(exc),'cost_mm':1e5,'missing_route_count':len(bank_report['rails'])}
        align=result.get('bank_route_alignment',{})
        objective=(contact['failure_count'],align.get('missing_route_count',0),
                   round(score+align.get('cost_mm',0.),6))
        row['selection_objective']=objective
        valid.append((objective,attempt,result,row))
        # One extra feasible alternative is enough when every bound bank has
        # same-layer connectivity. Retain search capacity for unresolved banks.
        # Preserve the caller's hard attempt budget, including failed searches.
        if len(valid)>=2 and min(item[0][0] for item in valid)==0:
            break
    if valid:
        _,_,winner,selected=min(valid,key=lambda v:(v[0],v[1]))
        selected['selected']=True
        # Existing consumers use attempts[-1] for the chosen compiled route.
        # Record the original chronology explicitly rather than delivering the
        # last tried (possibly failed or rejected) route's statistics.
        winner['attempt_order']=[r['round'] for r in log]
        winner['attempts']=[r for r in log if r is not selected]+[selected]
        return winner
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
        if c['issues'] or not c['trial_paths']:
            c['route_screen']={'error':'placement or branch trial incomplete'}
            return
        # The preliminary same-layer branch trial can fail through congestion.
        # Full two-layer exact route compilation may resolve this and must be
        # attempted, not preemptively filtered out.
        try:
            index=Path(c['candidate'])
            print('EASYECO_PROGRESS 本地整板试布 · 方案 '+str(number),file=sys.stderr,flush=True)
            m=board_model(index,context.get("policy"))
            if sha(m['pcb'])!=c['pcb_sha256'] or saved_identity(index)[0]!=saved_identity(Path(context['baseline_index']))[0]:
                raise ValueError('candidate pad/footprint identity changed')
            m['source_verified']=True
            q=dict(context['routing_policy'])
            keep=layout_route_updates(dict(mechanical_keepouts=[v['corridor'] for v in c['mechanical'].values()]),
                dict(candidates=[c],selected=c['candidate']),m['pcb'])['mechanical_keepouts']
            q['mechanical_keepouts']=q.get('mechanical_keepouts',[])+keep
            if policy.get('keepout_plan'):
                from power_copper import derive_route_keepouts
                q['mechanical_keepouts']+=derive_route_keepouts(index,policy)
            q['critical_pairs']=pairs
            q['critical_nets']=list(dict.fromkeys(q.get('critical_nets',[])+[p['net'] for p in pairs]))
            result=solve(m,q,5,bank_report=c.get('power_bank_preflight'))
            if not result['paths'] and any(len(z)==1 for z in q.get('net_layers',{}).values()):
                # Exact restricted-layer escape order is a genuinely different
                # trial, bounded separately after the normal attempts failed.
                # The original layer restrictions and required paths are not
                # changed. Preserve unsuccessful baseline evidence.
                original=result
                alt=solve(m,q,5,bank_report=c.get('power_bank_preflight'),order_strategy='restricted_first')
                if alt['paths']:
                    result=alt;result['previous_order_attempts']=original['attempts']
                else:
                    result['attempts']+=alt['attempts']
            rows=result.pop('paths')
            if binding(index)!=m['files']:raise ValueError('layout changed during planning')
            c['route_screen']=result
            if rows:
                save(stage/f'plan-{number}.json',dict(pcb_sha256=c['pcb_sha256'],paths=rows))
                # Measure the actual selected route for every required power pair.
                chains=result['attempts'][-1].get('critical_chains',[])
                bypair={(x['net'],tuple(sorted((tuple(x['from']),tuple(x['to']))))):x['route_length_mm'] for x in chains}
                required=[];weighted=0.;worst=0.
                for x in c.get('power_quality',{}).get('rows',[]):
                    k=(x['net'],tuple(sorted((tuple(x['from']),tuple(x['to'])))))
                    val=bypair.get(k)
                    if x['mandatory']:
                        status='missing_actual_chain' if val is None else 'span' if x['direct_mm']>x['budget_mm'] else 'detour' if val>x['budget_mm']*1.5 else 'ok'
                        required.append(dict(role=x['role'],net=x['net'],**{'from':x['from'],'to':x['to']},status=status,length_mm=val,budget_mm=x['budget_mm']))
                    if val is not None:
                        weighted+=x['weight']*val
                        if x['mandatory']:worst=max(worst,val/max(.01,x['budget_mm']))
                result['power_actual']={'chains':required,'mandatory_failures':sum(a['status']!='ok' for a in required),'weighted_pair_mm':weighted,'worst_ratio':worst}
                ranked.append((objective(c),number,c,rows))
        except (OSError,SubprocessError,ValueError,KeyError) as exc:
            c['route_screen']={'error':str(exc)}
    def objective(c):
        screen=c.get('route_screen',{})
        if screen.get('score') is not None:
            power=screen.get('power_actual',{})
            alignment=c.get('visual_alignment',{})
            rows=alignment.get('groups',[])
            defects=sum(g.get('cost') is None or g.get('alignment_spread_mm',0)>1.0 or g.get('direction_mismatch',0)>1e-9 for g in rows)
            # Only real valid routes are ranked. Hard power failures precede
            # the measured number of poorly aligned banks. This makes the
            # feedback actionable rather than burying it in total line length.
            bank=c.get('power_bank_preflight',{});channels=c.get('multichannel_layout',{});bank_alignment=screen.get('bank_route_alignment',{})
            return (0,power.get('mandatory_failures',0),defects,round(alignment.get('score',0.),3),
                    round(power.get('worst_ratio',0.),3),round(power.get('weighted_pair_mm',0.),2),
                    screen.get('bank_anchor_screen',{}).get('failure_count',0),
                    bank.get('unresolved_count',0),bank.get('conflicts_count',0),
                    round(c.get('repeated_star_layout',{}).get('penalty_mm',0.),3),
                    bank_alignment.get('missing_route_count',0),round(bank_alignment.get('cost_mm',0.),2),round(channels.get('penalty_mm',0.),3),round(bank.get('cost_mm',0.),2),
                    round(screen['score']+.1*c['study_cost']+8*c.get('power_quality',{}).get('anchor_spread_mm',0),2))
        failed=sum(p['status']!='geometry_trial' for p in c['trial_paths'])
        attempts=screen.get('attempts',[])
        return (1,len(c['issues']),len(c.get('power_quality',{}).get('mandatory_failures',[])),failed,min((len(a.get('unrouted',[]))+len(a.get('errors',[])) for a in attempts),default=100000),round(c['study_cost'],2))
    for i,c in enumerate(candidates,1):trial(c,i)
    # Finite strictly descending search. Never replace a verified route with an estimate.
    history=[]
    while True:
        reference=min(candidates,key=objective)
        prior=objective(reference)
        row=dict(source=reference['pcb_sha256'],objective=prior,attempted=[])
        history.append(row)
        bank=reference.get('power_bank_preflight',{})
        if prior[0]==0 and reference.get('power_quality',{}).get('rows') and reference.get('route_screen',{}).get('power_actual',{}).get('mandatory_failures',1)==0 and prior[2]==0 and not bank.get('unresolved_count',0) and not bank.get('conflicts_count',0) and reference.get('route_screen',{}).get('bank_anchor_screen',{}).get('failure_count',0)==0:
            row['decision']='all actual mandatory power geometry chains meet local envelope screen; stop local search, remaining copper/reference/thermal/native gates required'
            save(stage/'joint-search.json',history)
            break
        improved_any=False
        # Evaluate at most six genuinely distinct local alternatives at one
        # neighborhood (group alternatives emitted first), not a nominal
        # unlimited loop. A later pipeline retry can shift seed/constraint focus.
        for i,improved in enumerate(feedback(reference)):
            if i>=6:
                row['untried_reason']='remaining neighborhood beyond local trial budget; not a proven global optimum'
                break
            candidates.append(improved)
            trial(improved,len(candidates))
            value=objective(improved)
            row['attempted'].append(dict(pcb=improved['pcb_sha256'],objective=value,moved=improved['moved']))
            if value<prior:
                row['decision']='improved actual power/route objective'
                improved_any=True
                break
        if not improved_any:
            row['decision']='no meaningful improvement in evaluated group/endpoint neighborhood; retain candidate, not global optimum' if ranked else 'no feasible route in evaluated neighborhood'
            save(stage/'joint-search.json',history)
            break
        save(stage/'joint-search.json',history)
    if not ranked:return None
    _,i,winner,rows=min(ranked)
    # Plan changes only when the bounded re-trial preserves all original
    # hard checks. No budget or approval is inferred from a shorter route.
    from power_rail_escape_refinement import refine_selected
    rows,addition=refine_selected(winner,rows,policy,pairs,context)
    if addition:
        winner['route_screen'].update(addition)
        if addition.get('post_selected_rail_refinement',{}).get('changed'):
            save(stage/f'plan-{i}.json',dict(pcb_sha256=winner['pcb_sha256'],paths=rows))
    winner['local_plan']=dict(route_paths_pcb_sha256=winner['pcb_sha256'],route_paths=rows)
    return winner
