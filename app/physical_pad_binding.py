"""Strict same-logical-pin, multiple physical top rectangular SMD pad receipts.

Only explicit native DEVICE -> FOOTPRINT -> each PAD UUID and PAD_NET can
authorize multiple actual probe rows. No net-name dedup or invented geometry.
Ordinary single-pad and PTH handling remains with the original verifier.
"""
import json,math
from collections import defaultdict
from native import decode
from pcb_visual import pad_meta
MM=.0254
def _saved_identity(board,refs):
    docs={};doc=None;seen_sections=set();history=set()
    # Strict raw document/record identity, no permissive duplicate JSON keys or
    # live-deleted resurrection of actual referenced physical geometry.
    with board.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip() or '||' not in line:continue
            h,b=line.split('||',1);h=decode(h);b=b.strip().removesuffix('|');t,i=h['type'],h.get('id')
            if t=='DOCHEAD':
                o=decode(b);doc=(o['docType'],o.get('uuid'))
                if doc[0] in ('PCB','DEVICE','FOOTPRINT'):
                    if not isinstance(doc[1],str) or not doc[1] or doc in seen_sections:raise ValueError('ambiguous native physical document identity')
                    seen_sections.add(doc)
                continue
            if not doc or not i or doc[0] not in ('PCB','DEVICE','FOOTPRINT'):continue
            use = (doc[0]=='PCB' and t in ('COMPONENT','ATTR','PAD_NET')) or (doc[0]=='DEVICE' and t=='META') or (doc[0]=='FOOTPRINT' and t=='PAD')
            if not use:continue
            key=(doc[0],doc[1],t,i)
            if key in history:raise ValueError('ambiguous native physical identity record or history')
            history.add(key)
            if b in ('','""','null','{}'):continue
            o=decode(b)
            if not isinstance(o,dict):raise ValueError('invalid native physical identity body')
            docs[key]=o
    pcb=[(t,i,o) for (d,u,t,i),o in docs.items() if d=='PCB']
    owners=defaultdict(dict)
    for t,i,o in pcb:
        if t=='ATTR' and o.get('key') in ('Designator','Device','Footprint'):
            k=o['key'];v=o.get('value');tab=owners[o['parentId']]
            if k in tab:raise ValueError('duplicate native component attribute')
            tab[k]=v
    result={}
    for ref in refs:
        ids=[c for c,a in owners.items() if a.get('Designator')==ref]
        if len(ids)!=1:raise ValueError('ambiguous saved repeated-pad component identity')
        cid=ids[0];a=owners[cid];device=a.get('Device');fp=a.get('Footprint')
        linked=docs.get(('DEVICE',device,'META','META'),{}).get('attributes',{}).get('Footprint')
        if not device or not fp or fp!=linked:raise ValueError('repeated-pad DEVICE/FOOTPRINT UUID binding absent')
        comp=[o for t,i,o in pcb if t=='COMPONENT' and i==cid]
        if len(comp)!=1:raise ValueError('missing native component')
        padids={i for d,u,t,i in docs if d=='FOOTPRINT' and u==fp and t=='PAD'}
        swap=comp[0].get('pinSwapInfo')
        if not padids or not isinstance(swap,dict) or set(swap)!={cid+i for i in padids}:raise ValueError('repeated-pad actual physical pinSwap binding incomplete or unsupported')
        result[ref]=(cid,device,fp)
    return docs,pcb,result

def _native_xy(p):
    i=p['instance'];a=math.radians(i['angle']);return (i['x']+p['x']*math.cos(a)-p['y']*math.sin(a),i['y']+p['x']*math.sin(a)+p['y']*math.cos(a))

