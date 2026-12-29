"""Bounded prototype for physical enlargement of an existing GND via land.
Geometry proposal only: never changes a drill, marks a board passed, or makes
a file/network call. Caller must supply mapped two-sided CAM, actual drill
and composed board/keepout/clearance geometry. Rebuild and recheck afterwards.
"""
import hashlib,json,math,re
from shapely.geometry import Point
MM=.0254
# Only ordinary documented through-vias. Unknown or custom attributes remain
# untouched rather than applying a change to a potentially special structure.
FIELDS={'partitionId','groupId','netName','locked','zIndex','centerX','centerY',
        'viaDiameter','holeDiameter','viaType','ruleName','unusedInnerLayers',
        'topSolderExpansion','bottomSolderExpansion'}
def _finite(*vs):
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in vs):raise ValueError('finite numeric input required')
def _geom(g,empty=False):
    if not g.is_valid or (g.is_empty and not empty) or (not g.is_empty and g.geom_type not in ('Polygon','MultiPolygon')):raise ValueError('unresolved polygon geometry')
def _keys(obj,keyset):
    if set(obj)!=keyset:raise ValueError('unsupported record or copper layers')
def sha(raw):return hashlib.sha256(raw).hexdigest()
def _editable(body,ground_net):
    return (isinstance(ground_net,str) and bool(ground_net) and body['netName']==ground_net and
            body['locked'] is False and body['viaType']=='NORMAL' and not body['ruleName'] and
            body['unusedInnerLayers']==[] and body['topSolderExpansion'] is None and
            body['bottomSolderExpansion'] is None and body['groupId']==0 and body['partitionId']=='')
def candidate(body, hole, foreign, forbidden, board, *, allowed_od_mil, width_mm, proof_margin_mm,
              clearance_mm, clearance_margin_mm, edge_mm, ground_net):
    """A single policy-listed pad size, or no legal additive trial.
    foreign = non-ground copper by face. forbidden = ALL applicable keepouts,
    nonplated drills/cutouts/other drills with required distances pre-applied
    by the caller. board = actual usable outline including internal cutouts.
    Radial screening is not the proof of a neck or the current capacity.
    """
    _keys(body,FIELDS);_keys(foreign,{1,2});_keys(forbidden,{1,2})
    if not isinstance(ground_net,str) or not ground_net:raise ValueError('explicit single ground net required')
    if not _editable(body,ground_net):return None
    cx,cy=body['centerX']*MM,body['centerY']*MM;od,dr=body['viaDiameter'],body['holeDiameter']
    _finite(body['centerX'],body['centerY'],od,dr,*hole,width_mm,proof_margin_mm,clearance_mm,clearance_margin_mm,edge_mm)
    if len(hole)!=3 or not (od>dr>0 and width_mm>0 and proof_margin_mm>0 and clearance_mm>0 and clearance_margin_mm>0 and edge_mm>0):raise ValueError('missing design or margin')
    if math.hypot(cx-hole[0],cy-hole[1])>.00003 or abs(dr*MM-hole[2])>.00003:raise ValueError('actual plated drill does not match source')
    if not allowed_od_mil or len(allowed_od_mil)>32 or list(allowed_od_mil)!=sorted(set(allowed_od_mil)):raise ValueError('explicit sorted finite size list required')
    _finite(*allowed_od_mil)
    if min(allowed_od_mil)<=0:raise ValueError('non-positive library diameter')
    _geom(board)
    for l in (1,2):_geom(foreign[l],True);_geom(forbidden[l],True)
    # An eroded planar region must reach into the via pad minus the drill.
    # Keep 2 um target-inset and numerical allowance used in the verifier.
    required=width_mm+proof_margin_mm+.0041
    if od*MM-hole[2]>=required:return None
    for od2 in allowed_od_mil:
        if od2<=od or od2*MM-hole[2]<required:continue
        radius=od2*MM/2
        # Circumscribe the physical circle. A tessellated inscribed disk
        # could otherwise let an actual diagonal copper clearance be missed.
        disk=Point(cx,cy).buffer(radius/math.cos(math.pi/384),quad_segs=96)
        if not board.covers(disk) or board.boundary.distance(disk)<edge_mm:continue
        if any(not forbidden[l].is_empty and forbidden[l].intersects(disk) for l in (1,2)):continue
        if any(not foreign[l].is_empty and foreign[l].distance(disk)<clearance_mm+clearance_margin_mm for l in (1,2)):continue
        return od2
    return None
def _unique(items):
    out={}
    for k,v in items:
        if k in out:raise ValueError('duplicate JSON key')
        out[k]=v
    return out
def only_enlarge(raw,expected_sha,changes,*,ground_net):
    """Return revised bytes; changes map ID -> (exact verified source row, new OD).
    Caller must separately establish physical clearance and unchanged context.
    All unselected bytes and all selected fields except viaDiameter are preserved.
    """
    if sha(raw)!=expected_sha or not changes:raise ValueError('stale or empty trial')
    seen=set();lines=raw.splitlines(keepends=True)
    for i,line in enumerate(lines):
        head,sep,tail=line.partition(b'||')
        if not sep:continue
        header=json.loads(head.lstrip(b'\xef\xbb\xbf'),object_pairs_hook=_unique)
        if header.get('type')!='VIA' or header.get('id') not in changes:continue
        ident=header['id']
        if ident in seen:raise ValueError('ambiguous via ID')
        row=json.loads(tail.rstrip(b'|\r\n'),object_pairs_hook=_unique)
        old,new=changes[ident];_keys(row,FIELDS);_finite(new)
        if old!=row or not _editable(row,ground_net) or new<=row['viaDiameter']:raise ValueError('not a matched additive trial')
        # Reject alternate string spellings rather than rewriting a complete record.
        pat=rb'("viaDiameter"\s*:\s*)'+re.escape(str(row['viaDiameter']).encode())+rb'(?=\s*[,}])'
        revised,n=re.subn(pat,lambda q:q[1]+str(new).encode('ascii'),tail)
        if n!=1 or json.loads(revised.rstrip(b'|\r\n'),object_pairs_hook=_unique)!=dict(row,viaDiameter=new):raise ValueError('unexpected edit')
        lines[i]=head+sep+revised;seen.add(ident)
    if seen!=set(changes):raise ValueError('some requested vias absent')
    return b''.join(lines)
