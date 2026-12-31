"""Optional removal of generated, fully contained main-rail segments only.
A proposal is never electrical evidence. Require same-run native and CAM proof.
"""
import json, math, hashlib, re
from collections import Counter
from pathlib import Path
from shapely.geometry import Polygon,LineString,MultiPoint,Point
from shapely.ops import unary_union
from native import records,numbered_records
MM=.0254

def envelope(route,centres,width,allowed):
    """Build a compact pad-bank, with the trial route as a geometry witness.

    A bank is driven by all proven current anchors, not by arbitrarily widening
    a trace or borrowing another board's copper. For a compact triad or branch
    group, include the area between anchors even when its trial lines formed a
    V. Native repour must still prove thermal contacts and copper graph. Wide
    or dispersed groups retain their conservative routed corridor.
    """
    corridor=route.buffer(width/2,cap_style=3,join_style=2)
    bank=MultiPoint([a['xy'] for a in centres]).convex_hull
    region=bank.buffer(width/2,cap_style=3,join_style=2)
    relevant=region.union(corridor)
    def valid(g):
        return g.geom_type=='Polygon' and g.is_valid and not g.interiors and allowed.covers(g)
    if (region.area<=1.35*corridor.area and region.covers(route.buffer(width*.16))
            and valid(region)):
        return region,'anchor_bank'
    # Three or more compact power anchors can justify a filled bank rather
    # than a long skinny V-shaped polygon. Bound the expansion to 2x the
    # verified trial-route corridor and require nearly the entire route to
    # traverse the bank. Two endpoints do not justify extra triangular area.
    if (len(centres)>=3 and route.length>0 and corridor.area>0
            and route.intersection(region).length>=.98*route.length
            and relevant.area<=2.0*corridor.area and valid(relevant)):
        return relevant,'anchor_bank_union'
    return corridor.intersection(allowed),'routed_corridor'

def proposals(rows,proof,protected):
    refs={k for t,i,b in rows if t=='TEARDROP' and b for k in b.get('refs',[])}
    offers={}
    for p in proof:
        if p['net'] in protected or p['net'].upper() in protected:continue
        bank=unary_union([Polygon(r) for r in p.get('boundaries_mm',[])])
        paths=unary_union([LineString(l) for l in p['route_polylines']])
        for t,i,b in rows:
            if t!='LINE' or i in refs or not b or b.get('locked') or b.get('groupId') or b.get('partitionId'):continue
            if (b.get('netName'),b.get('layerId'))!=(p['net'],p['layer']):continue
            seg=LineString([(b[e+'X']*MM,b[e+'Y']*MM) for e in ('start','end')])
            if not paths.buffer(.00001).covers(seg):continue
            if not bank.covers(seg.buffer(b['width']*MM/2+.025)):continue
            # Thermal relief around drilled terminals is not guaranteed solid.
            if any(a.get('through') and seg.distance(Point(a['xy']))<1.65 for a in p['anchors']):continue
            offers[i]=b
    return offers

def apply(board,offers):
    data=board.read_bytes().splitlines(keepends=True)
    matched=set()
    for line,t,i,b in numbered_records(board,'PCB'):
        if t=='LINE' and i in offers:
            if b!=offers[i] or i in matched:raise ValueError('stale or ambiguous route edit')
            data[line]=b'';matched.add(i)
    if not matched or matched!=set(offers):raise ValueError('no exact editable rail set')
    board.write_bytes(b''.join(data))

def receipt(offers):
    return Counter(json.dumps(['LINE',i,b],sort_keys=True,ensure_ascii=False) for i,b in offers.items())

def protect(policy):
    blocked={'GND','SW','LX','FB','BOOT','BST','PH','PHASE','SW_NODE'}
    topo=policy.get('power_topology',{})
    blocked.update(policy.get('ground_nets',[]))
    blocked.update(topo.get('switch_nets',[]))
    for row in topo.get('stages',[]):
        blocked.update(row.get(k) for k in ('switch_net','feedback_net','bootstrap_net'))
    return {q for n in blocked if isinstance(n,str) for q in (n,n.upper())}


def surviving(edits,mapped):
    good=set()
    for i,r in edits.items():
        g=mapped.get((r['netName'],r['layerId']))
        line=LineString([(r[k+'X']*MM,r[k+'Y']*MM) for k in ('start','end')])
        if g is not None and g.buffer(.001).covers(line.buffer(r['width']*MM/2,quad_segs=24)):
            good.add(i)
    return good

