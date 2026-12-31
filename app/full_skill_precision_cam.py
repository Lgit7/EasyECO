"""Full Skill's paired official CAM evidence. FS45 remains the original
Skill's compatibility input. FS46 raw artifact is never overwritten; the
separate audited derivative is the only high-precision review geometry.
"""
import re,math,hashlib,zipfile,json,shutil
from pathlib import Path
from decimal import Decimal
from shapely import union_all
from shapely.geometry import Point,box
from derived_gerber_fs46 import exact_members,create_new,verify,fsha
from finish_gerber_bounds import read_ops,enclosure
MODE='official-fs45-and-derived-fs46-v1'
def require(v,msg):
    if not v:raise ValueError('full precision CAM HOLD: '+msg)
def write_new(p,o):
    with Path(p).open('x',encoding='utf8') as f:json.dump(o,f,ensure_ascii=False,sort_keys=True,indent=2)
from precision_cam_scope import enabled
def bound47(r):
    require(r.get('mode')==MODE and r.get('status')=='complete' and r.get('physical',{}).get('capture_pair_authority')=='fresh same-session official dual export','paired CAM scope is not complete or is only a historical diagnostic')
    raw=Path(r['raw_archive']).resolve(strict=True);rr=Path(r['raw_receipt']).resolve(strict=True);der=Path(r['derived_dir']).resolve(strict=True)
    require(rr==raw.parent/'capture-receipt.json' and raw==raw.parent/'native-gerber-FS46.zip' and raw.parent.name=='official-fs46' and der==raw.parent.parent/'derived-fs46','precision capture paths changed')
    require(fsha(rr)==r['raw_receipt_sha256'],'fresh raw receipt changed')
    receipt=json.loads(rr.read_bytes());phys=r['physical']
    legacy=raw.parent.parent/'native-gerber.zip';legacy_receipt=raw.parent.parent/'capture-receipt.json'
    require(fsha(raw)==receipt['gerber_sha256']==phys['raw_fs46_sha256'] and fsha(legacy)==receipt['legacy_raw_archive_sha256']==phys['legacy_gerber_sha256'] and fsha(legacy_receipt)==receipt['legacy_raw_receipt_sha256'],'raw capture or its same-session legacy authority changed')
    zp,proof=verify(Path(receipt['new_index']),raw,rr,r['raw_receipt_sha256'],der,r['derivation_receipt_sha256'])
    require(zp.resolve(strict=True)==Path(r['review_archive']).resolve(strict=True) and fsha(zp)==r['derived_archive_sha256']==phys['derived_fs46_sha256'] and phys['same_revision_design_files']==receipt['design_files'],'fresh derived artifact or same-revision proof changed')
    return r
# Same-revision official exports at 4:5 and 4:6: exact ordering of meaningful
# commands, active aperture geometry, macro body, declared layer/polarity.
# A 0.0000055mm componentwise allowance is ONLY two quantizers' combined
# half-step; never a physical spacing/boundary acceptance threshold.
ROUND_BAND=Decimal('0.0000055')
def words(data,precision):
    scale=Decimal(10)**precision;text=data.decode('ascii');fs=f'%FSLAX4{precision}Y4{precision}*%'
    require(text.count(fs)==1 and text.count('%MOMM*%')==1,'unexpected official format')
    out=[];ap={};sel=None;raw_comment=[]
    for line in text.splitlines():
        s=line.strip()
        if not s:continue
        if s.startswith('G04 '):
            if re.fullmatch(r'G04 EasyEDA Pro v[\d.]+, \d\d\d\d-\d\d-\d\d \d\d:\d\d:\d\d\*',s):continue
            if s==f'G04 Leading zeros omitted, absolute positions, 4 integers and {precision} decimals*':continue
            require(s.endswith('*') and s.count('*')==1,'ambiguous metadata');out.append(('literal',s));continue
        if s in (fs,'%MOMM*%'):out.append(('literal','FS' if s==fs else s));continue
        if s in ('G36*','G37*','G75*','M02*','%LPD*%','%LPC*%') or s.startswith('%AM'):
            out.append(('literal',s));continue
        m=re.fullmatch(r'%ADD(\d+)([A-Za-z]+)(?:,([+-]?\d{1,4}(?:\.\d{1,6})?(?:X[+-]?\d{1,4}(?:\.\d{1,6})?)*))?\*%',s)
        if m:
            require(m[1] not in ap,'duplicate aperture')
            ap[m[1]]=(m[2],tuple(Decimal(x) for x in m[3].split('X')) if m[3] else ());continue
        m=re.fullmatch(r'G54D(\d+)\*',s)
        if m:
            require(m[1] in ap,'unknown aperture');sel=ap[m[1]];out.append(('select',sel[0],sel[1]));continue
        m=re.fullmatch(r'G0([123])X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([123])\*',s)
        require(m,'unsupported cross-precision command '+s[:45]);coords=tuple(Decimal(x)/scale for x in m.groups()[1:5] if x is not None)
        out.append(('draw',m[1]+m[6],coords))
    return out
