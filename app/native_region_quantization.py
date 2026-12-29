"""Generated power POURS only: reject or remove an isolated one-quantum A-B-A
spur before serialization. Never repair an existing native or CAM evidence file.
"""
import math
from shapely.geometry import Polygon, Point
MM = .0254
STEP = .0001 * MM

def _snap(x): return round(x / MM, 4) * MM
def _ring(p): return [tuple(_snap(v) for v in xy) for xy in p.exterior.coords[:-1]]
def _valid(p): return not p.is_empty and p.is_valid and not p.interiors and p.area > 0

def serializable_region(original, allowed, route, anchors):
    if original.geom_type != 'Polygon' or not _valid(original):
        raise ValueError('invalid source power region')
    points = list(original.exterior.coords)[:-1]
    rounded = _ring(original)
    snapped = Polygon(rounded)
    if _valid(snapped):
        return original, None
    removable = []
    for i in range(len(rounded)):
        a, b, c = (rounded[(i+j) % len(rounded)] for j in range(3))
        if a == c and a != b and math.dist(a, b) <= math.sqrt(2)*STEP*(1+1e-7):
            removable.append(i)
    if len(removable) != 1 or len(points) < 6:
        raise ValueError('power region loses native-grid topology (not a unique one-quantum spike)')
    i = removable[0]
    discard = {(i+1) % len(points), (i+2) % len(points)}
    out = Polygon([xy for j, xy in enumerate(points) if j not in discard])
    if not _valid(out):
        raise ValueError('power region correction changes source topology')
    physical = Polygon(_ring(out))
    if not _valid(physical):
        raise ValueError('power region remains invalid at native precision')
    removed_or_added = original.symmetric_difference(out)
    # Absolute local difference is capped at one quantum times the immediate
    # neighbourhood (a long, nearly-collinear jaw can otherwise be disguised).
    if (original.exterior.hausdorff_distance(out.exterior) > 2*STEP
            or removed_or_added.area > 1e-5
            or original.exterior.hausdorff_distance(physical.exterior) > 3*STEP
            or original.symmetric_difference(physical).area > .001):
        raise ValueError('power region correction exceeds position or area tolerance')
    if (not allowed.covers(removed_or_added) or not allowed.covers(physical)
            or not physical.covers(route.intersection(original))
            or any(not physical.covers(Point(a['xy'])) for a in anchors if original.covers(Point(a['xy'])))):
        raise ValueError('power region correction unproven against copper constraints or electrical anchors')
    return out, dict(method='isolated_one_native_quantum_backtrack',removed_vertices=2,
        native_grid_mm=STEP, source_area_delta_mm2=removed_or_added.area,
        native_area_delta_mm2=original.symmetric_difference(physical).area,
        native_boundary_distance_mm=original.exterior.hausdorff_distance(physical.exterior),
        caveat='pre-generation geometry only; native/CAM still required')
