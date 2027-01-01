"""Advisory comparison of official design identity and unchanged manufacturing probe labels.
Never edits a name, grants release, or returns a successful normal CAM capture.
"""
import hashlib,math,re
from collections import defaultdict
from pathlib import Path

class DiagnosticOnly(ValueError):
    def __init__(self,record):
        self.record=record
        super().__init__('raw probe name mismatch remains a manufacturing blocker')

def need(ok,reason):
    if not ok:raise ValueError('probe identity diagnostic: '+reason)

def witness(index,baseline,proof,live_raw=None):
    """Read the same-run official identity. Stored-only replay is marked explicitly."""
    from transaction import binding
    import native_authority as N
    baseline=Path(baseline);index=Path(index)
    current=binding(index);original=binding(baseline)
    need(isinstance(proof,dict) and proof.get('passed') is True and proof.get('kind')=='fresh native JLCEDA connectivity only'
         and proof.get('differences')==[] and not proof.get('embedded_vias')
         and proof.get('design_files')==original and proof.get('reopened_files')==original
         and N._tool_valid(proof.get('tool')) and all(N._hex(proof.get(k)) for k in ('mapping_sha256','schematic_export_sha256','pcb_export_sha256')),
         'unbound or unsupported native identity')
    sch={k:v for k,v in original.items() if k.startswith('sch/')}
    need(bool(sch) and sch=={k:v for k,v in current.items() if k.startswith('sch/')},'schematic changed')
    a,_=N.saved_identity(baseline);b,_=N.saved_identity(index)
    need(a==b and N._hash(b)==proof['mapping_sha256'] and sum(len(c['pins']) for c in b.values())==proof.get('matched_pins'),
         'current saved UID, footprint or pin map differs from official schematic/PCB')
    if live_raw is not None:
        # Only the parent production flow supplies this just-read official export.
        N.require_current(baseline,proof)
        _,fresh=N.parse_export(live_raw,index=index)
        need(fresh==b,'fresh PCB export differs from the official pair')
    return b,dict(mapping_sha256=proof['mapping_sha256'],official_schematic_export_sha256=proof['schematic_export_sha256'],
        official_pcb_export_sha256=proof['pcb_export_sha256'],actual_pcb_export_sha256=N._hash(live_raw) if live_raw is not None else None,
        scope='same_run_official_and_live_pcb' if live_raw is not None else 'retrospective_hash_bound_only',
        matched_pins=proof['matched_pins'])

def full_rect_contact(atom,probe,copper):
    from shapely.geometry import box
    from shapely.affinity import rotate, translate
    s=atom['shape'];inst=atom['instance'];width=s['width']*.0254;height=s['height']*.0254
    need(s.get('radius')==0 and width>0 and height>0,'non-rectangular alias terminal unsupported')
    theta=math.radians(inst['angle']);cx=(inst['x']+atom['x']*math.cos(theta)-atom['y']*math.sin(theta))*.0254
    cy=(inst['y']+atom['x']*math.sin(theta)+atom['y']*math.cos(theta))*.0254
    need(math.dist((cx,cy),(probe['PIN_X']*.0254,probe['PIN_Y']*.0254))<.004,'alias physical pad center differs')
    nominal=translate(rotate(box(-width/2,-height/2,width/2,height/2),atom['angle']+inst['angle'],origin=(0,0)),cx,cy)
    # 0.2 micrometre edge serialization tolerance; no large missing corners,
    # trace-only centre hits, voids, split pads or via-in-pad assumptions.
    missing=nominal.difference(copper).area
    need(not copper.is_empty and copper.buffer(.0002).covers(nominal) and missing<=nominal.area*.0005,
         'actual copper does not contain the entire expected alias pad')
    return dict(actual_missing_pad_mm2=missing,nominal_pad_mm2=nominal.area,edge_tolerance_mm=.0002)

