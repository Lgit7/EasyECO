"""Fail-closed native finish format adapters. Geometry is not manufacturing approval."""
from pathlib import Path
import json, math, hashlib

def require(ok,msg):
    if not ok: raise ValueError(msg)

def pad_kind(p, component_layer, conductors):
    # The 4.x writer emits a nonempty zero-dimension ROUND even for SMT pads.
    lid=p.get('layerId'); require(type(lid) is int and lid in (1,2,12) and type(component_layer) is int and component_layer in (1,2),'unsupported native pad/instance side')
    h=p.get('hole')
    if h is None: w=d=0
    else:
        require(isinstance(h,dict) and h.get('holeType') in ('ROUND','RECT','SLOT','ROUND_RECT'),'unknown drill descriptor')
        w,d=h.get('width'),h.get('height')
        require(all(type(q) in (int,float) and math.isfinite(q) and q>=0 for q in (w,d)) and ((w==0)==(d==0)),'incomplete drill dimensions')
        require(h['holeType']!='ROUND' or abs(w-d)<1e-6,'invalid circular drill')
        require(h['holeType']!='SLOT' or w>=d,'invalid slotted drill')
    if w==0:
        require(lid in (1,2),'zero-drill multi-layer pad unresolved')
        layer=3-lid if component_layer==2 else lid
        require(layer in conductors,'inactive pad conductor')
        return 'SMD',{layer}
    require(lid==12 and p.get('plated') is True and {1,2}<=set(conductors),'unplated/unknown drilled electrical pad or span')
    return 'PTH',set(conductors)

def mechanical(board,parts):
    from mechanical_locator import locators
    empty={r for r,p in parts.items() if p.get('pins')=={}}
    if not empty:return {}
    proofs=locators(board)
    require(set(proofs)==empty and all(q.get('ref')==r and q.get('locked') is True for r,q in proofs.items()),'unproven or unlocked pinless component')
    return proofs

def designator_scope(rows,locs):
    # A genuinely source-hidden pinless locator is a fixed mechanical obstacle,
    # never an excuse to silently omit an electrical body or hide a reference.
    hidden=set(); locked=set(); seen=set()
    ids={q['component_id']:r for r,q in locs.items()}
    for t,i,b in rows:
        if t!='ATTR' or b.get('key')!='Designator' or b.get('parentId') not in ids:continue
        r=ids[b['parentId']]
        require(b.get('value')==r and r not in seen and type(b.get('valueVisible')) is bool and b.get('keyVisible') is False,'ambiguous mechanical designator')
        seen.add(r)
        if b['valueVisible']: locked.add(i)
        else: hidden.add(r)
    require(seen==set(locs),'incomplete mechanical display state')
    return hidden,locked

def physical_silk_bounds(board,cam=None):
    from native import records
    from rounded_outline import one,verify_gko
    from skill_copper_stage import region_model
    from shapely import affinity
    import zipfile
    spec=one(list(records(board,'PCB')))
    model,body=region_model(board)
    if spec['radius_mil'] and cam is not None:
        with zipfile.ZipFile(cam) as z:
            name='Gerber_BoardOutlineLayer.GKO'
            require(z.namelist().count(name)==1,'missing/duplicate actual GKO')
            verify_gko(spec,z.read(name))
    require(not body.is_empty and body.is_valid,'invalid physical silk boundary')
    return affinity.scale(body,1/.0254,-1/.0254,origin=(0,0))

def opening(path):
    # Inspect exactly one saved PCB section, never a preceding library section.
    path=Path(path);active=False;docs=0;layers={};current=None
    for line in path.read_text('utf-8-sig').splitlines():
        if not line.strip():continue
        head,raw=line.split('||',1);h=json.loads(head);kind=h['type']
        if kind=='DOCHEAD':
            require(raw.endswith('|'),'truncated DOCHEAD record')
            active=json.loads(raw[:-1])['docType']=='PCB';docs+=int(active);continue
        if not active or kind not in ('LAYER','ACTIVE_LAYER'):continue
        require(raw.endswith('|') and raw!='|','truncated/deleted layer record unsupported')
        b=json.loads(raw[:-1]);value=b.get('layerId')
        if kind=='LAYER':
            key=h.get('id')
            if isinstance(key,str) and key.startswith('['):
                pair=json.loads(key)
                require(isinstance(pair,list) and len(pair)==2 and pair[0]=='LAYER' and type(pair[1]) is int,'malformed LAYER key')
                require('layerId' not in b or type(value) is int and value==pair[1],'conflicting LAYER identities');value=pair[1]
            require(type(value) is int and value>0 and value not in layers and type(b.get('show')) is bool,'missing/duplicate/unknown layer visibility')
            layers[value]=b['show']
        else:
            require(current is None and type(value) is int and value>0,'unknown/duplicate active layer')
            current=value
    require(docs==1 and current in layers,'missing/ambiguous PCB or active layer')
    return dict(file=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),active=current,top=layers.get(1),legend=layers.get(3),outline=layers.get(11),multilayer=layers.get(12),review=current!=1 or any(layers.get(i) is not True for i in (1,3,11,12)))
