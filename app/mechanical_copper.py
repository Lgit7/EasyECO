"""Strict physical support for existing locked rectangular NPTH keepouts.

Never removes copper outside an exactly matched NON_PLATED drill opening;
native region and hole records are retained verbatim. No approval implied.
"""
import math,re
from shapely.geometry import Point,box
from static_mechanical import objects,MM

def fixed_pairs(rows,outline):
    frame=tuple(v/MM for v in outline.bounds)
    keep,pairs=objects(rows,frame)
    if not pairs:return []
    # No unrelated standalone mechanical object rides on this support.
    if {i for t,i,b in rows if t=='PAD' and b}!={i for t,i in keep if t=='PAD'}:
        raise ValueError('unrecognized standalone PAD alongside fixed NPTH')
    return pairs

def verified_visual_fixed(rows,outline,pads):
    """Map all standalone visual pads to the exact native standalone NPTH records."""
    pairs=fixed_pairs(rows,outline)
    observed=[p for p in pads if not p.get('ref') or not p.get('pin')]
    if not pairs:
        if observed:raise ValueError('unrecognized standalone visual pad')
        return {}
    expected={p['id']:p for p in pairs}
    if len(observed)!=len(expected) or {p.get('id') for p in observed}!=set(expected):
        raise ValueError('standalone visual/native NPTH inventory mismatch')
    for p in observed:
        e=expected[p['id']];h=p.get('hole') or {};shape=p.get('shape') or {};d=e['diameter_mil']
        if (p.get('ref') or p.get('pin') or p.get('net') or p.get('plated') is not False or p.get('layer')!=12
            or p.get('instance') or (p.get('x'),p.get('y'))!=tuple(e['hole_center_mil'])
            or h.get('type')!='ROUND' or h.get('width')!=d or h.get('height')!=d or h.get('dx')!=0 or h.get('dy')!=0
            or shape.get('type')!='ELLIPSE' or shape.get('width')!=d or shape.get('height')!=d):
            raise ValueError('standalone visual/native NPTH geometry mismatch')
    return expected

def require_existing_keepouts(rows,outline,keepouts):
    pairs=fixed_pairs(rows,outline)
    ids={i for p in pairs for i in p['region_ids']}
    if not ids or ids!={r['id'] for r in keepouts}:
        raise ValueError('existing copper/keepout/slot requires explicit polygon plan review')
    return pairs

def drill_parse(raw):
    lines=raw.decode('ascii').splitlines()
    if not lines or lines[0]!=';TYPE=NON_PLATED' or lines[-1]!='M30':
        raise ValueError('unknown or incomplete NON_PLATED drill grammar')
    # Exact observed round metric absolute Excellon format, no slots or secret macros.
    header=[x for x in lines[1:] if x and not x.startswith(';')]
    if len(header)<9 or header[:2]!=['M48','METRIC,LZ,0000.00000']:
        raise ValueError('unknown NON_PLATED drill units')
    try:k=header.index('%')
    except ValueError as e:raise ValueError('missing NON_PLATED header terminator') from e
    if header[k+1:k+3]!=['G05','G90']:raise ValueError('NON_PLATED round absolute mode required')
    apertures={}
    for line in header[2:k]:
        m=re.fullmatch(r'T(\d+)C(\d+\.\d+)',line)
        if not m or m[1] in apertures or not 0<float(m[2])<=25:raise ValueError('invalid NON_PLATED tool')
        apertures[m[1]]=float(m[2])
    active=None;pts=[]
    for line in header[k+3:-1]:
        m=re.fullmatch(r'T(\d+)',line)
        if m and m[1] in apertures:active=apertures[m[1]];continue
        m=re.fullmatch(r'X(-?\d+\.\d+)Y(-?\d+\.\d+)',line)
        if not m or active is None:raise ValueError('unsupported NON_PLATED drill command')
        p=(*map(float,m.groups()),active)
        if not all(math.isfinite(v) for v in p) or p in pts:raise ValueError('invalid duplicate NON_PLATED drill')
        pts.append(p)
    if not pts:raise ValueError('empty NON_PLATED drill')
    return pts

def verify_and_remove(rows,outline,archive,copper):
    pairs=fixed_pairs(rows,outline)
    if not pairs:return copper,{}
    npth_files=[n for n in archive.namelist() if n.lower().endswith('.drl') and 'NPTH' in n.upper()]
    if npth_files!=['Drill_NPTH_Through.DRL']:raise ValueError('missing, repeated or additional NON_PLATED drill inventory')
    raw=archive.read('Drill_NPTH_Through.DRL')
    holes=drill_parse(raw)
    if len(holes)!=len(pairs):raise ValueError('NON_PLATED drill inventory mismatch')
    remaining=list(holes);capture=[]
    for p in pairs:
        x,y=(v*MM for v in p['hole_center_mil'])
        d=p['diameter_mil']*MM
        candidates=[a for a in remaining if math.hypot(a[0]-x,a[1]-y)<.004 and abs(a[2]-d)<.004]
        if len(candidates)!=1:raise ValueError('NON_PLATED drill/native geometry mismatch')
        a=candidates[0];remaining.remove(a)
        disk=Point(a[:2]).buffer(a[2]/2,quad_segs=128)
        zone=box(*(v*MM for v in p['box']))
        if not zone.covers(disk) or not outline.covers(zone):raise ValueError('NON_PLATED drill exceeds verified protected area')
        capture.append(dict(p,drill_mm=list(a),area={},disk=disk,zone=zone))
    from shapely.ops import unary_union
    zones=[p['zone'] for p in capture]
    if any(zones[i].intersection(zones[j]).area>1e-8 for i in range(len(zones)) for j in range(i)):
        raise ValueError('ambiguous overlapping fixed mechanical zones')
    out=dict(copper)
    for layer,g in copper.items():
        for p in capture:
            flashing=g.intersection(p['zone'])
            # Any real copper outside the drilled void is a failure, even if a net
            # would otherwise pass graph connectivity. No allowed-area waiver.
            if flashing.difference(p['disk']).area>1e-12:raise ValueError('actual copper reaches fixed mechanical keepout outside drilled void')
            p['area'][str(layer)]=dict(raw_flash_inside_drill_mm2=flashing.area,remaining_keepout_mm2=0.)
        out[layer]=g.difference(unary_union([p['disk'] for p in capture]))
        if out[layer].is_empty or not out[layer].is_valid:raise ValueError('empty or invalid physical copper after NON_PLATED drill')
    proof=dict(method='exact native locked paired COPPER keepout + NON_PLATED drill bijection; discard only copper inside bounded physical drilled void',
               raw_copper_area_mm2={str(l):g.area for l,g in copper.items()},
               holes=[{k:v for k,v in p.items() if k not in ('disk','zone')} for p in capture])
    return out,proof
