"""Expose selected same-board local trial strokes as candidate hints, not routing evidence or outputs."""
import math

def _sha(v):
    return isinstance(v,str) and len(v)==64 and all(c in '0123456789abcdef' for c in v)
def _pt(v):
    return isinstance(v,(tuple,list)) and len(v)==2 and all(type(x) in (int,float) and math.isfinite(x) for x in v)
def _pin(v):
    return tuple(v) if isinstance(v,(tuple,list)) and len(v)==2 and all(isinstance(x,str) and x for x in v) else None

def selected_guides(selected,route,critical,report_sha):
    if not selected.get('power_pin_geometry',{}).get('pairs'):return None
    sha=route.get('pcb_sha256');rs=route.get('route_geometry_sha256')
    if not _sha(sha) or sha!=selected.get('pcb_sha256') or not _sha(rs) or not _sha(report_sha):
        raise ValueError('selected power trial guide has no exact saved-layout binding')
    from collections import Counter,defaultdict
    pads=defaultdict(list)
    for p in route['pads']:pads[(p['des'],str(p['num']))].append(p)
    key=lambda n,a,b:(n,tuple(sorted((a,b))))
    allowed={key(q.get('net'),a,b) for q in critical if (a:=_pin(q.get('from'))) and (b:=_pin(q.get('to')))}
    once=set();skips=Counter();lines=[];vertices=0
    bounds=route.get('bounds_mm')
    if not isinstance(bounds,(list,tuple)) or len(bounds)!=4 or not all(type(x) in (int,float) and math.isfinite(x) for x in bounds) or not(bounds[0]<bounds[2] and bounds[1]<bounds[3]):raise ValueError('missing saved-layout bounds')
    x0,y0,x1,y1=bounds
    for row in selected.get('trial_paths',()):
        if row.get('status')!='geometry_trial':skips['no local path']+=1;continue
        q=row.get('pair') or {};n=q.get('net');a,b=_pin(q.get('from')),_pin(q.get('to'));l=row.get('layer');points=row.get('path_mil')
        if not a or not b or a==b or key(n,a,b) not in allowed or n not in route['target_nets']:skips['not an actual requested critical pair']+=1;continue
        k=key(n,a,b)
        if k in once:skips['duplicate pair']+=1;continue
        if type(l) is not int or l not in (1,2) or row.get('vias')!=0 or l not in route['rules'].get('net_layers',{}).get(n,route['rules'].get('route_layers',[1,2])):skips['unsupported or restricted layer']+=1;continue
        if len(pads[a])!=1 or len(pads[b])!=1 or any(p['net']!=n or ('TopLayer','BottomLayer')[l-1] not in p['layers'] or not _pt(p['center']) for p in [pads[a][0],pads[b][0]]):skips['ambiguous or wrong physical terminal']+=1;continue
        if not isinstance(points,(tuple,list)) or not 2<=len(points)<=256 or not all(_pt(p) for p in points):skips['invalid or unbounded trial polyline']+=1;continue
        mm=[[.0254*x,.0254*y] for x,y in points]
        if (math.dist(mm[0],pads[a][0]['center'])>.0001 or math.dist(mm[-1],pads[b][0]['center'])>.0001 or
            any(not(x0-.0001<=x<=x1+.0001 and y0-.0001<=y<=y1+.0001) for x,y in mm)):
            skips['points do not bind to saved pad centres or board']+=1;continue
        length=sum(math.dist(s,t) for s,t in zip(mm,mm[1:]));reported=row.get('length_mm')
        if type(reported) not in (int,float) or not math.isfinite(reported) or length<=0 or abs(length-reported)>.0001:skips['local length does not replay']+=1;continue
        if vertices+len(mm)>2048 or len(lines)>=96:skips['guide budget']+=1;continue
        once.add(k);vertices+=len(mm)
        lines.append({'net':n,'from':list(a),'to':list(b),'layer':l,'vertices_mm':mm,'trial_length_mm':length})
    return dict(scope='Selected placement, bounded local same-layer trials only. These hints are not complete-board wiring, native CAM, or independent audit. Recheck all actual pads, widths, clearance, copper constraints and other routes in the final routing proposal; do not copy these as a receipt.',
                units='absolute native millimetres, positive Y up',pcb_sha256=sha,route_geometry_sha256=rs,layout_report_sha256=report_sha,
                local_guides=lines,omitted=dict(skips),pin_bank_diagnostics=selected['power_pin_geometry'])