def corresponding(legacy,raw46):
    from skill_copper_stage import drill_points
    from derived_gerber_fs46 import LAYER_NAMES
    d={};cams=[]
    with zipfile.ZipFile(legacy) as a,zipfile.ZipFile(raw46) as b:
        names=a.namelist()
        require(names==b.namelist() and exact_members(names) and not a.testzip() and not b.testzip(),'dual native member inventories/CRC differ')
        for name in names:
            x,y=a.read(name),b.read(name)
            if name in LAYER_NAMES:
                r,s=words(x,5),words(y,6)
                require(len(r)==len(s),'dual native command sequence length '+name)
                err=Decimal(0);ap=Decimal(0)
                for p,q in zip(r,s):
                    require(p[:2]==q[:2] and len(p)==len(q),'dual native behavior mismatch '+name)
                    if p[0] in ('draw','select'):
                        require(len(p[2])==len(q[2]),'dual native operand count')
                        v=max((abs(v-w) for v,w in zip(p[2],q[2])),default=Decimal(0))
                        if p[0]=='draw':err=max(err,v)
                        else:ap=max(ap,v)
                require(err<=ROUND_BAND and ap<=ROUND_BAND,'different geometric revision, not coordinate quantization '+name)
                d[name]={'commands':len(r),'max_coordinate_component_delta_mm':str(err),'max_active_aperture_parameter_delta_mm':str(ap)}
            elif name=='Drill_PTH_Through.DRL':
                # The legacy standalone parser remains unchanged; the new
                # dual proof additionally rejects ambiguous numeric IDs.
                for blob in (x,y):
                    definitions=[]
                    for ln in blob.decode('ascii').splitlines():
                        if ln.startswith('T'):
                            m=re.fullmatch(r'T(0[1-9]|[1-9][0-9])(?:C[0-9]+(?:\.[0-9]+)?)?',ln)
                            require(m,'noncanonical drill tool id')
                            if 'C' in ln:definitions.append(int(m[1]))
                    require(len(definitions)==len(set(definitions)),'duplicate physical drill tool id')
                p=sorted(drill_points(x));q=sorted(drill_points(y))
                require(len(p)==len(q) and len({v[:2] for v in p})==len(p) and len({v[:2] for v in q})==len(q),'different drill inventory')
                center=max((max(abs(Decimal(str(i))-Decimal(str(j))) for i,j in zip(v[:2],w[:2])) for v,w in zip(p,q)),default=Decimal(0))
                dia=max((abs(Decimal(str(v[2]))-Decimal(str(w[2]))) for v,w in zip(p,q)),default=Decimal(0))
                require(center<=ROUND_BAND and dia<=ROUND_BAND,'actual drill geometry differs')
                d[name]=dict(count=len(p),max_center_component_delta_mm=str(center),max_tool_diameter_delta_mm=str(dia))
            else:
                require(x==y,'auxiliary probe or readme changed '+name);d[name]={'byte_identical':True}
    return d
