"""Multi-rail layout/route objectives. Predictions are NOT copper/DRC/CAM proof."""
import math
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

MM = .0254
COMPACT = ("convex_anchor_bank", "rectangular_anchor_bank")
SCOPE = "diagnostic geometry only: no native repour, current, thermal or CAM proof"


def option_order(q, multi):
    # Preserve old single-rail behavior. Do not discard a legal compact option
    # just because a narrow spanning tree is cheaper; they are not equivalent.
    cost, strategy, connected, _, measures = q
    tier = (0 if connected and strategy in COMPACT and measures["area_to_mst_corridor"] <= 2.5
            else 1 if connected else 2)
    return (tier, cost, strategy) if multi else (cost, strategy)


def layout_objective(report, expected):
    """Bounded secondary objective; full per-rail IDs retained (not just totals)."""
    if len(expected) < 2:
        return None
    expected_keys = [(r["net"],r["layer"]) for r in expected]
    rows=report.get("rails",[])
    if len(set(expected_keys))!=len(expected_keys) or sorted(expected_keys)!=sorted((r["net"],r["layer"]) for r in rows):
        raise ValueError("multi-rail preflight does not cover exact configured rails")
    railrows=[]
    plans={(r["net"],r["layer"]):r for r in expected}
    for r in rows:
        requested=sorted(list(k) for k in plans[r["net"],r["layer"]].get("anchors",[]))
        observed=sorted([a["ref"],a["pin"]] for a in r["anchors"])
        ratio=r.get("area_to_mst_corridor")
        bound=(type(ratio) in (float,int) and math.isfinite(ratio) and 0<ratio<=2.5)
        tip="corridor only or no connected simple bank; regroup these same-net pads"
        if requested!=observed or len(observed)<2:tip="physical main-rail anchors missing or ambiguous"
        elif not bound and r.get("bank_geometry_supported") is True:tip="predicted bank-to-MST area ratio exceeds the compact envelope or is unavailable (not routed-copper ratio)"
        compact=(requested==observed and len(observed)>=2 and bound and r.get("bank_geometry_supported") is True
                 and r.get("strategy") in COMPACT and bool(r.get("boundary_mm")))
        railrows.append(dict(net=r["net"],layer=r["layer"],compact_proposed=compact,
                             strategy=r.get("strategy"),pins=requested,observed_pins=observed,
                             limitation=None if compact else tip))
    conflicts=[dict(nets=list(c["nets"]),layer=c["layer"],clearance_overlap_mm2=c["clearance_overlap_mm2"]) for c in report.get("conflicts",[])]
    return dict(scope=SCOPE,rails=railrows,conflicts=conflicts,
                unavailable=sum(not r["compact_proposed"] for r in railrows),
                conflict_count=len(conflicts),clearance_overlap_mm2=sum(c["clearance_overlap_mm2"] for c in conflicts))


def rank(report):
    q=report.get("joint_rail_objective")
    if q is None:
        return (0,0,0.)
    return (q["unavailable"],q["conflict_count"],round(q["clearance_overlap_mm2"],5))


def route_constraints(report):
    obj=report.get("joint_rail_objective")
    if obj is None: return None
    rows={(r["net"],r["layer"]):r for r in report["rails"]}
    return dict(**{k:v for k,v in obj.items() if k!="rails"},
        rails=[dict(**r,proposed_boundary_mm=(rows[(r["net"],r["layer"])]["boundary_mm"] if r["compact_proposed"] else []))
               for r in obj["rails"]],
        instruction="Protect feasible compact banks from foreign tracks and vias; keep own main paths inside. Resolve shared-bank conflicts by changing placement, not by assuming future copper. Noncompact rails need a new anchor arrangement, not a fabricated copper polygon.")


def measured_route(report, native_rows, clearance_mm, layout_sha, routed_sha):
    """Compare bound prospective regions to saved foreign LINE/VIA copper.
    Direct board-only geometric conflicts. Unsupported primitives remain explicit.
    No coordinate copying from a reference/previous board.
    """
    q=route_constraints(report)
    if q is None:return None
    if not math.isfinite(clearance_mm) or clearance_mm < 0:raise ValueError("invalid clearance")
    traces=[];unknown=[]
    for typ,ident,b in native_rows:
        if not b: continue
        net=b.get("netName");l=b.get("layerId")
        if typ=="LINE" and l in (1,2):
            a=(b["startX"]*MM,b["startY"]*MM);z=(b["endX"]*MM,b["endY"]*MM);w=b["width"]*MM
            if w<=0 or not all(math.isfinite(x) for x in (*a,*z,w)) or a==z:raise ValueError("invalid saved line")
            traces.append((net,(l,),LineString([a,z]).buffer(w/2+clearance_mm)))
        elif typ=="VIA":
            x,y,d=[b[k]*MM for k in ("centerX","centerY","viaDiameter")]
            if d<=0 or not all(map(math.isfinite,(x,y,d))):raise ValueError("invalid saved via")
            traces.append((net,(1,2),Point(x,y).buffer(d/2+clearance_mm)))
        elif l in (1,2) and (typ in ("ARC","FILL","POUR","TEARDROP") or
                              (typ=="POLY" and b.get("polyType") not in ("BOARD_OUTLINE","GRAPHICAL"))):
            unknown.append((net,l,typ))
    out=[]
    for r in q["rails"]:
        net,l=r["net"],r["layer"]
        result=dict(net=net,layer=l,pins=r["pins"],compact_proposed=r["compact_proposed"])
        if r["compact_proposed"]:
            g=Polygon(r["proposed_boundary_mm"])
            if not g.is_valid or not g.area:raise ValueError("invalid bound compact polygon")
            hits={}
            for other,layers,shape in traces:
                if other==net or l not in layers:continue
                hit=g.intersection(shape)
                if hit.area>1.e-8:hits.setdefault(other,[]).append(hit)
            group={name:unary_union(xs) for name,xs in hits.items()}
            result["foreign_intrusions"]=[dict(net=name,clearance_overlap_mm2=h.area,bounds_mm=list(h.bounds)) for name,h in sorted(group.items(),key=lambda kv:str(kv[0]))]
            result["union_intrusion_mm2"]=unary_union(list(group.values())).area if group else 0.
            result["unsupported_foreign_primitives"]=sorted({t for other,layer,t in unknown if layer==l and other!=net})
        out.append(result)
    return dict(scope=SCOPE,selected_layout_pcb_sha256=layout_sha,saved_route_pcb_sha256=routed_sha,
                rails=out,conflicts=q["conflicts"])


