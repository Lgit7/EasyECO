"""Deterministic, auditable derivative of a bounded native FS46 capture.
Never edits the original, changes its receipt, or claims original Gerber conformance.
Only identical-state zero-length LINE draws in G36 contours are removed, preserving
the entire remainder (including aperture records, polarity, drills and probes).
Unknown dialects and semantic edits are HOLD.
"""
import hashlib,json,zipfile,io,re,copy,datetime,os
from pathlib import Path,PurePosixPath
from finish_gerber_bounds import linear_contour,read_ops
KNOWN={'.GTL','.GBL','.GTO','.GBO','.GTS','.GBS','.GKO','.GDD'}
CHANGES={'.GTL','.GBL','.GDD'}
LAYER_NAMES={'Gerber_TopLayer.GTL','Gerber_BottomLayer.GBL','Gerber_TopSilkscreenLayer.GTO','Gerber_BottomSilkscreenLayer.GBO','Gerber_TopSolderMaskLayer.GTS','Gerber_BottomSolderMaskLayer.GBS','Gerber_BoardOutlineLayer.GKO','Gerber_DrillDrawingLayer.GDD'}
def exact_members(names):
    required=LAYER_NAMES|{'Drill_PTH_Through.DRL','FlyingProbeTesting.json'}
    extra=set(names)-required
    return len(names)==len(set(names))==11 and required<=set(names) and len(extra)==1 and Path(next(iter(extra))).suffix.lower()=='.txt' and all(PurePosixPath(v).name==v and not any(c in v for c in (chr(92),':','..',chr(0))) for v in names)
ROUND='1,1,$1,$2,$3*1,1,$1,$4,$5*1,1,$1,0-$2,0-$3*1,1,$1,0-$4,0-$5*20,1,$1,$2,$3,$4,$5,0*20,1,$1,$4,$5,0-$2,0-$3,0*20,1,$1,0-$2,0-$3,0-$4,0-$5,0*20,1,$1,0-$4,0-$5,$2,$3,0*4,1,4,$2,$3,$4,$5,0-$2,0-$3,0-$4,0-$5,$2,$3,0*'
ICON='4,1,4,0.28,-0.28,-0.28,-0.28,-0.28,0.28,0.28,0.28,0.28,-0.28,0*4,0,4,0.233333,-0.233333,0.233333,0.233333,-0.233333,0.233333,-0.233333,-0.233333,0.233333,-0.233333,0*'
DRAW=re.compile(rb'G0([123])X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([123])\*')
def need(cond,msg):
    if not cond:raise ValueError('derived FS46 HOLD: '+msg)
