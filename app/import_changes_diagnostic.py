"""Read-only explanation of an actual native Import Changes blocker.
Observed real metadata differences are not a proven causal diagnosis. No auto-sync.
"""
from native import decode
from native_authority import _hash as native_export_hash

FIELDS=('Designator','Unique ID','Device','DeviceName','Name','Value','Manufacturer Part','Manufacturer','Supplier Part','Footprint','Channel ID','PCB Layer','Relevance','Symbol')

def _parse(raw):
    x=decode(raw) if isinstance(raw,str) else raw
    if x.get('version')!='2.0.0' or not x.get('projectId') or not isinstance(x.get('components'),dict) or not x['components']:raise ValueError('unsupported native export')
    comps={}
    for uid,row in x['components'].items():
        props=row['props'];pins=row['pinInfoMap'];ref=props['Designator']
        if not isinstance(ref,str) or not ref or props.get('Unique ID')!=uid or any(v['ref']==ref for v in comps.values()):raise ValueError('ambiguous native component identity')
        actual={}
        for k,pin in pins.items():
            if not k or pin['number']!=k or not isinstance(pin['net'],str):raise ValueError('invalid actual native pin record')
            actual[k]=pin['net']
        comps[uid]=dict(ref=ref,props={k:props.get(k) for k in FIELDS},pin_nets=actual)
    return x['projectId'],comps

def diagnose(source,layout,native_result,authority=None):
    """Return diagnostic only on a real native Import Changes DRC finding."""
    # Missing/non-Import DRC data is not a diagnosed Import Changes failure.
    if not isinstance(native_result,dict) or not isinstance(native_result.get('pcb'),dict):return None
    violations=native_result['pcb'].get('violations')
    if not isinstance(violations,list) or not all(isinstance(v,dict) for v in violations):return None
    hits=[v for v in violations if v.get('errorType')=='Netlist Error' and v.get('ruleName')=='Import Changes']
    if not hits:return None
    try:
        if not isinstance(authority,dict) or authority.get('passed') is not True or authority.get('kind')!='fresh native JLCEDA connectivity only':
            return dict(state='not_diagnosed',reason='fresh native authority missing; preserve original DRC blocker',release_ready=False)
        if authority.get("schematic_export_sha256")!=native_export_hash(source) or authority.get("pcb_export_sha256")!=native_export_hash(layout):
            return dict(state="not_diagnosed",reason="actual raw native export differs from fresh authority binding",release_ready=False)
        sa,a=_parse(source);sb,b=_parse(layout)
        if sa!=sb or authority.get('project_id')!=sa:raise ValueError('native exports or authority belong to different projects')
        for field,expected in (('schematic_parts',len(a)),('pcb_parts',len(b)),('matched_pins',sum(len(v['pin_nets']) for v in a.values()))):
            if type(authority.get(field)) is not int or authority[field]!=expected or expected<=0:raise ValueError('authority component/pin count mismatch')
        if authority.get('differences')!=[]:raise ValueError('authority does not prove matching connectivity')
        # Do not claim a paired property observation when raw normalized identities
        # or physical/embedded pin cardinality cannot be reconciled with this proof.
        if set(a)!=set(b) or any(a[u]['ref']!=b[u]['ref'] or a[u]['pin_nets']!=b[u]['pin_nets'] for u in a):raise ValueError('raw paired identities differ from connectivity proof')
        rows=[]; counts={};same_pins=True
        for uid in sorted(set(a)|set(b)):
            x,y=a.get(uid),b.get(uid)
            if not x or not y:
                rows.append(dict(uid=uid,missing='SCH' if not x else 'PCB'));same_pins=False;continue
            fields={k:dict(sch=x['props'][k],pcb=y['props'][k]) for k in FIELDS if x['props'][k]!=y['props'][k]}
            for k in fields:counts[k]=counts.get(k,0)+1
            pins={n:dict(sch=x['pin_nets'].get(n),pcb=y['pin_nets'].get(n)) for n in set(x['pin_nets'])|set(y['pin_nets']) if x['pin_nets'].get(n)!=y['pin_nets'].get(n)}
            same_pins=same_pins and not pins and x['ref']==y['ref']
            if fields or pins:rows.append(dict(uid=uid,ref=x['ref'],properties=fields,actual_pin_net_differences=pins))
        actual_flags=[dict(rule=q.get('rule'),type=q.get('type'),primitives=q.get('primitives',[])) for q in native_result.get('sch',[]) if q.get('rule') in ('ATTRMATCHCODE','SHOWDANDLING','NETOBJECTONGRID')]
        return dict(state='native_import_changes_observed',scope='fresh native paired property/pin comparison; observed fields are not proof that any one difference causes the native DRC error; no automatic synchronization',actual_native_findings=hits,all_actual_pin_nets_and_ref_equal=same_pins,component_count_sch=len(a),component_count_pcb=len(b),property_difference_counts=counts,component_differences=rows,actual_schematic_flags=actual_flags,release_ready=False)
    except (ValueError,KeyError,TypeError,AttributeError):return dict(state='not_diagnosed',reason='incomplete or inconsistent actual native export; preserve original DRC blocker',release_ready=False)