def route_findings(proof, known_nets):
    if not proof:return []
    out=[]
    for rail in proof["rails"]:
        hits=rail.get("foreign_intrusions",[])
        unsupported=rail.get("unsupported_foreign_primitives",[])
        if unsupported:
            out.append(dict(kind="evidence_blocker",source_stage="route",nets=[rail["net"]],
                refs=sorted({r for r,p in rail["pins"]}),
                message="Unsupported same-layer foreign native primitives; exact clearance to this prospective bank is unknown, neither collision nor clean copper is established.",
                metrics=dict(rail=rail["net"],layer=rail["layer"],scope=SCOPE,unsupported_foreign_primitives=unsupported,
                             selected_layout_pcb_sha256=proof["selected_layout_pcb_sha256"],saved_route_pcb_sha256=proof["saved_route_pcb_sha256"])))
        if not hits and rail["compact_proposed"]:continue
        other=sorted({h["net"] for h in hits if h["net"] in known_nets})
        out.append(dict(kind="retryable_geometry",source_stage="route",nets=sorted({rail["net"],*other}),
            refs=sorted({r for r,pin in rail["pins"]}),
            message=("Saved foreign track/via clearance overlaps this proposed compact bank; reserve a distinct rail corridor and reroute the named offenders."
                     if hits else "No compact pre-route bank reached all named anchors; regroup pads and try again. A connected narrow route is not a compact bank."),
            metrics=dict(rail=rail["net"],layer=rail["layer"],scope=SCOPE,foreign_intrusions=hits,
                         selected_layout_pcb_sha256=proof["selected_layout_pcb_sha256"],saved_route_pcb_sha256=proof["saved_route_pcb_sha256"])))
    return out


def copper_findings(proof, plans):
    """Use only actual post-route proposal decisions for the exact expected rail set."""
    if len(plans)<2 or not proof:return []
    rr={(r['net'],r['layer']):r for r in proof}
    pp={(p['net'],p['layer']):p for p in plans}
    if len(rr)!=len(proof) or len(pp)!=len(plans) or set(rr)!=set(pp):return []
    out=[]
    for k,row in sorted(rr.items()):
        decision=row.get("bank_realization",{})
        if decision.get("accepted") is not False:continue
        pins=sorted([a['ref'],a['pin']] for a in row["anchors"])
        if pins!=sorted(list(a) for a in pp[k].get('anchors',[])):continue
        out.append(dict(kind="retryable_geometry",source_stage="copper",refs=sorted({p[0] for p in pins}),nets=[row["net"]],
           message="Actual post-route power-bank proposal did not promote a compact region: "+str(decision.get("reason","reason unavailable")),
           metrics=dict(net=row["net"],layer=row["layer"],pins=pins,fallback_strategy=row.get('strategy'),
                        conflict_pairs=decision.get("conflicts",[]),actual_witness_obstacles=decision.get("actual_witness_obstacles"),route_length_mm=row.get("route_length_mm"),scope=SCOPE)))
    margin=[p.get("peer_generation_margin") for p in proof]
    if all(margin) and all(q.get("status")=="needs_review_margin" for q in margin):
        # Soft geometry target is not a changed SAFE rule or a failed native
        # DRC. Preserve valid legacy copper for review; feedback may improve it.
        m=margin[0]
        for q in m.get("insufficient_pairs",[]):
            refs=sorted({a["ref"] for (n,l),row in rr.items() if n in q["nets"] and l==q["layer"] for a in row["anchors"]})
            out.append(dict(kind="retryable_geometry",source_stage="copper",nets=q["nets"],refs=refs,
                message="Hard native peer clearance unchanged; optional robust power-region generation margin is still below target. Keep this valid candidate for review; improve separation without losing anchors or neck.",
                metrics=dict(**q,soft_target_mm=m["target_mm"],hard_native_guard_mm=m["hard_native_guard_mm"],
                    scope="unmet design preference, not a native DRC or thermal finding")))
    return out