def sha(v):return hashlib.sha256(v).hexdigest()
def fsha(p):return sha(Path(p).read_bytes())
def canonical(o):return json.dumps(o,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')
def state(mode,op,pos,region,pol,ap):return dict(mode=mode,operation=op,coordinate_ticks=pos,region=region,polarity=pol,aperture=ap)
def transform(data,member):
    ext=Path(member).suffix.upper()
    need(ext in KNOWN and len(data)<=5_000_000 and b'\x00' not in data and data.endswith((b'\n',b'\r')),'unexpected Gerber member/size')
    raw=data.splitlines(keepends=True);need(all(x.endswith((b'\r\n',b'\n')) for x in raw),'unsupported line terminator')
    # Strict complete-line grammar; no arbitrary command blocks or inherited
    # coordinate modes. G04 comments are inert and unchanged.
    unit=False;fmt=False;multi=False;end=False;region=False;contours=[];current=None;position=None;mode=None;operation=None;polarity='D';aperture=None;defs={};macros=set();events=[];kept=[];cuts=[];regions=0
    def finish_contour():
        nonlocal current
        need(current is not None and len(current)>=4 and current[0]==current[-1],'open/short contour')
        # Exact millionth-mm ticks; R2 proof independently validates cut-ins.
        linear_contour([(x/1_000_000,y/1_000_000) for x,y in current]);contours.append(current);current=None
    for line_no,line in enumerate(raw,1):
        s=line.rstrip(b'\r\n')
        if not s:kept.append(line);continue
        need(not end,'trailing nonblank data after M02')
        old=state(mode,operation,position,region,polarity,aperture)
        skip=False
        if s.startswith(b'G04 ') and s.endswith(b'*'):
            need(s.count(b'*')==1,'ambiguous comment')
            if b'Scale:' in s:need(s==b'G04 Scale: 100 percent, Rotated: No, Reflected: No*','transform')
        elif s==b'%FSLAX46Y46*%':
            need(not fmt and position is None and not region,'duplicate/late FS46');fmt=True
        elif s==b'%MOMM*%':need(not unit and position is None and not region,'duplicate/late metric');unit=True
        elif s==b'G75*':need(not multi and not region,'late arc quadrant');multi=True
        elif s in (b'%LPD*%',b'%LPC*%'):
            need(not region,'polarity within region');polarity=s[3:4].decode()
        elif s.startswith(b'%AM'):
            need(not region and position is None and fmt and unit,'late macro')
            valid={('%AMRoundRect*'+ROUND+'%').encode():'RoundRect',('%AMIconRect*'+ICON+'%').encode():'IconRect'}
            need(s in valid and valid[s] not in macros,'unrecognized aperture macro');macros.add(valid[s])
        elif s.startswith(b'%ADD'):
            m=re.fullmatch(rb'%ADD([1-9]\d+)(C|R|RoundRect|IconRect)(?:,([+-]?[0-9]{1,4}(?:\.[0-9]{1,6})?(?:X[+-]?[0-9]{1,4}(?:\.[0-9]{1,6})?)*))?\*%',s)
            need(m and not region and position is None and fmt and unit,'unsupported aperture declaration')
            d=int(m[1]);kind=m[2].decode();params=m[3].decode().split('X') if m[3] else []
            count={'C':(1,2) if ext=='.GDD' else (1,), 'R':(2,), 'RoundRect':(5,), 'IconRect':(0,)}[kind]
            need(d>=10 and d not in defs and len(params) in count and (kind in ('C','R') or kind in macros),'duplicate or wrong aperture arity')
            from decimal import Decimal
            try:valid=all(Decimal(q).is_finite() and 0<abs(Decimal(q))<=20 and (Decimal(q)>0 or kind=='RoundRect' and i>0) for i,q in enumerate(params))
            except Exception:valid=False
            need(valid,'invalid aperture parameter');defs[d]=s.decode()
        elif re.fullmatch(rb'G54D[1-9]\d+\*',s):
            d=int(s[4:-1]);need(d in defs and not region,'undefined or angular aperture');aperture=d
        elif s==b'G36*':
            need(not region and fmt and unit,'nested or early contour');region=True;current=None;contours=[];regions+=1
        elif s==b'G37*':
            need(region,'G37 without G36');finish_contour();need(contours,'empty region');region=False
        elif s==b'M02*':need(not region and fmt and unit and multi,'incomplete archive member');end=True
        else:
            m=DRAW.fullmatch(s);need(m and fmt and unit and multi,'unknown geometry command')
            md=int(m[1]);op=int(m[6]);xy=(int(m[2]),int(m[3]));hasij=m[4] is not None
            need(max(map(abs,xy))<=500_000_000,'unsupported extent')
            if op==2:
                need(md==1 and not hasij,'unsupported move')
                if region:
                    if current is not None:finish_contour()
                    current=[xy]
            elif op==3:
                need(not region and md==1 and not hasij and aperture is not None,'unsupported flash')
            else:
                need(position is not None and (md==1 and not hasij or md in (2,3) and hasij and multi),'unsupported draw')
                if region:
                    need(md==1 and current is not None and current[-1]==position,'unsupported/nonlinear region contour')
                    if position==xy:
                        # If the deleted instruction would alter a modal state,
                        # refuse; never silently strip a state transition.
                        need(ext in CHANGES and mode==1 and operation==1 and len(current)>=2,'non-redundant/unsupported region zero-length command')
                        skip=True
                    else:current.append(xy)
                else:need(aperture is not None,'unbound draw aperture')
            mode,operation,position=md,op,xy
        new=state(mode,operation,position,region,polarity,aperture)
        if skip:
            need(old==new,'dropping a modal state change')
            cuts.append(dict(line_number=line_no,bytes_hex=line.hex(),xy_ticks=list(position),format='46',state=new,reason='identical-state zero-length linear segment inside region; other geometry untouched'))
        else:
            kept.append(line);events.append([sha(line),new])
    need(end and fmt and unit,'missing format/units/end marker')
    return b''.join(kept),dict(raw_member_sha256=sha(data),derived_member_sha256=sha(b''.join(kept)),raw_bytes=len(data),derived_bytes=sum(map(len,kept)),regions=regions,removed=cuts,retained_event_sha256=sha(canonical(events)))
def checked_transform(data,n):
    new,report=transform(data,n)
    twice,rr=transform(new,n)
    need(twice==new and not rr['removed'] and rr['retained_event_sha256']==report['retained_event_sha256'],'retained state/command trace differs')
    # Verify exact reversible splice at original positions, not just counts.
    drops={r['line_number']:bytes.fromhex(r['bytes_hex']) for r in report['removed']};remaining=iter(new.splitlines(keepends=True))
    restored=b''.join(drops[i] if i in drops else next(remaining) for i in range(1,len(data.splitlines(keepends=True))+1))
    need(restored==data and next(remaining,None) is None,'raw reconstruction failed')
    return new,report
def derive_bytes(raw,expected_members):
    need(len(raw)<=50_000_000,'large archive')
    out=io.BytesIO();reports={}
    with zipfile.ZipFile(io.BytesIO(raw)) as src,zipfile.ZipFile(out,'w') as dst:
        infos=src.infolist();names=[i.filename for i in infos]
        need(names==expected_members and len(names)==len(set(names)) and len(names)<=32,'member list/identity differs')
        need(exact_members(names),'unsupported, absent or extra manufacturing member')
        need(sum(i.file_size for i in infos)<=50_000_000 and not src.testzip(),'ZIP integrity/size')
        dst.comment=src.comment
        for zi in infos:
            n=zi.filename; ext=Path(n).suffix.upper()
            need(PurePosixPath(n).name==n and not any(a in n for a in ('\\',':','..','\x00')) and zi.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) and not zi.flag_bits&1 and not zi.is_dir() and zi.file_size<=10_000_000,'unsafe or unsupported ZIP member')
            data=src.read(zi)
            if ext in KNOWN:
                new,report=checked_transform(data,n)
                if ext in ('.GTL','.GBL'):read_ops(new) # strict independent physical subset, not original format approval
            else:
                need(n in ('Drill_PTH_Through.DRL','FlyingProbeTesting.json') or ext=='.TXT','unexpected archive payload')
                new=data;report=dict(raw_member_sha256=sha(data),derived_member_sha256=sha(data),raw_bytes=len(data),derived_bytes=len(data),removed=[])
            reports[n]=report;dst.writestr(copy.copy(zi),new)
    return out.getvalue(),reports
