"""Preserve a proven native circular milling feature through placement/routing.
Only previously explicit, both-layer rectangular mechanical exclusions may
authorize the temporary geometry model; this is not a native CAM check.
"""
import math
from shapely.geometry import box
from milled_cutout import native_cutouts,physical_outline
from static_mechanical import MM

def _rows(rows):
    cuts=native_cutouts(rows)
    ids={c['id'] for c in cuts}
    return {('FILL',i):o for t,i,o in rows if t=='FILL' and i in ids},cuts

def frame_validate(cuts,frame_mil):
    if not cuts:return
    if not isinstance(frame_mil,(tuple,list)) or len(frame_mil)!=4 or not all(type(v) in (int,float) and math.isfinite(v) for v in frame_mil):
        raise ValueError('native circular cutout requires verified fixed rectangular outer frame')
    physical_outline(box(*(v*MM for v in frame_mil)),cuts)

def locked_cutouts(rows,frame_mil=None,*,require_frame=True):
    kept,cuts=_rows(rows)
    if require_frame:frame_validate(cuts,frame_mil)
    return kept,cuts

def protected_boxes(cuts,frame_mil,declared,edge_mm):
    if not cuts:return []
    frame_validate(cuts,frame_mil)
    if type(edge_mm) not in (int,float) or not math.isfinite(edge_mm) or edge_mm<=0 or not isinstance(declared,list):
        raise ValueError('exact circular cutout needs explicit authorized clearance geometry')
    valid=[]
    for p in declared:
        if not isinstance(p,dict):continue
        q=p.get('rect_mm');layers=p.get('layers')
        if (p.get('kind','keepout')!='keepout' or p.get('nets') or not isinstance(p.get('label'),str) or not p['label'].strip()
            or not isinstance(layers,list) or len(layers)!=2 or set(layers)!={1,2} or not isinstance(q,list) or len(q)!=4
            or not all(type(v) in (int,float) and math.isfinite(v) for v in q) or q[0]>=q[2] or q[1]>=q[3]):
            continue
        valid.append(q)
    frame_mm=tuple(v*MM for v in frame_mil)
    out=[]
    for c in cuts:
        x,y=c['center_mm'];radius=c['radius_mm']+edge_mm
        matches=[q for q in valid if q[0]<=x-radius+1e-8 and q[1]<=y-radius+1e-8 and q[2]>=x+radius-1e-8 and q[3]>=y+radius-1e-8]
        if len(matches)!=1:raise ValueError('exact circular cutout missing unique both-layer keepout with requested mechanical edge clearance')
        a,b,d,e=matches[0]
        if a<frame_mm[0]-1e-8 or b<frame_mm[1]-1e-8 or d>frame_mm[2]+1e-8 or e>frame_mm[3]+1e-8:
            raise ValueError('milled exclusion extends beyond fixed board')
        out.append(dict(id=c['id'],kind='milled_cutout',box=[v/MM for v in matches[0]],
                        circle_center_mm=c['center_mm'],circle_radius_mm=c['radius_mm'],edge_mm=float(edge_mm)))
    if any(box(*p['box']).intersection(box(*q['box'])).area>1e-8 for j,p in enumerate(out) for q in out[:j]):
        raise ValueError('overlapping exact circular milling exclusions are ambiguous')
    return out

def validate_route_pads(pads,boxes):
    for p in boxes:
        q=box(*(v*MM for v in p['box']))
        for pad in pads:
            shape=pad.get('pad_shape')
            if shape is None or not shape.is_valid or shape.is_empty:
                raise ValueError('missing actual pad shape for milling clearance')
            if shape.intersects(q):raise ValueError('physical pad intersects fixed milled exclusion: '+str(pad.get('des'))+'.'+str(pad.get('num')))

def assert_preserved(before,after):
    old,old_cuts=_rows(before);new,new_cuts=_rows(after)
    if old!=new:raise ValueError('locked native circular milled contour changed or added/removed')
    if old:
        frame=lambda rows:{i:o for t,i,o in rows if t=='POLY' and o and o.get('polyType')=='BOARD_OUTLINE'}
        if frame(before)!=frame(after):raise ValueError('fixed outer frame changed with locked internal milling contour')
