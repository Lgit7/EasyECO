"""Explicit two-support top-side removable module body; mechanical only."""
from math import isfinite,hypot
MM=.0254

def _number(v):return type(v) in (float,int) and isfinite(v)
def _tag(s):return type(s) is str and bool(s.strip())
def bind(rule,parts,footprints,locked,frame):
    if rule is None:return []
    if not isinstance(rule,dict) or set(rule)!={'kind','coordinates','id','bounds_mm','supports'} or rule['kind']!='two_locked_top_supports' or rule['coordinates']!='native_xy_up_mm' or not _tag(rule['id']):raise ValueError('invalid external module mechanical declaration')
    raw=rule['bounds_mm'];rr=rule['supports']
    if not isinstance(raw,list) or len(raw)!=4 or not all(map(_number,raw)) or not(raw[0]<raw[2] and raw[1]<raw[3]):raise ValueError('invalid module body bounds')
    if not isinstance(rr,list) or len(rr)!=2 or not isinstance(frame,(list,tuple)) or len(frame)!=4 or not all(map(_number,frame)) or not(frame[0]<frame[2] and frame[1]<frame[3]):raise ValueError('two locked supports and exact fixed frame required')
    b=tuple(v/MM for v in raw);refs=[];xy=[]
    if any(b[k]<frame[k]-1e-6 or b[k+2]>frame[k+2]+1e-6 for k in (0,1)):raise ValueError('module envelope outside existing rectangular frame; overhang requires dedicated model')
    if any(p.get('layerId')!=1 for p in parts.values()):raise ValueError('mixed-side assembly requires explicit independent Z/clearance review')
    for z in rr:
        if not isinstance(z,dict) or set(z)!={'ref','footprint','centre_mm','angle_deg'} or not _tag(z['ref']) or not _tag(z['footprint']):raise ValueError('invalid support identity')
        ref=z['ref'];ang=z['angle_deg'];pt=z['centre_mm']
        if ref in refs or ref not in locked or ref not in parts or footprints.get(ref)!=z['footprint'] or not _number(ang) or not isinstance(pt,list) or len(pt)!=2 or not all(map(_number,pt)):raise ValueError('unverified physical module support')
        p=parts[ref];pose=(p.get('x'),p.get('y'),p.get('angle') if p.get('angle') is not None else 0)
        if not all(map(_number,pose)):raise ValueError('nonfinite native module support pose')
        x,y=pose[0]*MM,pose[1]*MM
        if hypot(x-pt[0],y-pt[1])>.001 or abs(((p.get('angle') or 0)-ang+180)%360-180)>.001 or not(raw[0]<x<raw[2] and raw[1]<y<raw[3]):raise ValueError('fixed module support pose does not match declared body')
        refs.append(ref);xy.append((x,y))
    if hypot(xy[0][0]-xy[1][0],xy[0][1]-xy[1][1])<.1:raise ValueError('duplicate mechanical support location')
    return [dict(id=rule['id'],supports=tuple(refs),box=b)]
def body_clear(bb,r,e,gap):
    """No electrical, track, copper, or manufacturing judgement."""
    if not _number(gap) or gap<0:raise ValueError('invalid assembly gap')
    if not isinstance(bb,(list,tuple)) or len(bb)!=4 or not all(map(_number,bb)) or bb[0]>bb[2] or bb[1]>bb[3]:raise ValueError('invalid native assembly bounds')
    if r in e['supports']:return True
    b=e['box'];dx=max(bb[0]-b[2],b[0]-bb[2]);dy=max(bb[1]-b[3],b[1]-bb[3])
    if dx<=0 and dy<=0:return False
    return hypot(max(0,dx),max(0,dy))>=gap-1e-6
def frame_bounds(out):
    if not isinstance(out,list) or len(out)!=1 or not isinstance(out[0],list):
        raise ValueError('exact orthogonal rectangular frame needed')
    q=out[0]
    if len(q)<5 or q[0]!='R' or not all(map(_number,q[1:])) or q[3]<=0 or q[4]<=0 or any(q[5:]):
        raise ValueError('exact orthogonal rectangular frame needed')
    return q[1],q[2]-q[4],q[1]+q[3],q[2]

def reread(index,rule,spacing_mm):
    if rule is None:return
    if not _number(spacing_mm) or spacing_mm<0:raise ValueError('invalid assembly gap')
    from pcb_review import inspect_project
    from native import records,read
    from pcb_visual import collect_visual,pad_meta
    from pcb_visual_graphics import instance_transform,geometry_path,pad_shape,hole_shape
    from static_mechanical import locked_refs
    board=inspect_project(index)[2];rr=list(records(board,'PCB'));parts=read(board)['parts'];vis,libs=collect_visual(board,parts)
    out=[o['path'] for t,i,o in rr if t=='POLY' and o and o.get('polyType')=='BOARD_OUTLINE']
    f=frame_bounds(out)
    e=bind(rule,parts,vis['footprint_bindings'],locked_refs(rr),f)[0]
    if vis['missing_footprints'] or vis['omitted']:raise ValueError('component body geometry unresolved')
    for ref,part in parts.items():
        g=[];tr=instance_transform(part);fp=vis['footprint_bindings'][ref]
        if vis.get('native_device_bound_errors',{}).get(fp):raise ValueError('unverified native component outline: '+ref)
        for k,pad in libs[fp].items():
            z=pad_meta(k,pad,ref,part);g.append((tr.map(pad_shape(z)),0));h=hole_shape(z)
            if not h.isEmpty():g.append((tr.map(h),0))
        for z in vis['footprints'][fp]:
            if z.get('category') in ('body','silk','hole'):g.append((tr.map(geometry_path(z)),z.get('width',0)/2))
        # Match the planner's native device body/stroke bounds without
        # treating any of these as copper, mask, silk, or certified Z geometry.
        for z in vis.get('native_device_bounds',{}).get(fp,()):
            g.append((tr.map(geometry_path(z)),z.get('width',0)/2))
        if not g:raise ValueError('missing module collision body geometry: '+ref)
        for k,w in g:
            if k.isEmpty() or not _number(w) or w<0:raise ValueError('empty or unverified module collision geometry: '+ref)
            x=k.boundingRect();box=x.left()-w,-x.bottom()-w,x.right()+w,-x.top()+w
            if not body_clear(box,ref,e,spacing_mm/MM):raise ValueError('module assembly interference: '+ref)
    return {'module':e['id'],'support_count':2,'actual_part_count':len(parts),'electrical_keepout':False}