def raw_binding(index,archive,receipt,expected_receipt_sha):
    from skill_finish_exec import capture_binding
    from skill_finish_exec import _target_objects
    from layout_skill import SCRIPTS
    import sys,math
    ip=Path(index).resolve(strict=True); ap=Path(archive).resolve(strict=True); rp=Path(receipt).resolve(strict=True)
    need(rp.parent==ap.parent and rp.name=='capture-receipt.json' and fsha(rp)==expected_receipt_sha,'raw native receipt identity')
    r=json.loads(rp.read_bytes())
    idx,files,board=capture_binding(ip,ap,r);need(Path(r['new_index']).resolve(strict=True)==ip,'native receipt not for this exact source revision')
    if 'opened_copy_index' in r or 'opened_copy_binding' in r:
        from transaction import binding
        need(r.get('opened_copy_binding')==files==binding(Path(r['opened_copy_index']).resolve(strict=True)),'official reopened design copy binding')
        doc=rp.parent/'official-getGerberFile-doc.json';need(fsha(doc)==r.get('official_precision_doc_sha256'),'official precision API doc binding')
        data=json.loads(doc.read_bytes());need('integerNumber: 4, decimalNumber: 6' in data.get('example','') and '4:5' in data.get('remarks',''),'official documented precision')
    tool=r.get('native_tool',{});need(r.get('scope')=='fresh offline official 4:6 export; no independent release decision' and tool.get('verified') is True and tool.get('bridge_version')=='4.1.148.7025a4ca' and tool.get('cli_sha256')=='dc893fe7b523d385ce01931e9ca584fd4193d6d01611c142df4143056ddb728e','unsupported raw exporter authority')
    need(r['component_count']>0 and r['pad_count']>0 and r['flylines']==0,'incomplete native capture')
    for name,fld in [('native-drc.json','drc_sha256'),('native-netlists.json','netlists_sha256'),('native-component-pad-map.json','pad_map_sha256')]:
        need(fsha(ap.parent/name)==r.get(fld),'native attached file digest')
    report=json.loads((ap.parent/'native-drc.json').read_bytes());drc=report['results']['pcb']
    need(drc.get('state')=='passed' and drc.get('failedItems')==drc.get('totalCount')==0 and drc.get('violations')==[] and drc.get('groups') and all(v.get('count')==0 for v in drc['groups']),'native PCB findings')
    need(report['design_files']==r['design_files']==report['reopened_files'] and not report['changed_on_open'] and report['summary']['unchanged_readback'] is True and report['readback']==dict(pcb_equal=True,schematic_equal=True,bom_equal=True) and report['flylines']==0 and not report.get('pad_map_errors'),'incomplete native readback')
    sys.path.insert(0,str(SCRIPTS))
    try:_,obs=_target_objects(board,SCRIPTS)
    finally:sys.path.remove(str(SCRIPTS))
    saved={o['name']:(o['net'],tuple(o['center'])) for o in obs if o['kind']=='PTH' and o['supported'] and o['layers']=={1,2}}
    padmap=json.loads((ap.parent/'native-component-pad-map.json').read_bytes());n={}
    need(len(obs)==len(saved)==r['pad_count'] and len(padmap)==r['component_count'],'native padmap inventory')
    for q in padmap:
        for x in q['pads']:
            key=q['ref']+'.'+x['pin'];need(key not in n and key in saved and x['layer']==12 and x['net']==saved[key][0] and math.dist((x['x']*.0254,x['y']*.0254),saved[key][1])<1e-8,'source to native physical map mismatch');n[key]=x['net']
    need(n.keys()==saved.keys() and len(n)==r['pad_count'],'native map incomplete')
    # Native schematic and PCB netlist representations have different metadata.
    # Compare every electrical terminal, designator, footprint and source UID.
    nets=json.loads((ap.parent/'native-netlists.json').read_bytes())
    def netbody(x):
        o=json.loads(x);need(isinstance(o.get('projectId'),str) and len(o.get('components',{}))==r['component_count'],'native netlist shape')
        ids={};pins={}
        for uid,q in o['components'].items():
            ref=q['props']['Designator'];need(ref not in ids,'duplicate native netlist part')
            ids[ref]=(uid,q['props']['Footprint'])
            for pin,x in q['pinInfoMap'].items():
                key=ref+'.'+pin;need(key not in pins and x['number']==pin,'ambiguous native netlist terminal');pins[key]=x['net']
        need(pins==n and len(pins)==r['pad_count'],'native netlist does not match every mapped saved terminal')
        need(all(ids[q['ref']][1]==q['footprint']['uuid'] for q in padmap),'native footprint map mismatch')
        return ids,pins
    need(netbody(nets['source'])==netbody(nets['layout']),'native source/layout electrical identity differs')
    need(fsha(ap)==r['gerber_sha256'] and fsha(rp)==expected_receipt_sha,'capture changed during binding')
    return r
