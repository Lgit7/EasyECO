"""Strict exact geometry witness for top-side plated round offset drills.
Source: actual native pad axes (x,y,angle), instance rotation, measured Excellon decimal metric drill, and actual copper polygons.
No tolerance waiver for a nominal pad centre. Bottom-mirrored offset, shaped holes, ambiguous or mismatched drills stay unsupported.
"""
import math
from shapely.geometry import Point
MM=.0254
# The strict native drill grammar in copper/release is METRIC,LZ,0000.00000.
# 0.00005 mm includes 5-decimal coordinate quantisation + source mil precision,
# but cannot swallow the measured 0.000816 mm offset of a real KF128L terminal.
TOL_MM=.00005

def _finite(*v):
    if not all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) for x in v):
        raise ValueError('nonfinite offset round hole geometry')
def _rotate(x,y,degrees):
    a=math.radians(degrees);return x*math.cos(a)-y*math.sin(a),x*math.sin(a)+y*math.cos(a)

def expected_round(pad):
    h=pad.get('hole') or {};c=pad.get('instance') or {}
    if pad.get('plated') is not True or pad.get('layer')!=12 or h.get('type')!='ROUND':
        raise ValueError('actual plated round PTH required')
    dx,dy=h.get('dx',0),h.get('dy',0)
    _finite(pad.get('x'),pad.get('y'),pad.get('angle'),c.get('x'),c.get('y'),c.get('angle'),dx,dy,h.get('width'),h.get('height'))
    if h['width']<=0 or abs(h['width']-h['height'])>.001:
        raise ValueError('not exact positive round hole')
    if c.get('layer')!=1:
        raise ValueError('bottom-mirrored offset PTH unsupported')
    if dx==dy==0:
        raise ValueError('offset adapter expects nonzero source offset')
    ox,oy=_rotate(dx,dy,pad['angle'])
    cx,cy=_rotate(pad['x']+ox,pad['y']+oy,c['angle'])
    return (c['x']+cx)*MM,(c['y']+cy)*MM,h['width']*MM

def unique_actual(pad,drills,used=()):
    x,y,d=expected_round(pad)
    found=[]
    for i,t in enumerate(drills):
        a,b,c=t;_finite(a,b,c)
        if math.hypot(x-a,y-b)<=TOL_MM and abs(c-d)<=TOL_MM:found.append((i,t))
    if len(found)!=1 or found[0][0] in used:
        raise ValueError('unmatched/ambiguous/already claimed actual offset plated drill')
    return found[0]

def complete_annulus(copper_shape,actual):
    x,y,d=actual;_finite(x,y,d)
    if d<=0 or copper_shape.is_empty or not copper_shape.is_valid:
        return False
    # Actual manufactured drill-derived ring, not nominal pad projection.
    ann=Point(x,y).buffer(d/2+.015,quad_segs=96).difference(Point(x,y).buffer(d/2,quad_segs=96))
    return ann.difference(copper_shape).area<=1e-7

