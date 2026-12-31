"""New straight GND outer rectangles: serialize on the observed native grid.

This is a prospective path calculation, not evidence of native cache stability
or manufacturing clearance. Existing pours, power corridors, exclusions and
unsupported contours are not adjusted.
"""
from fractions import Fraction
from math import ceil,floor,isfinite
from shapely.geometry import box
from copper_generation_margin import generation_edge_mm

MM=Fraction(127,5000)  # native mil
GRID=Fraction(1,10000)  # actual saved POUR definition coordinate grid

def need(ok,msg):
    if not ok:raise ValueError("GND native-grid rectangle: "+msg)

def frac(x):
    need(type(x) in (int,float) and isfinite(x),"unsupported native coordinate")
    return Fraction(str(x))

def native_bounds(cmds):
    """Exact rational native bounds of a verified straight rectangle only."""
    if len(cmds)==1 and len(cmds[0])==6 and cmds[0][0]=="R":
        x,y,w,h,r=map(frac,cmds[0][1:])
        need(w>0 and h>0 and r==0,"nonstraight rectangle")
        return x,y-h,x+w,y
    need(len(cmds)>=5 and len(cmds[0])==3 and cmds[0][0]=="M" and cmds[-1]==["Z"]
         and all(len(c)==3 and c[0]=="L" for c in cmds[1:-1]),"unsupported straight rectangle contour")
    points=[tuple(map(frac,c[1:])) for c in cmds[:-1]]
    if points[-1]==points[0]:points.pop()
    need(len(points)>=4 and len(set(points))==len(points),"degenerate rectangle contour")
    lo=min(x for x,y in points);hi=max(x for x,y in points)
    bot=min(y for x,y in points);top=max(y for x,y in points)
    corners={(lo,bot),(lo,top),(hi,bot),(hi,top)}
    need(lo<hi and bot<top and corners<=set(points),"nonrectangular contour")
    # Each edge must be on the outer boundary, no diagonal, reversals,
    # missing corner or interior step. Sum perimeter exactly once.
    length=Fraction(0)
    for (x,y),(u,v) in zip(points,points[1:]+points[:1]):
        need((x==u and x in (lo,hi) and y!=v) or (y==v and y in (bot,top) and x!=u),
             "nonstraight rectangle edge")
        length+=abs(x-u)+abs(y-v)
    need(length==2*(hi-lo+top-bot),"backtracking/nonrectangular contour")
    return lo,bot,hi,top

def _native_number(value):
    n=float(value)
    need(isfinite(n) and frac(n)==value,"native grid coordinate cannot serialize exactly")
    return n

def generate(commands,outline,region,policy):
    """Inward ceil/floor directly in native coordinates before createPolygon."""
    bounds=native_bounds(commands)
    # Independently match the actual decoded board and the original outer
    # generation region. Refuse any cutout/exclusion/approximate contour.
    if commands[0][0]=="R":
        _,x,y,w,h,_=commands[0]
        projected=box(x*float(MM),(y-h)*float(MM),(x+w)*float(MM),y*float(MM))
    else:
        projected=box(*(float(v)*float(MM) for v in bounds))
    edge=frac(generation_edge_mm(policy))
    need(outline.equals(projected) and region.equals(projected.buffer(-float(edge),join_style=2)),
         "not the exact unexcluded physical outer generation rectangle")
    l,b,r,t=bounds;inset=edge/MM
    snapped=(ceil((l+inset)/GRID)*GRID,ceil((b+inset)/GRID)*GRID,
             floor((r-inset)/GRID)*GRID,floor((t-inset)/GRID)*GRID)
    x0,y0,x1,y1=snapped
    minimum=min(x0-l,y0-b,r-x1,t-y1)*MM
    need(x0<x1 and y0<y1 and (x1-x0)*(y1-y0)*MM*MM>=4 and minimum>=edge,
         "no legal native-grid rectangle inside original guard")
    x0,y0,x1,y1=map(_native_number,snapped)
    physical=box(x0*float(MM),y0*float(MM),x1*float(MM),y1*float(MM))
    # Also agree with the existing physical geometry engine, without an
    # outward epsilon or a silent nearest-grid round.
    need(region.covers(physical),"native-grid coordinates outside physical generation region")
    path=[x0,y0,"L",x0,y1,x1,y1,x1,y0,x0,y0]
    proof=dict(method="new_gnd_rectangle_inward_native_grid",native_grid_mil=float(GRID),
               native_grid_mm=float(GRID*MM),source_outline_bounds_mil=[float(v) for v in bounds],
               path_bounds_mil=list(map(_native_number,snapped)),minimum_exact_outer_edge_mm=float(minimum),
               requested_generation_edge_mm=float(edge),prospective_area_delta_mm2=region.area-physical.area,
               manufactured_clearance_verified=False,native_cache_stability_verified=False)
    return path,proof

def verify_saved(commands,proof):
    """Check the saved new rectangle's exact native-grid corners, not its preview."""
    need(isinstance(proof,dict) and proof.get("method")=="new_gnd_rectangle_inward_native_grid",
         "missing exact generated-grid evidence")
    actual=native_bounds(commands)
    expected=tuple(map(frac,proof["path_bounds_mil"]))
    need(actual==expected and all(v/GRID==int(v/GRID) for v in actual),
         "saved GND definition differs from exact generated native-grid coordinates")
    # Additional vertices on straight sides must themselves also be grid
    # points; they cannot change the actual rectangular shape.
    if commands[0][0]!="R":
        need(all(frac(v)/GRID==int(frac(v)/GRID) for c in commands[:-1] for v in c[1:]),
             "saved GND contour has off-grid coordinates")
    return True