def build(index,raw,raw_receipt,raw_receipt_sha):
    r=raw_binding(index,raw,raw_receipt,raw_receipt_sha)
    data=Path(raw).read_bytes();need(sha(data)==r['gerber_sha256'],'raw capture bytes changed')
    payload,reports=derive_bytes(data,r['gerber_members'])
    # A fully valid source has an explicitly recorded identical-command derivative.
    # No removed commands is not missing evidence or proof of original compliance.
    proof=dict(protocol='easyeco-derived-fs46-identical-state-linear-zero-v1',scope='derived artifact, not original native receipt or manufacturing approval',raw_archive_sha256=sha(data),raw_receipt_sha256=raw_receipt_sha,raw_native_design_files=r['design_files'],raw_pcb_sha256=r['pcb_sha256'],derived_archive_sha256=sha(payload),members=reports,derivation_script_sha256=fsha(__file__),strict_bounds_script_sha256=fsha(Path(__file__).with_name('finish_gerber_bounds.py')))
    need(fsha(raw)==r['gerber_sha256'] and fsha(raw_receipt)==raw_receipt_sha,'raw binding changed after transformation')
    return payload,proof
def create_new(index,raw,raw_receipt,raw_receipt_sha,outdir):
    payload,proof=build(index,raw,raw_receipt,raw_receipt_sha)
    out=Path(outdir);out.mkdir(exist_ok=False)
    with (out/'derived-gerber-FS46.zip').open('xb') as f:f.write(payload);f.flush();os.fsync(f.fileno())
    # The commit marker is last. Incomplete directories cannot verify.
    with (out/'derivation-receipt.json').open('xb') as f:f.write(canonical(proof));f.flush();os.fsync(f.fileno())
    return out
def verify(index,raw,raw_receipt,expected_raw_receipt_sha,outdir,expected_derivation_receipt_sha):
    out=Path(outdir);r=out/'derivation-receipt.json';z=out/'derived-gerber-FS46.zip'
    need(fsha(r)==expected_derivation_receipt_sha,'derived receipt identity')
    payload,proof=build(index,raw,raw_receipt,expected_raw_receipt_sha)
    need(r.read_bytes()==canonical(proof) and z.read_bytes()==payload and fsha(z)==proof['derived_archive_sha256'],'not the exact deterministic derivative')
    return z,proof