def classify(known,seen,identity,atoms,roots,labels,shorts,splits,alias_copper):
    """Trace every probe endpoint and conductive root; return only review candidates."""
    need(not shorts and not splits,'manufacturing copper has a short or split')
    need(set(known)==set(seen)==set(atoms) and set(known)<=set(roots) and set(roots)==set(labels),'physical inventory conflict')
    expected={(r,str(k)):v for r,w in identity.items() for k,v in w['pins'].items()}
    phys=set();logical=set();maps=defaultdict(set);rev=defaultdict(set);floating=defaultdict(set);groups=defaultdict(list)
    byroot=defaultdict(set);bylabel=defaultdict(set)
    for k,root in roots.items():
        need(root is not None and isinstance(labels[k],str) and bool(labels[k]),'unknown actual copper root')
        byroot[root].add(labels[k]);bylabel[labels[k]].add(root)
    need(all(len(v)==1 for v in byroot.values()) and all(len(v)==1 for v in bylabel.values()),'mixed roots or disconnected endpoint group')
    for k,net in known.items():
        a=atoms[k];ref=a.get('ref');pin=str(a.get('pin'));uid=a.get('id');logical.add((ref,pin))
        need(isinstance(uid,str) and bool(uid) and (ref,pin,uid) not in phys,'duplicate or unknown physical pad UUID')
        phys.add((ref,pin,uid))
        need((ref,pin) in expected and expected[(ref,pin)]==a.get('net')==net and labels[k]==(net or 'NC:'+k),'physical pad disagrees with official map')
        token=seen[k].get('NET_NAME');need(isinstance(token,str) and bool(token.strip()),'blank manufacturing probe label')
        if net:maps[net].add(token);rev[token].add(net);groups[net].append(k)
        else:floating[token].add(k)
    need(logical==set(expected),'official logical endpoints absent')
    need(all(len(s)==1 for s in maps.values()) and all(len(s)==1 for s in rev.values()),'probe/native name mapping is not one-to-one')
    need(not set(rev)&set(floating) and all(len(s)==1 for s in floating.values()),'named/empty probe labels collide')
    aliases=[]
    for net,ss in sorted(maps.items()):
        token=next(iter(ss))
        if token==net:continue
        need(re.fullmatch(r'NET_[1-9][0-9]{0,7}',token) is not None and token not in maps,'not an unclaimed anonymous exporter label')
        members=groups[net]
        need(len({(atoms[k]['ref'],str(atoms[k]['pin'])) for k in members})>=2,'singleton/ambiguous raw name')
        node=roots[members[0]];same_root=[k for k in known if roots[k]==node]
        need(set(members)==set(same_root)=={k for k,v in seen.items() if v['NET_NAME']==token},'extra, split or missing raw probe endpoint')
        endpoints=[]
        for k in sorted(members):
            a=atoms[k];p=seen[k];s=a.get('shape',{});inst=a.get('instance',{})
            need(p.get('PIN_TYPE')=='SMD' and p.get('LAYER')=='T' and p.get('PAD_SHAPE')=='R' and p.get('HOLE_SIZE')==0 and p.get('HOLE_LEN')==0
                and a.get('layer')==1 and inst.get('layer')==1 and s.get('type')=='RECT' and not a.get('hole'),'unsupported alias terminal geometry')
            vals=[s.get('width'),s.get('height'),p.get('PAD_SIZEX'),p.get('PAD_SIZEY'),p.get('PAD_ANGLE'),a.get('angle'),inst.get('angle')]
            need(all(type(v) in (float,int) and math.isfinite(v) for v in vals),'invalid terminal geometry')
            w,h,pw,ph,pa,aa,ia=vals;need(min(w,h,pw,ph)>0 and abs(w-pw)<.003 and abs(h-ph)<.003 and abs((aa+ia-pa+90)%180-90)<.01,'alias pad shape, size or orientation mismatch')
            need(k in alias_copper,'actual alias pad copper not supplied')
            contact=full_rect_contact(a,p,alias_copper[k])
            endpoints.append(dict(ref=a['ref'],pin=str(a['pin']),physical_pad_id=a['id'],footprint=identity[a['ref']]['footprint'],area_witness=contact,
                design_uid=identity[a['ref']]['uid'],probe_pin_raw=p['PIN_NAME'],probe_net_raw=p['NET_NAME'],position_mil=[p['PIN_X'],p['PIN_Y']]))
        aliases.append(dict(native_net=net,raw_export_net=token,endpoints=endpoints,actual_via_contacts_in_root=sorted(k for k in roots if k not in known and roots[k]==node)))
    need(bool(aliases),'no mismatched label to diagnose')
    return dict(kind='raw_manufacturing_name_mismatch_with_physical_correspondence',aliases=aliases,physical_pad_count=len(phys),
        logical_pin_count=len(logical),named_net_count=len(maps),raw_name_gate='blocked',release_authorized=False,
        limitations=['Raw exported names remain different. No CAD rewrite, manufacturing sign-off or electrical/RF validation.'])

