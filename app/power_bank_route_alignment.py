"""Bind selected trial tracks to proposed anchor banks for route scoring.
This is a geometric objective, not actual copper, a keepout, or electrical
proof. Ordinary local router/DRC/repour/CAM checks remain authoritative.
"""
import math
from shapely.geometry import Polygon,LineString
from shapely.ops import unary_union

def route_bank_alignment(report,tracks,*,clearance_mm=.2032):
    """report: evaluate_bank_geometry output for same trial placement;
    tracks: compile_paths() segment records in mm, w is actual track width.
    Unknown missing banks get no geometry credit. Vias and CAM not inferred.
    """
    if not math.isfinite(clearance_mm) or clearance_mm<0:raise ValueError('invalid clearance')
    ls={'TopLayer':1,'BottomLayer':2,1:1,2:2};prepared=[]
    for r in tracks:
        if r.get('layer') not in ls or not isinstance(r.get('net'),str):raise ValueError('unsupported track layer/net')
        a,b=(r['x1'],r['y1']),(r['x2'],r['y2']);w=r['w']
        if any(not isinstance(x,(float,int)) or not math.isfinite(x) for x in (*a,*b,w)) or w<=0 or a==b:
            raise ValueError('invalid compiled segment geometry')
        line=LineString([a,b]);prepared.append((r['net'],ls[r['layer']],w,line))
    rows=[];outside_total=0.;cross_overlap=0.;cost=0.;missing=0.
    for bank in report.get('rails',[]):
        n,l=bank['net'],bank['layer']
        if not bank.get('bank_geometry_supported'):continue
        region=Polygon(bank['boundary_mm'])
        if not region.is_valid or region.is_empty or region.interiors:
            raise ValueError('proposal bank must be one simple region')
        own=[(layer,w,line) for net,layer,w,line in prepared if net==n]
        row=dict(net=n,layer=l,scope='proposed bank / compiled trial tracks only')
        if not own:
            row.update(status='missing_trial_route',outside_route_mm=0.,outside_track_area_mm2=0.,foreign_clearance_overlap_mm2=0.,cost_mm=50.)
            missing+=1;cost+=50;rows.append(row);continue
        total=sum(line.length for _,_,line in own)
        each_out=[line.difference(region).length if layer==l else line.length for layer,_,line in own]
        # Union per layer to avoid overlapping segment area double-counting.
        areas={}
        for layer in (1,2):
            g=unary_union([line.buffer(w/2) for pl,w,line in own if pl==layer])
            areas[layer]=g.difference(region).area if layer==l else g.area
        foreign=unary_union([line.buffer(w/2+clearance_mm) for net,layer,w,line in prepared if net!=n and layer==l])
        conflict=region.intersection(foreign).area
        alien=sorted({net for net,layer,w,line in prepared if net!=n and layer==l and region.intersection(line.buffer(w/2+clearance_mm)).area>1e-8})
        outside=sum(each_out);area=sum(areas.values());wlo=min(w for _,w,_ in own)
        # Equivalent line length and actual cross-rail area for ranking. No
        # large cost credit merely because tracks are not yet written.
        c=outside+area/wlo+3*conflict/wlo
        row.update(total_trial_route_mm=total,outside_route_mm=outside,outside_track_area_mm2=area,other_layer_route_mm=sum(line.length for layer,w,line in own if layer!=l),
                   foreign_clearance_overlap_mm2=conflict,foreign_nets=alien,cost_mm=c,
                   status='trial_aligned_geometry_only' if outside<.001 and area<.001 and conflict<.001 else 'trial_not_aligned')
        outside_total+=outside;cross_overlap+=conflict;cost+=c;rows.append(row)
    return dict(status='geometry_rank_not_acceptance',cost_mm=cost,outside_route_mm=outside_total,
                foreign_clearance_overlap_mm2=cross_overlap,missing_route_count=missing,rows=rows,
                cam_verified=False,electrical_return_verified=False)

