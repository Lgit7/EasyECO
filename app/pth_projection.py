"""Diagnostic attribution of opposite-plane clearance around verified PTH pads.

This module does not change reference_projection.uncovered_mm or authorize
manufacture. The caller must first verify actual plated hole and both copper
contacts using the same-revision native/CAM graph. Unsupported pads and
ambiguous geometry retain the full unexplained gap.
"""
from math import isfinite
from shapely.geometry import Point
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


def regions_for_net(net, seen, known, contacts, polygons, pin_layers, ground):
    """Return JSON-compatible diagnostic regions keyed by physical copper layer.

    Currently credit only circular, centred plated round contacts already
    validated by the caller. The local copper island is clipped to the pad's
    bounded probe disk; an arbitrary routed island or large void cannot expand
    the attribution region. Measured same-revision pad-to-GND separation must
    be positive and <= .35 mm; the geometric tolerance is .005 mm. A slot,
    non-round pad, incomplete contact, root label ambiguity, unrealistically
    large separation or absent nearby GND is not classified as pad clearance.
    """
    out = {"1": [], "2": []}
    if not isinstance(net, str) or not net or net.upper() == "GND":
        return out
    try:
        find, root_nets = _net_roots(contacts, known, polygons)
        if find is None:
            return out
        for name, pin in seen.items():
            if known.get(name) != net or pin.get("NET_NAME") != net or pin.get("PIN_TYPE") != "DIP":
                continue
            if pin.get("PAD_SHAPE") != "C" or set(pin_layers.get(name, [])) != {1, 2}:
                continue
            keys = contacts.get(name, [])
            if len(keys) != 2 or {k[0] for k in keys} != {1, 2} or not _keys_ok(keys, polygons):
                continue
            if root_nets.get(find(tuple(keys[0]))) != {net}:
                continue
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
            disk = center.buffer(radius, quad_segs=32)
            # Both sides must demonstrate a local pad, not just a centre hit.
            local = {}
            for layer, idx in keys:
                island = polygons[layer][idx]
                if not island.is_valid or not island.covers(center):
                    break
                pad = island.intersection(disk)
                if not pad.is_valid or pad.is_empty or pad.area < .98*disk.area:
                    break
                # Check the known annulus at multiple azimuths; no mere centre.
                if not pad.buffer(.001).covers(center.buffer(hx/2+.015, quad_segs=16)):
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
                out[str(layer)].append({
                    "pin": name, "net": net, "layer": layer,
                    "center_mm": [x,y], "physical_local_pad_area_mm2": pad.area,
                    "measured_pad_ground_clearance_mm": clearance,
                    "geometry_tolerance_mm": GEOMETRY_TOLERANCE_MM,
                    "geometry_wkb_hex": zone.wkb_hex,
                    "evidence": "valid CAM plated-contact island clipped to circular probe pad; diagnostic only",
                })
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