def verify_tracks(rows,aliases,geometry,orphans):
    """Cover each native alias track with the matching actual two-layer copper root.
    Restricted to ordinary LINE + proved via/contact geometry; never retag a plot.
    """
    import json
    from shapely.geometry import LineString
    active={}
    for t,ident,obj in rows:
        if obj is None:active.pop((t,ident),None)
        else:active[t,ident]=obj
    declared=set()
    for (t,ident),obj in active.items():
        if t=='NET':
            if isinstance(ident,(list,tuple)):x=ident
            else:
                try:x=json.loads(ident)
                except (ValueError,TypeError):raise ValueError('unrecognized native net definition')
            need(len(x)==2 and x[0]=='NET' and isinstance(x[1],str),'unrecognized native net definition')
            if x[1]:declared.add(x[1])
        if isinstance(obj.get('netName'),str) and obj['netName']:declared.add(obj['netName'])
    for alias in aliases:
        n=alias['native_net'];raw=alias['raw_export_net']
        need(raw not in declared,'raw token is already reserved by a native copper net or object')
        details=[];layer_length={};missing_area=0.
        for (t,i),obj in active.items():
            if obj.get('netName')!=n:continue
            if t in ('PAD_NET','VIA'):continue
            need(t=='LINE','unsupported routed geometry on the aliased native net')
            l=obj.get('layerId');w=obj.get('width');xy=[obj.get(s) for s in ('startX','startY','endX','endY')]
            need(type(l) is int and l in (1,2) and all(type(v) in (int,float) and math.isfinite(v) for v in [w,*xy]) and w>0,'invalid native route segment')
            line=LineString([(xy[0]*.0254,xy[1]*.0254),(xy[2]*.0254,xy[3]*.0254)])
            g=geometry.get((n,l));need(line.length>0 and g is not None and not g.is_empty,'routed track does not have a proved labeled copper root')
            # Flat-ended body, beyond mere centreline agreement. Native joints
            # and contact flashes may add copper; a disconnected duplicate stub
            # or missing track width cannot be excused as an export name.
            footprint=line.buffer(w*.0254/2,cap_style=2);missing=footprint.difference(g).area
            need(g.buffer(.0002).covers(footprint) and missing<=.0005*footprint.area,'native alias track is not fully on its measured copper root')
            layer_length[l]=layer_length.get(l,0.)+line.length;missing_area+=missing;details.append(i)
        need(bool(details),'no actual routable LINE evidence for this native name')
        alias['root_bound_native_segments']=len(details);alias['root_bound_trace_length_mm']=sum(layer_length.values())
        alias['trace_missing_mm2']=missing_area
    return {str(layer):area for layer,area in orphans.items()}

def bound_archive(arc):
    # Use exactly one immutable snapshot for the binding, inventory and all
    # CAM parses, even if the original path is replaced between operations.
    import io,zipfile
    from via_neck_bound import unique_names
    raw=Path(arc['path']).read_bytes()
    need(hashlib.sha256(raw).hexdigest()==arc['sha256'],'Gerber archive binding differs')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names=z.namelist()
            unique_names(names)
            need(bool(names) and isinstance(arc.get('files'),dict) and set(names)==set(arc['files']),'archive member inventory differs')
            for name in names:
                blob=z.read(name)
                need(arc['files'][name]==dict(bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest()),'archive member binding differs')
    except zipfile.BadZipFile as exc:raise ValueError('invalid manufacturing archive') from exc
    return io.BytesIO(raw)

def check_table(tab):
    need(isinstance(tab,dict) and isinstance(tab.get('fields'),list) and isinstance(tab.get('rows'),list),'unknown raw probe table')
    fs=tab['fields']
    need(bool(fs) and all(isinstance(f,str) and f and f==f.strip() for f in fs)
         and len({f.casefold() for f in fs})==len(fs),'ambiguous raw probe fields')
    need(all(isinstance(r,list) and len(r)==len(fs) for r in tab['rows']),'inconsistent raw probe row width')

def capture_pair(src,dst,before,after,policy,baseline,proof,before_raw=None,after_raw=None):
    from pcb_review import inspect_project
    from skill_copper_stage import cam_capture,region_model
    out={}
    # Both raw archives must pass before interpreting either.
    before_bytes,after_bytes=bound_archive(before),bound_archive(after)
    for label,index,arc,raw,archive in [('before',src,before,before_raw,before_bytes),('after',dst,after,after_raw,after_bytes)]:
        a,meta=witness(index,baseline,proof,raw)
        board=inspect_project(index)[2];outline=region_model(board)[1]
        try:cam_capture(index,archive,policy,outline,_probe_identity_diagnostic=a)
        except DiagnosticOnly as tagged:record=tagged.record
        else:raise ValueError('diagnostic call must not return an accepted capture')
        out[label]=dict(record,official_identity=meta,archive_sha256=arc['sha256'],pcb_sha256=hashlib.sha256(board.read_bytes()).hexdigest())
    def groups(entry):
        return [(x['native_net'],x['raw_export_net'],[(p['ref'],p['pin'],p['physical_pad_id'],p['design_uid'],p['footprint'],p['position_mil']) for p in x['endpoints']]) for x in entry['aliases']]
    need(groups(out['before'])==groups(out['after']),'raw name, physical group, or footprint moved across copper operation')
    return dict(before=out['before'],after=out['after'],release_authorized=False,raw_name_gate='blocked')
