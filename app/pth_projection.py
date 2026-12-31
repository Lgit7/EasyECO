"""Diagnostic attribution of opposite-plane clearance around verified PTH pads.

This module does not change reference_projection.uncovered_mm or authorize
manufacture. The caller must first verify actual plated hole and both copper
contacts using the same-revision native/CAM graph. Unsupported pads and
ambiguous geometry retain the full unexplained gap.
"""
from math import isfinite, hypot, radians, sin, cos, pi
from shapely.geometry import Point, box
from shapely.affinity import rotate, translate
from shapely.errors import GEOSException
from shapely import union_all, from_wkb

MM = .0254
MAX_OBSERVED_CLEARANCE_MM = .35
GEOMETRY_TOLERANCE_MM = .005


def _keys_ok(keys, polygons):
    for layer, idx in keys:
        if layer not in (1, 2) or type(idx) is not int or not 0 <= idx < len(polygons.get(layer, [])):
            return False
    return bool(keys)


def _net_roots(contacts, known, polygons):
    """Union physical contacts, rejecting shared labelled copper even across layers."""
    parent = {}
    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for keys in contacts.values():
        if not _keys_ok(keys, polygons):
            return None, None
        first = find(tuple(keys[0]))
        for k in keys[1:]:
            parent[find(tuple(k))] = first
    root_nets = {}
    for name, keys in contacts.items():
        if name in known:
            label = known[name] or ("NC:" + name)
            root_nets.setdefault(find(tuple(keys[0])), set()).add(label)
    return find, root_nets


def _rectangular_land(name, net, probe, native, drill):
    """Exact saved top-side rectangular PTH, and its actual centred drill.

    The manufacturing caller supplies these ONLY after same-revision archive
    and design binding, unique native pad and unique plated drill ownership.
    Probe shape R alone is never evidence of a rectangle.
    """
    if not isinstance(native, dict) or not isinstance(drill, (tuple,list)) or len(drill)!=3:
        return None
    shape=native.get("shape",{})
    h=native.get("hole",{})
    inst=native.get("instance",{})
    if (native.get("known") is not True or native.get("plated") is not True
        or native.get("net")!=net or native.get("layer")!=12 or inst.get("layer")!=1
        or not native.get("id") or not native.get("ref") or not native.get("pin")
        or native["ref"]+"_"+str(native["pin"])!=name
        or probe.get("PIN_NAME")!=name or probe.get("LAYER")!="T"
        or shape.get("type")!="RECT" or shape.get("radius")!=0
        or h.get("type")!="ROUND" or h.get("radius")!=0
        or h.get("dx")!=0 or h.get("dy")!=0):
        return None
    v=[shape[k] for k in ("width","height")]+[h[k] for k in ("width","height")]
    v += [native[k] for k in ("x","y","angle")]+[inst[k] for k in ("x","y","angle")]
    v += [probe[k] for k in ("PIN_X","PIN_Y","PAD_SIZEX","PAD_SIZEY","PAD_ANGLE","HOLE_SIZE","HOLE_LEN")]+list(drill)
    if not all(type(x) in (int,float) and isfinite(x) for x in v):
        return None
    w,hgt,d,e=v[:4]
    if min(w,hgt,d,e)<=0 or abs(d-e)>1e-6:
        return None
    a=radians(inst["angle"])
    x=(inst["x"]+native["x"]*cos(a)-native["y"]*sin(a))*MM
    y=(inst["y"]+native["x"]*sin(a)+native["y"]*cos(a))*MM
    angle=(inst["angle"]+native["angle"])%180
    # Probe dimensions use native mil precision, and round Excellon is
    # decimal mm. The same exact centre is required, not a nearby hole.
    tol=.00005
    if (hypot(probe["PIN_X"]*MM-x,probe["PIN_Y"]*MM-y)>tol
        or abs(probe["PAD_SIZEX"]-w)>.003 or abs(probe["PAD_SIZEY"]-hgt)>.003
        or abs(probe["HOLE_SIZE"]-d)>.003 or abs(probe["HOLE_LEN"]-e)>.003
        or abs((probe["PAD_ANGLE"]-angle+90)%180-90)>.003
        or hypot(drill[0]-x,drill[1]-y)>tol or abs(drill[2]-d*MM)>tol
        or drill[2]<=0 or min(w,hgt)*MM/2-drill[2]/2<.015):
        return None
    land=translate(rotate(box(-w*MM/2,-hgt*MM/2,w*MM/2,hgt*MM/2),angle,origin=(0,0)),x,y)
    # Circumscribe, rather than inscribe, the actual drilled annular margin;
    # no positive buffer on the detected copper may conceal a missing ring.
    annulus=Point(*drill[:2]).buffer((drill[2]/2+.015)/cos(pi/(4*96)),quad_segs=96)
    if not land.covers(annulus):
        return None
    return land,annulus,x,y