def _number(v):return type(v) in (int,float) and math.isfinite(v)
def bind_repeated_smd(board,model,visual,known,raw_probes):
    groups=defaultdict(list)
    for p in visual['pads']:
        if p.get('ref') and p.get('pin'):groups[p['ref']+'_'+str(p['pin'])].append(p)
    repeated={key:g for key,g in groups.items() if len(g)>1}
    if not repeated:return {},{},{}
    docs,pcb,ids=_saved_identity(board,{p['ref'] for g in repeated.values() for p in g})
    raw=defaultdict(list);probe_numbers=set()
    if len(known)!=sum(len(p['pins']) for p in model.values()):raise ValueError('ambiguous raw logical pin names')
    for row in raw_probes:
        q=dict(row);number=q.pop('PIN_NO',None)
        if type(number) is not int or number<=0 or number in probe_numbers:raise ValueError('duplicate or invalid physical probe number')
        probe_numbers.add(number);q['physical_probe_number']=number;raw[q['PIN_NAME']].append(q)
    expanded={};native={};proof={}
    for name,group in repeated.items():
        if name not in known:raise ValueError('repeated-pad logical pin is unknown')
        ref=group[0]['ref'];pin=str(group[0]['pin']);cid,did,fpid=ids[ref];net=known[name]
        if not net or visual['footprint_bindings'].get(ref)!=fpid or model[ref].get('footprint')!=fpid:
            raise ValueError('unsupported repeated-pad unassigned net or footprint binding')
        source={i:o for (d,u,t,i),o in docs.items() if d=='FOOTPRINT' and u==fpid and t=='PAD' and str(o.get('num'))==pin}
        if set(source)!={p['id'] for p in group} or len(source)!=len(group):raise ValueError('incomplete repeated-pad native geometry')
        bound={}
        for t,i,o in pcb:
            if t!='PAD_NET':continue
            key=decode(i)
            if len(key)==4 and key[:3]==['PAD_NET',cid,pin]:
                if key[3] in bound:raise ValueError('duplicate repeated-pad PAD_NET UUID')
                bound[key[3]]=o.get('padNet')
        if set(bound)!=set(source) or any(n!=net for n in bound.values()):
            raise ValueError('repeated-pad PAD_NET missing, extra or wrong net')
        if len(raw.get(name,[]))!=len(group):raise ValueError('repeated-pad probe count differs from physical PAD UUIDs')
        used=set();receipts=[]
        for p in group:
            key=name+'@'+p['id'];o=source[p['id']];s=p['shape'];instance=p['instance']
            if key in expanded or key in raw or key in known:raise ValueError('expanded physical pad key collides with logical probe identity')
            if pad_meta(p['id'],o,ref,model[ref])!=p:raise ValueError('repeated-pad visual geometry differs from exact native PAD atom')
            if p['ref']!=ref or str(p['pin'])!=pin or not p.get('known') or p['net']!=net or p['layer']!=1 or instance['layer']!=1 or p.get('hole') or s.get('type')!='RECT' or s.get('radius')!=0 or o.get('specialPad') or s.get('width',0)<=0 or s.get('height',0)<=0:
                raise ValueError('unsupported repeated-pad geometry; only exact top rectangular SMD atoms')
            x,y=_native_xy(p)
            if any(not _number(q.get(k)) for q in raw[name] for k in ('PIN_X','PIN_Y','PAD_SIZEX','PAD_SIZEY','PAD_ANGLE','HOLE_SIZE','HOLE_LEN')):raise ValueError('invalid physical probe geometry values')
            near=[(i,q) for i,q in enumerate(raw[name]) if math.hypot(q['PIN_X']-x,q['PIN_Y']-y)*MM<.004]
            if len(near)!=1 or near[0][0] in used:raise ValueError('repeated-pad probe coordinate missing or ambiguous')
            i,q=near[0];used.add(i)
            angle=(instance['angle']+p['angle'])%180
            ad=abs((q['PAD_ANGLE']-angle+90)%180-90)
            if q.get('PIN_TYPE')!='SMD' or q.get('LAYER')!='T' or q.get('NET_NAME')!=net or q.get('HOLE_SIZE')!=0 or q.get('HOLE_LEN')!=0 or q.get('PAD_SHAPE')!='R' or abs(q['PAD_SIZEX']-s['width'])>.003 or abs(q['PAD_SIZEY']-s['height'])>.003 or ad>.003:
                raise ValueError('repeated-pad probe shape/layer/net or angle differs from physical UUID')
            physical_probe_number=q['physical_probe_number'];expanded[key]={k:v for k,v in q.items() if k!='physical_probe_number'};native[key]=p
            receipts.append(dict(atom=key,pad_uuid=p['id'],device_uuid=did,footprint_uuid=fpid,component_uuid=cid,probe_number=physical_probe_number,net=net,layer=1,xy_native=[x,y],xy_probe=[q['PIN_X'],q['PIN_Y']],shape=s,angle_native=angle))
        if len(used)!=len(raw[name]):raise ValueError('unmapped repeated-pad probe')
        proof[name]=receipts
    return expanded,native,proof
