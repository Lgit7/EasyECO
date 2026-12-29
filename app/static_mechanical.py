"""Narrow native static NPTH + locked rectangular copper keepout evidence.
No geometric inference from arbitrary drawing, and no active copper permission.
"""
import math,json
MM=.0254
def number(x): return type(x) in (float,int) and math.isfinite(x)
def rect_region(o):
    if o.get('locked') is not True or o.get('regionType')!='PROHIBIT' or o.get('prohibitType')!=['COPPER'] or o.get('layerId') not in (1,2):return None
    p=o.get('path')
    if not isinstance(p,list) or len(p)!=1 or not isinstance(p[0],list):return None
    a=p[0]
    if len(a)!=7 or a[0]!='R' or not all(number(x) for x in a[1:]) or a[3]<=0 or a[4]<=0 or a[5:]!=[0,0]:return None
    x,y,w,h=a[1:5];return (x,y-h,x+w,y)
def npth(o):
    if o.get('locked') is not True or o.get('layerId')!=12 or o.get('plated') is not False or o.get('netName')!='' or o.get('num')!='':return None
    h=o.get('hole') or {};a=o.get('defaultPad') or {}
    d=h.get('width');x=o.get('centerX');y=o.get('centerY')
    if not all(number(v) for v in (d,x,y)) or d<=0 or h.get('holeType')!='ROUND' or h.get('height')!=d or a.get('padType')!='ELLIPSE' or a.get('width')!=d or a.get('height')!=d:return None
    if o.get('specialPad') not in ([],None) or o.get('padOffsetX')!=0 or o.get('padOffsetY')!=0 or o.get('topSolderExpansion')!=0 or o.get('bottomSolderExpansion')!=0:return None
    if any(not number(o.get(k)) or o[k]>-d for k in ('topPasteExpansion','bottomPasteExpansion')):return None
    return (x,y,d)
def objects(rows,frame=None):
    """Recognize only equal-layer paired region centered around one exact NPTH."""
    pads={i:(o,npth(o)) for t,i,o in rows if t=='PAD' and o and npth(o)}
    regs={i:(o,rect_region(o)) for t,i,o in rows if t=='REGION' and o and rect_region(o)}
    kept={};boxes=[];used=set()
    for i,(o,(x,y,d)) in pads.items():
        matches=[]
        for j,(z,b) in regs.items():
            x0,y0,x1,y1=b
            if abs((x0+x1)/2-x)>1e-4 or abs((y0+y1)/2-y)>1e-4:continue
            if min(x-x0,x1-x,y-y0,y1-y)<=d/2+1e-6:continue
            matches.append((j,z,b))
        if len(matches)!=2 or {z['layerId'] for j,z,b in matches}!={1,2} or matches[0][2]!=matches[1][2] or any(j in used for j,z,b in matches):continue
        b=matches[0][2]
        if frame and (b[0]<frame[0]-1e-6 or b[1]<frame[1]-1e-6 or b[2]>frame[2]+1e-6 or b[3]>frame[3]+1e-6):raise ValueError('static NPTH keepout outside fixed board')
        kept[('PAD',i)]=o
        for j,z,bj in matches:kept[('REGION',j)]=z;used.add(j)
        boxes.append({'id':i,'hole_center_mil':[x,y],'diameter_mil':d,'box':b,'region_ids':[j for j,z,bj in matches]})
    return kept,boxes
def route_keepouts(boxes):
    return [{'rect_mm':[v*MM for v in x['box']],'layers':[1,2],'kind':'keepout','label':'native-npth:'+x['id']} for x in boxes]
def assert_preserved(before,after,stage=None):
    old,_=objects(before)
    if not old:return
    new,_=objects(after)
    if old!=new:raise ValueError('locked native NPTH/paired COPPER keepout geometry or ID changed')
    # Unrecognized added standalone PADs must never hide behind the
    # recognized-pair subset. Copper-stage extra REGIONs are governed by
    # the existing explicit keepout-created evidence gate, not this subset.
    for tag in ('PAD','REGION'):
        if tag=='REGION' and stage=='copper':continue
        a={i:o for t,i,o in before if t==tag and o}
        b={i:o for t,i,o in after if t==tag and o}
        if a!=b:raise ValueError('unexpected actual standalone '+tag+' altered/added/removed with protected mechanical geometry')
    prior={i:o for t,i,o in before if t=='POLY' and o and o.get('polyType')=='BOARD_OUTLINE'}
    curr={i:o for t,i,o in after if t=='POLY' and o and o.get('polyType')=='BOARD_OUTLINE'}
    if prior!=curr:raise ValueError('board outline changed with fixed native mechanical geometry')
    locked={i:o for t,i,o in before if t=='COMPONENT' and o and o.get('locked') is True}
    newcomp={i:o for t,i,o in after if t=='COMPONENT' and o}
    for i,o in locked.items():
        n=newcomp.get(i,{})
        if any(n.get(k)!=o.get(k) for k in ('x','y','angle','locked','layerId','groupId')):raise ValueError('locked mechanical-axis component changed')


def locked_refs(rows):
    byid={i:o for t,i,o in rows if t=='COMPONENT' and o}
    out=set();seen=set()
    for t,i,o in rows:
        if t!='ATTR' or not o or o.get('key')!='Designator' or not o.get('value'):continue
        ref=o['value'];parent=o.get('parentId')
        if ref in seen:raise ValueError('ambiguous mechanical axis designator')
        seen.add(ref)
        if parent in byid and byid[parent].get('locked') is True and o.get('locked') is True:out.add(ref)
    return out