def regions_for_net(net, seen, known, contacts, polygons, pin_layers, ground, *,
                    rectangular_pads=None, round_drills=None, reference_net="GND"):
    """Return JSON-compatible diagnostic regions keyed by physical copper layer.

    Credit circular, centred plated round contacts as before. Rectangular
    lands additionally require exact native rectangle, verified probe and
    actual unique drill from the revision-bound manufacturing caller. Clip to
    the bounded land; adjacent routing or a large void cannot expand it.
    Measured same-revision pad-to-GND separation must
    be positive and <= .35 mm; the geometric tolerance is .005 mm. A slot,
    unsupported pad, incomplete contact, root label ambiguity, unrealistically
    large separation or absent nearby GND is not classified as pad clearance.
    """
    out = {"1": [], "2": []}
    if not isinstance(net, str) or not net or net.upper() == "GND" or net==reference_net:
        return out
    try:
        find, root_nets = _net_roots(contacts, known, polygons)
        if find is None:
            return out
        for name, pin in seen.items():
            if known.get(name) != net or pin.get("NET_NAME") != net or pin.get("PIN_TYPE") != "DIP":
                continue
            shape = pin.get("PAD_SHAPE")
            if shape not in ("C","R") or set(pin_layers.get(name, [])) != {1, 2}:
                continue
            keys = contacts.get(name, [])
            if len(keys) != 2 or {k[0] for k in keys} != {1, 2} or not _keys_ok(keys, polygons):
                continue
            if root_nets.get(find(tuple(keys[0]))) != {net}:
                continue
            if shape == "R":
                if (rectangular_pads is None or round_drills is None
                    or len(pin_layers.get(name, []))!=2):
                    continue
                native=rectangular_pads.get(name)
                drill=round_drills.get(name)
                try:
                    # A shared/reused physical drill is not a unique terminal.
                    if drill is None or sum(tuple(v)==tuple(drill) for v in round_drills.values())!=1:
                        continue
                    witness=_rectangular_land(name,net,pin,native,drill)
                except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError,GEOSException):
                    continue
                if witness is None:
                    continue
                land,annulus,x,y=witness
                center=Point(x,y)
            else:
                sx, sy, hx, hy = (float(pin[k])*MM for k in ("PAD_SIZEX", "PAD_SIZEY", "HOLE_SIZE", "HOLE_LEN"))
                x, y = (float(pin[k])*MM for k in ("PIN_X", "PIN_Y"))
                if not all(isfinite(v) for v in (sx, sy, hx, hy, x, y)) or min(sx, sy, hx, hy) <= 0:
                    continue
                if abs(sx-sy) > .001 or abs(hx-hy) > .001 or hx >= sx:
                    continue
                radius = min(sx, sy)/2
                if radius-hx/2 < .015:
                    continue
                center = Point(x, y)
                land = center.buffer(radius, quad_segs=32)
            # Both sides must demonstrate a local pad, not just a centre hit.
            local = {}
            for layer, idx in keys:
                island = polygons[layer][idx]
                if not island.is_valid or not island.covers(center):
                    break
                pad = island.intersection(land)
                if not pad.is_valid or pad.is_empty or pad.area < .98*land.area:
                    break
                # Rectangular lands need >98% actual native shape, including
                # the full actual drill margin on BOTH layers. Circular
                # handling and its historic tolerance remain unchanged.
                if shape == "R":
                    # Also apply the existing independent exact-rectangle
                    # CAM serialization margin (cam_probe_identity): a small
                    # missing corner or neighbouring trace is not a pad land.
                    if (pad.geom_type!="Polygon" or pad.interiors
                        or pad.area<=.98*land.area or not pad.covers(annulus)
                        or land.difference(pad).area>land.area*.0005
                        or not pad.buffer(.0002).covers(land)):
                        break
                elif not pad.buffer(.001).covers(center.buffer(hx/2+.015, quad_segs=16)):
                    break
                local[layer] = pad
            if set(local) != {1,2}:
                continue
            for layer, pad in local.items():
                plane = ground.get(layer)
                if plane is None or plane.is_empty or not plane.is_valid:
                    continue
                if pad.intersects(plane):
                    continue
                clearance = pad.distance(plane)
                if not isfinite(clearance) or not 0 < clearance <= MAX_OBSERVED_CLEARANCE_MM:
                    continue
                # Use the measured *nearest* clearance plus only a small CAM
                # polygon approximation tolerance. Irregular gaps extending
                # beyond this are deliberately left in away_from_pth_mm.
                zone = pad.buffer(clearance+GEOMETRY_TOLERANCE_MM, quad_segs=32)
                if zone.is_empty or not zone.is_valid:
                    continue
                entry={
                    "pin": name, "net": net, "layer": layer,
                    "center_mm": [x,y], "physical_local_pad_area_mm2": pad.area,
                    "measured_pad_ground_clearance_mm": clearance,
                    "geometry_tolerance_mm": GEOMETRY_TOLERANCE_MM,
                    "geometry_wkb_hex": zone.wkb_hex,
                    "evidence": "valid CAM plated-contact island clipped to circular probe pad; diagnostic only",
                }
                if shape == "R":
                    entry.update(native_pad_id=native["id"],actual_plated_drill_mm=list(drill),
                        native_rectangle_area_mm2=land.area,
                        evidence="same-revision CAM plated-contact island clipped to verified native rectangle; diagnostic only")
                out[str(layer)].append(entry)
        return out
    except (KeyError, ValueError, TypeError, IndexError, ArithmeticError, GEOSException):
        return {"1": [], "2": []}


def detail(row, path, plane, layer):
    """Accumulate near/far for one route segment on layer 1 or 2.

    No changes to length_mm, uncovered_mm or the strict pass/fail gate.
    """
    gap = path.difference(plane)
    near = 0.0
    try:
        other = 3-layer
        zones = []
        for entry in row.get("pth_regions_by_layer", {}).get(str(other), []):
            if entry.get("layer") != other:
                continue
            g = from_wkb(bytes.fromhex(entry["geometry_wkb_hex"]))
            if g.is_valid and not g.is_empty:
                zones.append(g)
        if layer in (1, 2) and zones:
            near = min(gap.length, max(0.0, gap.intersection(union_all(zones)).length))
    except (KeyError, ValueError, TypeError, IndexError, ArithmeticError, GEOSException):
        near = 0.0
    row["near_pth_mm"] = row.get("near_pth_mm", 0.0) + near
    row["away_from_pth_mm"] = row.get("away_from_pth_mm", 0.0) + max(0.0, gap.length-near)