def eligible(index,context):
    """Shared gate: only copper of a proven new, local auto-routed copy.
    Do not infer ownership from the current drawing or from a receipt alone.
    """
    from skill_copper_stage import binding,inspect_project
    policy=context.get('policy',{})
    history=context.get('previous') or []
    origin=context.get('source_index')
    if not (policy.get('route_engine')=='local' and policy.get('power_copper_plan')
            and not policy.get('teardrop_allowed_nets') and origin and history):
        return False
    prior=history[-1]
    if (prior.get('stage')!='route' or prior.get('status')!='passed'
            or prior.get('output_binding')!=binding(index)
            or context.get('source_binding')!=binding(origin)):
        return False
    from region_preview import collect_regions
    rows=list(records(inspect_project(origin)[2],'PCB'))
    # Any pre-existing copper on any layer is protected, including existing
    # vias, fills, pours, and teardrops. Footprint pads are not routes.
    layers=set(collect_regions(rows)['copper_layers'])
    return not any(t in {'VIA','TEARDROP','POUR','POURED'} and b
                   or t in {'LINE','ARC','FILL','POLY'} and b
                   and b.get('layerId') in layers
                   for t,i,b in rows)


def passive_return_eligible(parts,policy):
    """Prove a narrowly recognized passive distribution graph from nets.
    Ref names alone are insufficient. Each rail must belong to a declared
    main current bank; every branch has a single disjoint diode path, output
    connector, reservoir cap and optional complete LED-resistor branch.
    This class is only permission to try on a copy, not a current rating.
    """
    if not parts:return False
    by_kind={k:[] for k in ('CN','D','C','LED','R')}
    for ref,p in parts.items():
        m=re.fullmatch(r'(CN|J|LED|R|C|D)[0-9]+',ref)
        pins=p.get('pins',{})
        if not m or len(pins)!=2 or len(set(pins.values()))!=2 or not all(isinstance(n,str) and n for n in pins.values()):
            return False
        by_kind['CN' if m[1]=='J' else m[1]].append(ref)
    nets=lambda r:set(parts[r]['pins'].values())
    ground='GND'
    if any(ground not in nets(r) for r in by_kind['CN']+by_kind['C']+by_kind['R']):return False
    rails={p.get('net'):p for p in policy.get('power_copper_plan',[]) if isinstance(p,dict)}
    if len(rails)!=len(policy.get('power_copper_plan',[])) or len(rails)<3 or ground in rails:return False
    if len(by_kind['CN'])!=len(rails) or len(by_kind['D'])!=len(rails)-1 or len(by_kind['C'])!=len(rails)-1:return False
    terminal={n:[r for r in by_kind['CN'] if nets(r)=={n,ground}] for n in rails}
    if any(len(v)!=1 for v in terminal.values()):return False
    if any(not nets(r)<=set(rails) for r in by_kind['D']):return False
    input_n=[n for n in rails if all(n in nets(r) for r in by_kind['D'])]
    if len(input_n)!=1:return False
    common=input_n[0]
    used=set(by_kind['CN'])|set(by_kind['D'])
    for n in rails:
        ds=[r for r in by_kind['D'] if n in nets(r)]
        expected=terminal[n]+ds
        if n!=common:
            if len(ds)!=1 or nets(ds[0])!={common,n}:return False
            caps=[r for r in by_kind['C'] if nets(r)=={n,ground}]
            if len(caps)!=1:return False
            expected+=caps;used.update(caps)
            lamps=[r for r in by_kind['LED'] if n in nets(r)]
            if len(lamps)>1:return False
            if lamps:
                other=nets(lamps[0])-{n}
                if len(other)!=1:return False
                indicator=next(iter(other))
                if indicator in rails or indicator==ground:return False
                resistors=[r for r in by_kind['R'] if nets(r)=={indicator,ground}]
                if len(resistors)!=1 or {r for r in parts if indicator in nets(r)}!={lamps[0],resistors[0]}:return False
                if lamps[0] in used or resistors[0] in used:return False
                used.update(lamps+resistors)
        else:
            if len(ds)!=len(by_kind['D']):return False
        # The bank must independently identify all the actual main contacts.
        anchors={tuple(a) for a in rails[n].get('anchors',[]) if isinstance(a,list) and len(a)==2}
        if len(anchors)!=len(rails[n].get('anchors',[])):return False
        required={(ref,pin) for ref in expected for pin,net in parts[ref]['pins'].items() if net==n}
        if anchors!=required:return False
    return used==set(parts)


def passive_topology_absent(topology):
    # Layout now sends a normalized detection record even when there is no
    # active regulator. Only the exact observed empty graph equals absence;
    # any ambiguous/recognized topology, role, pair or caution is protected.
    return topology is None or topology=={} or topology==dict(
        status='not_recognized',stages=[],pairs=[],roles={},blockers=[],cautions=[])