def owned_cam(index,legacy,legacy_proof,raw46,raw_proof,raw_receipt,derived_dir,derivation_sha,policy,*,require_same_session=False):
    from skill_finish_exec import capture_binding,_target_objects
    from skill_copper_stage import cam_capture,region_model
    from finish_repour_proof import rootmap,policy_scope,exact_edge_lower,hard_graph,require as req
    from native import records
    from layout_skill import SCRIPTS
    import sys
    _,files,board=capture_binding(index,legacy,legacy_proof)
    _,files46,_=capture_binding(index,raw46,raw_proof)
    require(files==files46 and json.loads(Path(raw_receipt).read_bytes())==raw_proof,'mismatched saved CAD or FS46 receipt')
    legacy_path=Path(legacy).resolve(strict=True);raw_path=Path(raw46).resolve(strict=True);raw_receipt_path=Path(raw_receipt).resolve(strict=True)
    fields={'legacy_raw_archive_sha256','legacy_raw_receipt_sha256','opened_copy_index','opened_copy_binding','official_precision_doc_sha256'}
    standard=bool(fields.intersection(raw_proof))
    if require_same_session or standard:
        require(fields<=set(raw_proof),'missing actual dual-export authority records')
        old_receipt=legacy_path.parent/'capture-receipt.json'
        require(legacy_path==legacy_path.parent/'native-gerber.zip' and raw_path==legacy_path.parent/'official-fs46'/'native-gerber-FS46.zip' and raw_receipt_path==raw_path.parent/'capture-receipt.json','native archive pair is not from the same actual stage capture')
        require(raw_proof['legacy_raw_archive_sha256']==legacy_proof['gerber_sha256']==fsha(legacy_path) and raw_proof['legacy_raw_receipt_sha256']==fsha(old_receipt) and json.loads(old_receipt.read_bytes())==legacy_proof,'legacy raw identity/receipt differs from this exact dual capture')
        from transaction import binding
        opened=Path(raw_proof['opened_copy_index']).resolve(strict=True)
        require(opened==legacy_path.parent/'copy'/Path(index).name and raw_proof['opened_copy_binding']==binding(opened)==files,'native reopened copy is not the exact actual paired capture')
        pair_authority='fresh same-session official dual export'
    else:
        # Existing historical files used only for read-only comparison; never
        # a substitute for the fresh same-session standard workflow receipt.
        require(not require_same_session and raw_proof.get('old_archive_sha256')==legacy_proof['gerber_sha256'] and Path(raw_proof.get('old_archive_path','')).resolve(strict=True)==legacy_path,'historical paired archive identity differs')
        pair_authority='historical separate exports of the same saved revision; diagnostic only'
    b,der=verify(index,raw46,raw_receipt,fsha(raw_receipt),derived_dir,derivation_sha)
    correspondence=corresponding(legacy,raw46)
    model,outline=region_model(board)
    a0,_,_,_,nets0=cam_capture(index,legacy,policy,outline,include_nets=True)
    a1,g1,_,_,nets1=cam_capture(index,raw46,policy,outline,include_nets=True)
    a2,g2,_,_,nets2=cam_capture(index,b,policy,outline,include_nets=True)
    require(a1==a2 and nets1.keys()==nets2.keys() and nets0.keys()==nets1.keys() and all(g1[l].equals(g2[l]) for l in g1) and all(nets1[k].equals(nets2[k]) for k in nets1),'raw to derivative physical graph differs')
    for name in ('probe_pins','components','plated_holes','plated_slots','via_count','ground_root_count','shorts','splits','logical_probe_pins','ground_pads'):
        require(a0[name]==a1[name],'different dual export graph '+name)
    require(not a1['shorts'] and not a1['splits'] and a1['via_count']==0 and all(not v for v in a1['orphan_area_mm2'].values()),'unsupported graph topology')
    objects={(t,i):o for t,i,o in records(board,'PCB')}
    clear,edge=policy_scope(objects,policy,model)
    sys.path.insert(0,str(SCRIPTS))
    try:_,obs=_target_objects(board,SCRIPTS)
    finally:sys.path.remove(str(SCRIPTS))
    require(len(obs)==a1['probe_pins'] and all(o['kind']=='PTH' and o['supported'] and o['layers']=={1,2} for o in obs),'unsupported physical pad scope')
    anchors=[(o['name'],o['net'],Point(*o['center'])) for o in obs];layers={}
    with zipfile.ZipFile(b) as z:
        gko=z.read('Gerber_BoardOutlineLayer.GKO')
        require(gko.count(b'G04 Rect Start*')==gko.count(b'G04 Rect End*')==1,'unknown board edge path')
        gko=read_ops(gko.replace(b'G04 Rect Start*',b'G04 Track Start*').replace(b'G04 Rect End*',b'G04 Track End*'))
        for layer,n in ((1,'Gerber_TopLayer.GTL'),(2,'Gerber_BottomLayer.GBL')):
            ops=read_ops(z.read(n),tagged=True);lower,upper=enclosure([q for _,q in ops])
            old_roots=rootmap(g2[layer],anchors);r0=rootmap(lower,anchors);r1=rootmap(upper,anchors)
            require(old_roots.keys()==r0.keys()==r1.keys(),'strict CAM root partition differs')
            exact=exact_edge_lower(ops,gko,outline)
            require(exact>=Decimal(str(edge)),'actual exact manufacturing edge clearance '+str(exact)+' < '+str(edge))
            rr=hard_graph((lower,upper,lower,upper),anchors,clear,edge,outline,exact_edge=float(exact))
            layers[str(layer)]=dict(actual_edge_lower_mm=str(exact),required_edge_mm=edge,required_foreign_clearance_mm=clear,roots=len(rr[0]),owned_anchors=len(anchors))
    require(fsha(legacy)==legacy_proof['gerber_sha256'] and fsha(raw46)==raw_proof['gerber_sha256'] and fsha(b)==der['derived_archive_sha256'],'dual archive changed during physical review')
    return dict(capture_pair_authority=pair_authority,legacy_gerber_sha256=fsha(legacy),raw_fs46_sha256=fsha(raw46),raw_fs46_receipt_sha256=fsha(raw_receipt),derived_fs46_sha256=fsha(b),derived_receipt_sha256=derivation_sha,same_revision_design_files=files,format_comparison=correspondence,strict_graph=layers,scope='precise named two-layer PTH manufacturing geometry evidence; not release approval, incumbent trained Skill gates remain mandatory')