def axis_binding(rule,parts,footprints,locked,frame):
    """Explicit fixture constraint(s), never inferred from an IC name.

    One legacy dict is retained exactly. Multiple axes must each have a distinct
    actual locked top footprint and non-overlapping explicit exclusion circles.
    """
    if rule is None:return None
    if isinstance(rule,list):
        if not rule:raise ValueError('empty explicit mechanical axes')
        axes=[_axis_one(item,parts,footprints,locked,frame) for item in rule]
        if len({a['ref'] for a in axes})!=len(axes):raise ValueError('duplicate explicit mechanical axis ref')
        for i,a in enumerate(axes):
            for b in axes[i+1:]:
                if math.dist(a['point_mil'],b['point_mil'])<a['radius_mil']+b['radius_mil']-1e-6:
                    raise ValueError('overlapping explicit mechanical axis exclusion circles')
        return axes
    return _axis_one(rule,parts,footprints,locked,frame)


def _axis_one(rule,parts,footprints,locked,frame):
    keys={'ref','footprint','center_mm','radius_mm','tolerance_mm','evidence'}
    if not isinstance(rule,dict) or set(rule)!=keys or not isinstance(rule['evidence'],str) or not rule['evidence'].strip():raise ValueError('invalid explicit mechanical_axis binding')
    ref=rule['ref'];c=rule['center_mm'];rad=rule['radius_mm'];tol=rule['tolerance_mm']
    if not isinstance(c,list) or len(c)!=2 or not all(number(x) for x in c) or not number(rad) or not number(tol) or not (0<rad<=25 and 0<tol<=.25):raise ValueError('invalid mechanical axis dimensions')
    if ref not in parts or ref not in locked or footprints.get(ref)!=rule['footprint'] or parts[ref].get('layerId')!=1:raise ValueError('mechanical axis ref/footprint/locked top assembly mismatch')
    point=(c[0]/MM,c[1]/MM);r=rad/MM
    if math.dist((parts[ref]['x']*MM,parts[ref]['y']*MM),c)>tol+1e-8:raise ValueError('locked sensor does not match explicitly requested axis')
    if not frame or not (frame[0]<=point[0]-r and frame[1]<=point[1]-r and frame[2]>=point[0]+r and frame[3]>=point[1]+r):raise ValueError('mechanical axis halo outside fixed frame')
    return dict(rule,point_mil=point,radius_mil=r,box=(point[0]-r,point[1]-r,point[0]+r,point[1]+r))
def axis_records(axis):
    return axis if isinstance(axis,list) else [axis] if axis else []


def axis_body_issue(axis,ref,b):
    for a in axis_records(axis):
        if a['ref']==ref:continue
        x,y=a['point_mil'];d=math.hypot(max(0,b[0]-x,x-b[2]),max(0,b[1]-y,y-b[3]))
        if d<a['radius_mil']-1e-6:return True
    return False
def validate_axis_board(index,rule):
    """Read actual candidate body/pad/hole geometry even after route or pour."""
    if rule is None:return
    from pcb_review import inspect_project
    from native import read,records
    from edit import Document
    from pcb_visual import collect_visual,pad_meta
    from pcb_visual_graphics import instance_transform,geometry_path,pad_shape,hole_shape
    p=inspect_project(index)[2];parts=read(p)['parts'];vis,libs=collect_visual(p,parts);doc=Document(p,'PCB')
    outline=[o for t,i,o in records(p,'PCB') if t=='POLY' and o and o.get('polyType')=='BOARD_OUTLINE']
    if len(outline)!=1 or outline[0]['path'][:1]!=['R'] or any(outline[0]['path'][5:]):raise ValueError('mechanical axis requires original rectangular frame')
    q=outline[0]['path'];frame=(q[1],q[2]-q[4],q[1]+q[3],q[2])
    locked=locked_refs([(t,i,o) for _,t,i,o in doc.rows])
    axis=axis_binding(rule,parts,vis['footprint_bindings'],locked,frame)
    if vis['missing_footprints']:raise ValueError('mechanical axis body evidence missing')
    def rect(path,w=0):
        x=path.boundingRect();return (x.left()-w,-x.bottom()-w,x.right()+w,-x.top()+w)
    for ref,part in parts.items():
        tr=instance_transform(part);fp=vis['footprint_bindings'][ref];bbs=[]
        for k,pad in libs[fp].items():
            meta=pad_meta(k,pad,ref,part);bbs.append(rect(tr.map(pad_shape(meta))))
            hole=hole_shape(meta)
            if not hole.isEmpty():bbs.append(rect(tr.map(hole)))
        for v in vis['footprints'][fp]:
            if v.get('category') in ('body','silk','hole'):bbs.append(rect(tr.map(geometry_path(v)),v.get('width',0)/2))
        if not bbs:raise ValueError('mechanical axis body geometry missing: '+ref)
        for b in bbs:
            if axis_body_issue(axis,ref,b):raise ValueError('mechanical axis halo body/pad/hole collision '+ref)
    statics,holes=objects(list(records(p,'PCB')),frame)
    for h in holes:
        if axis_body_issue(axis,'@npth',h['box']):raise ValueError('mechanical axis crosses actual fixed hole/washer zone')