def editable(rows,proof,policy,index):
    from skill_copper_stage import read
    offers=proposals(rows,proof,protect(policy))
    plan=policy.get('copper_plan') or {}
    if (plan.get('net')!='GND' or set(plan.get('layers',[]))!={1,2}
            or not passive_topology_absent(policy.get('power_topology')) or 'GND' in {n.upper() for n in policy.get('critical_nets',[])}
            or any(q.get('net')=='GND' for q in policy.get('critical_pairs',[]))
            or any(t=='TEARDROP' and b for t,i,b in rows)):
        return offers
    if not passive_return_eligible(read(index)['parts'],policy):return offers
    for t,i,b in rows:
        if (t=='LINE' and b and b.get('layerId')==1 and b.get('netName')=='GND'
            and not any(b.get(k) for k in ('locked','groupId','partitionId'))):
            offers[i]=b
    return offers

def gap_detail(row,path,plane,layer=None):
    # Legacy receipts with only a nominal radius do not prove a physical pad.
    # Leave the whole gap unexplained unless its real copper layer is bound.
    from pth_projection import detail
    if layer not in (1,2):
        row['near_pth_mm']=row.get('near_pth_mm',0.)
        row['away_from_pth_mm']=row.get('away_from_pth_mm',0.)+path.difference(plane).length
    else:
        detail(row,path,plane,layer)


def digest_value(v):
    return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def capture_receipt(index,archive_entry,drc,rats,netlist_sha):
    from skill_copper_stage import binding,inspect_project,sha
    b=binding(index)
    board=inspect_project(index)[2]
    path=Path(archive_entry['path'])
    if sha(path.read_bytes())!=archive_entry['sha256']:raise ValueError('stale manufacturing capture')
    return dict(candidate_binding=b,pcb_sha256=sha(board.read_bytes()),gerber_sha256=archive_entry['sha256'],
                native_drc_sha256=digest_value(drc),native_ratlines_sha256=digest_value(rats),
                native_netlist_sha256=netlist_sha)


def verify_change(before,after,evidence,policy,context=None):
    from skill_copper_stage import plan_regions,cam_capture,region_model,inspect_project,sha,binding
    def require(ok):
        if not ok:raise ValueError('unverified rail substitution')
    require(context is not None and policy==context.get('policy') and eligible(before,context))
    require(evidence.get('source_binding')==context.get('source_binding'))
    proof=evidence['rail_trial'];removed=proof['removed_lines']
    require(removed and proof.get('same_net_copper_verified') is True)
    require(evidence['input_binding']==binding(before) and evidence['candidate_binding']==binding(after))
    a,b=(inspect_project(x)[2] for x in (before,after))
    rows=list(records(a,'PCB'))
    _,_,plan=plan_regions(before,policy)
    allowed=editable(rows,plan['power_proof'],policy,before)
    require(all(allowed.get(i)==r for i,r in removed.items()))
    def paths(rs,skip):
        return Counter(json.dumps([t,i,r],sort_keys=True) for t,i,r in rs if t in ('LINE','ARC','VIA') and not (t=='LINE' and i in skip))
    require(paths(rows,removed)==paths(records(b,'PCB'),{}))
    post=evidence['post_gerber'];archive=Path(post['path'])
    require(archive.resolve().parent==Path(after).resolve().parent.parent and sha(archive.read_bytes())==post['sha256'])
    drc=evidence['post_drc'];rats=evidence['post_ratlines']
    require(drc['state']=='passed' and drc['totalCount']==drc['failedItems']==0 and drc.get('violations')==[])
    require(rats.get('total')==0 and rats.get('items')==[] and rats.get('hasMore') is False)
    require(evidence.get('post_rail_capture')==capture_receipt(after,post,drc,rats,evidence['post_native_netlist']))
    _,outline=region_model(b)
    cr,_,ground,orphan,mapped=cam_capture(after,archive,policy,outline,include_nets=True,
        projection_binding={"design_files":evidence["candidate_binding"],"gerber_sha256":post["sha256"]})
    require(not cr['shorts'] and not cr['splits'] and cr['ground_root_count']==1
            and not any(float(x)>.005 for x in cr['orphan_area_mm2'].values()))
    require(surviving(removed,mapped)==set(removed))
    # Same-revision physical projection must also retain the removed route's
    # original measurement path; a zero trace count is not evidence of return.
    project_removed_paths(cr['reference_projection'],removed,mapped,ground)
    require(cr['reference_projection']==evidence['cam']['after']['reference_projection'])


def project_removed_paths(projection,removed,mapped,ground):
    for r in removed.values():
        l,n=r['layerId'],r['netName']
        path=LineString([(r[e+"X"]*MM,r[e+"Y"]*MM) for e in ('start','end')])
        g=mapped.get((n,l))
        if g is None or not g.buffer(.001).covers(path.buffer(r['width']*MM/2,quad_segs=24)):
            raise ValueError('removed route copper not reproduced on same net')
        row=projection.get(n)
        if row is not None:
            row['length_mm']+=path.length
            row['opposite_ground_projection_mm']+=path.intersection(ground[3-l]).length
            row['uncovered_mm']=max(0,row['length_mm']-row['opposite_ground_projection_mm'])
            gap_detail(row,path,ground[3-l],l)
            row['includes_replaced_paths']=True