def require_physical_shape(name,pad,probe,component):
    """Check full transformed physical rectangular atom in its actual CAM root."""
    from shapely.geometry import box
    from shapely.affinity import rotate,translate
    s=pad['shape'];w,h=s['width']*MM,s['height']*MM
    px,py=_native_xy(pad)
    if math.hypot(probe['PIN_X']-px,probe['PIN_Y']-py)*MM>=.004:raise ValueError('repeated-pad native/probe transform disagreement '+name)
    x,y=px*MM,py*MM
    g=translate(rotate(box(-w/2,-h/2,w/2,h/2),pad['angle']+pad['instance']['angle'],origin=(0,0)),x,y)
    if not component.buffer(.004).covers(g):raise ValueError('actual copper does not contain repeated-pad physical shape '+name)


def bind_route_atoms(board,parts,visual):
    """Exact pre-manufacture repeated SMD atoms for internal routing endpoints.

    Never collapse a logical pad group to one geometric node. The internal
    disambiguated endpoint names do not change native pad labels or UID.
    """
    groups=defaultdict(list)
    for p in visual["pads"]:
        if p.get("ref") and p.get("pin"):groups[(p["ref"],str(p["pin"]))].append(p)
    repeated={k:g for k,g in groups.items() if len(g)>1}
    if not repeated:return {}
    docs,pcb,ids=_saved_identity(board,{ref for ref,pin in repeated})
    result={}
    for (ref,pin),group in repeated.items():
        cid,did,fpid=ids[ref]; net=parts[ref]["pins"].get(pin)
        if not net or visual["footprint_bindings"].get(ref)!=fpid or parts[ref].get("footprint")!=fpid:
            raise ValueError("unsupported repeated route pad with unknown native net/footprint")
        source={i:o for (d,u,t,i),o in docs.items() if d=="FOOTPRINT" and u==fpid and t=="PAD" and str(o.get("num"))==pin}
        if set(source)!={p["id"] for p in group} or len(source)!=len(group):raise ValueError("incomplete repeated route pad atoms")
        bound={}
        for t,i,o in pcb:
            if t!="PAD_NET":continue
            key=decode(i)
            if len(key)==4 and key[:3]==["PAD_NET",cid,pin]:
                if key[3] in bound:raise ValueError("duplicate native repeated route PAD_NET UUID")
                bound[key[3]]=o.get("padNet")
        if set(bound)!=set(source) or any(v!=net for v in bound.values()):raise ValueError("repeated route PAD_NET missing/extra/wrong net")
        for p in group:
            pid=p["id"];o=source[pid];s=p["shape"];inst=p["instance"]
            if pad_meta(pid,o,ref,parts[ref])!=p:raise ValueError("repeated route visual differs from exact native PAD")
            if (not p.get("known") or p["net"]!=net or inst.get("layer")!=1 or p.get("layer")!=1 or
                o.get("layerId")!=1 or p.get("hole") or o.get("specialPad") or
                s.get("type")!="RECT" or s.get("radius")!=0 or not _number(s.get("width")) or not _number(s.get("height")) or
                min(s["width"],s["height"])<=0):
                raise ValueError("unsupported repeated route atom geometry: only exact top rectangular SMD")
            name=pin+"@"+pid
            if name in parts[ref]["pins"] or (ref,pid) in result:raise ValueError("ambiguous repeated route atom key")
            x,y=_native_xy(p)
            result[(ref,pid)]=dict(ref=ref,logical_pin=pin,physical_pin=name,pad_uuid=pid,
                                    footprint_uuid=fpid,device_uuid=did,component_uuid=cid,
                                    net=net,xy_native=[x,y],layer=1)
    # Augmented labels are internal route keys only. Every repeated physical
    # footprint atom has exactly one entry, no synthetic or merged pad.
    if len(result)!=sum(len(g) for g in repeated.values()):raise ValueError("repeated route physical coverage incomplete")
    return result