def produce(index,legacy,legacy_proof,folder,payload46,tool,policy,*,opened_copy,official_doc):
    # File names are new. The original FS45 and its receipt remain untouched.
    folder=Path(folder);native=folder/'official-fs46';native.mkdir(exist_ok=False)
    archive=native/'native-gerber-FS46.zip'
    with archive.open('xb') as f:f.write(payload46)
    for name in ('native-drc.json','native-netlists.json','native-component-pad-map.json'):
        with (native/name).open('xb') as f:f.write((folder/name).read_bytes())
    with zipfile.ZipFile(archive) as z:names=z.namelist()
    from transaction import binding
    opened=Path(opened_copy).resolve(strict=True)
    require(binding(opened)==binding(index)==legacy_proof['design_files'],'official reopened copy identity changed')
    with (native/'official-getGerberFile-doc.json').open('xb') as f:f.write(Path(official_doc).read_bytes())
    raw=dict(legacy_proof,opened_copy_index=str(opened),opened_copy_binding=legacy_proof['design_files'],official_precision_doc_sha256=fsha(official_doc),gerber_sha256=fsha(archive),gerber_members=names,scope='fresh offline official 4:6 export; no independent release decision',native_tool=tool,new_index=str(Path(index).resolve()),legacy_raw_archive_sha256=legacy_proof['gerber_sha256'],legacy_raw_receipt_sha256=fsha(folder/'capture-receipt.json'))
    raw_receipt=native/'capture-receipt.json';write_new(raw_receipt,raw)
    result=dict(mode=MODE,status='hold',raw_archive=str(archive),raw_receipt=str(raw_receipt),raw_receipt_sha256=fsha(raw_receipt))
    try:
        derived=folder/'derived-fs46';create_new(index,archive,raw_receipt,result['raw_receipt_sha256'],derived)
        ds=fsha(derived/'derivation-receipt.json');cam=derived/'derived-gerber-FS46.zip'
        result.update(derived_dir=str(derived),derivation_receipt_sha256=ds,review_archive=str(cam),derived_archive_sha256=fsha(cam))
        physical=owned_cam(index,legacy,legacy_proof,archive,raw,raw_receipt,derived,ds,policy,require_same_session=True)
        result.update(status='complete',physical=physical)
    except Exception as e:result['hold_reason']=str(e)
    write_new(folder/'precision-cam-evidence.json',result)
    if result['status']=='complete':
        from local_stage_progress import checkpoint
        checkpoint('native-precise',(result['raw_receipt'],result['raw_receipt_sha256']),
                   (result['review_archive'],result['derived_archive_sha256']),
                   (folder/'precision-cam-evidence.json',fsha(folder/'precision-cam-evidence.json')))
    return result
def pair_side(meta):
    r=bound47(meta)
    return {k:r[k] for k in ('raw_receipt_sha256','derived_dir','derivation_receipt_sha256')}
def pair_inputs(before,after):
    a,b=[bound47(v) for v in (before,after)]
    def side(v):return {k:v[k] for k in ('raw_receipt_sha256','derived_dir','derivation_receipt_sha256')}
    return Path(a['raw_archive']),Path(b['raw_archive']),json.loads(Path(a['raw_receipt']).read_bytes()),json.loads(Path(b['raw_receipt']).read_bytes()),{'before':side(a),'after':side(b)}
