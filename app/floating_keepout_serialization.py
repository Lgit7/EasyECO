"""Witness a native display/empty-NET serialization without declaring a floating pin NC.
Operates only in the copper stage on a fresh, independent save with explicit
new verified guards, a fully checked named pin inventory and an existing acute
schematic floating-pin warning. Never modifies either design or an ERC result.
"""
from collections import Counter
import hashlib, json, re, zipfile
from pathlib import Path
from native import records, read, decode
from pcb_review import inspect_project
from native_authority import saved_identity, require_current
from pcb_visual import collect_visual
from crosscheck import sheet
from empty_net_normalization import ID, BODY, need, canon, delta, _zip
from power_copper import read_created_keepouts
from skill_copper_stage import live_noncopper

# Only newly created UI display preferences actually observed. Matching a
# prefix or even matching only field names does not constitute evidence.
DISPLAY={
 ('ALL',0):{'color':None,'display':True},
 ('DRC',0):{'color':'#FFCC00'},('PROHIBITEDREGION',0):{'color':'#9966FF'},
 ('PARTITION',0):{'color':'#C0C0C0'},
 **{('ALL',n):{'color':None,'display':False} for n in (48,49,50,51)},
 **{(k,):{'color':c,'display':True} for k,c in {
 'CURSOR':'#00ffff','BACKGROUND':'#000000','GRID':'#ffffff',
 'BOLDGRID':'#ffffff','COORDINATEAXIS':'#ffffff','SELECTBOX':'#00ffff'}.items()}
}
def _display(i,o):
    key=decode(i)
    need(isinstance(key,list) and key[:1]==['PRIMITIVE'] and
         all(type(x) in (int,str) for x in key) and tuple(key[1:]) in DISPLAY and
         i==json.dumps(key,separators=(',',':')) and canon(o)==canon(DISPLAY[tuple(key[1:])]),
         'unknown or non-display primitive metadata')
def _nonpcb(path):
    """Protect all raw non-board document rows, including embedded pad libraries."""
    parts={};board=None;key=None
    with Path(path).open('rb') as f:
        for line in f:
            if not line.strip():continue
            left,sep,right=line.rstrip(b'\r\n').partition(b'||')
            need(bool(sep),'unrecognized embedded record')
            h=decode(left.decode('utf-8-sig'))
            if h.get('type')=='DOCHEAD':
                doc=decode(right.removesuffix(b'|').decode());key=(doc['docType'],doc['uuid'])
                need(key not in parts and (key[0]!='PCB' or board is None),'duplicate embedded document')
                if key[0]=='PCB':board=key
                else:parts[key]=hashlib.sha256()
            need(key is not None,'unbound embedded record')
            if key[0]!='PCB':parts[key].update(line)
    need(board is not None,'missing PCB document')
    return board,{k:v.hexdigest() for k,v in parts.items()}

def _rows_delta(pre,post,specs,ids,operation):
    """All active records, unlike the normal coarse display exclusions."""
    def index(rows):
        out={}
        for t,i,o in rows:
            need((t,i) not in out,'duplicate native record identity')
            out[t,i]=o
        return out
    a,b=index(pre),index(post)
    need(a.keys()<=b.keys() and all(canon(v)==canon(b[k]) for k,v in a.items()),
         'deleted or altered native record')
    plus={k:b[k] for k in b.keys()-a.keys()}
    need(operation.get('saved') is True and list(ids)==operation.get('keepoutCreated')
         and len(ids)==len(specs)>0 and len(set(ids))==len(ids),'new guard scope differs')
    creates=operation.get('created');aft=operation.get('after')
    need(isinstance(creates,list) and bool(creates) and len(set(creates))==len(creates)
         and operation.get('before')==[] and isinstance(aft,list) and len(aft)==len(creates)
         and {v['id'] for v in aft}==set(creates) and type(operation.get('rebuilt')) is int
         and operation['rebuilt']==len(creates),'not a full fresh first pour transaction')
    need(not any(t in ('POUR','POURED') for t,i in a),'rebuild of existing copper is not in exact delta scope')
    expected={('NET',ID)}|{('REGION',i) for i in ids}
    for v in aft:
        i=v['id'];k=('POUR',i);ck=('POURED',json.dumps(['POURED',i],separators=(',',':')))
        ent=plus.get(k,{})
        need(type(v.get('layer')) is int and ent.get('layerId')==v['layer'] and
             isinstance(v.get('net'),str) and bool(v['net']) and ent.get('netName')==v['net']
             and v.get('islands') is False and ent.get('keepIsland') is False,'unbound fresh copper definition')
        need(isinstance(plus.get(ck),dict) and bool(plus[ck].get('pourFill')),'unbound or empty new copper cache')
        expected.update((k,ck))
    display=set()
    for (t,i),o in plus.items():
        if t=='PRIMITIVE':
            _display(i,o);display.add((t,i))
    need(set(plus)==expected|display and canon(plus.get(('NET',ID)))==canon(BODY),
         'not exclusively current guards/pours/display and one exact default empty NET')
    return sorted(i for t,i in display)

def _guards(path,rows,base_rows,specs,ids):
    previous={i:o for t,i,o in base_rows if t=='REGION'}
    proof=read_created_keepouts(path,specs,ids,previous)
    new={i:o for t,i,o in rows if t=='REGION' and i in ids}
    # Disallow hidden secondary contours/holes/properties in a legal first box.
    need([p['id'] for p in proof]==ids,'guard evidence order')
    pairs=set()
    for p,s in zip(proof,specs):
        o=new[p['id']];pair=(s['ref'],s['layer']);need(pair not in pairs,'duplicate ref/layer guard');pairs.add(pair)
        need(set(o)=={'partitionId','groupId','layerId','width','name','regionType','prohibitType','path','locked','zIndex'}
             and o['groupId']==0 and o['partitionId']=='' and o['name']=='' and o['locked'] is False
             and o['zIndex']==-1 and o['width']==0.2 and o['regionType']=='PROHIBIT'
             and len(o['path'])==1 and len(o['prohibitType'])==len(set(o['prohibitType'])),'guard body/properties unsupported')
        path0=o['path'][0]
        need(isinstance(path0,list) and len(path0)==11 and path0[2]=='L','guard shape not single rectangle')
        xy=path0[:2]+path0[3:]; vertices=list(zip(xy[::2],xy[1::2]));xs={v[0] for v in vertices};ys={v[1] for v in vertices}
        need(len(xs)==2 and len(ys)==2 and vertices[0]==vertices[-1] and len(set(vertices[:-1]))==4
             and all((x0==x1)!=(y0==y1) for (x0,y0),(x1,y1) in zip(vertices,vertices[1:])),
             'unexpected guard path shape')
    return proof

def _float_scope(index):
    idx,_,board,pages=inspect_project(index); model=read(idx);parts=model['parts']
    ids=saved_identity(idx)[0]; rows=list(records(board,'PCB')); comps={}
    for t,i,o in rows:
        if t=='ATTR' and o.get('key')=='Designator':
            r=o['value'];need(r not in comps and o['parentId'] not in comps.values(),'duplicate designator');comps[r]=o['parentId']
    need(set(comps)==set(ids),'component coverage')
    vis,libs=collect_visual(board,parts)
    need(not vis['missing_footprints'] and not vis['omitted'],'unresolved physical footprint')
    actual={};expected={};blank=[]
    for t,i,o in rows:
        if t=='PAD_NET':
            k=decode(i);need(isinstance(k,list) and len(k)==4 and k[0]=='PAD_NET' and all(type(v) is str for v in k[1:]),'ambiguous PAD_NET identity')
            if k[2]:
                key=tuple(k[1:]);need(key not in actual and type(o.get('padNet')) is str,'duplicate/missing physical pad assignment');actual[key]=o['padNet']
        if t in ('LINE','ARC','VIA','POUR','FILL') and (t in ('VIA','POUR') or o.get('layerId') in (1,2)):
            need(isinstance(o.get('netName'),str) and bool(o['netName']),'unassigned conductive primitive')
    for ref,identity in ids.items():
        cid=comps[ref];pads=libs[vis['footprint_bindings'][ref]];pins=identity['pins'];seen=set()
        for atom,pad in pads.items():
            pin=str(pad.get('num') or '')
            if not pin:continue # saved_identity() revalidates the exact nonlogical legacy atom receipt
            need(pin in pins and pin not in seen,'ambiguous physical pin/footprint contact');seen.add(pin)
            expected[cid,pin,atom]=pins[pin]
            if not pins[pin]:blank.append((ref,pin,identity['uid'],cid,atom))
        need(set(pins)==seen,'incomplete physical footprint-to-pin mapping')
    need(expected==actual and len(blank)==1,'exactly one identified floating native pad required')
    ref,pin,*_=blank[0]; local=[]
    for page in pages:
        for r,part in sheet(page):
            if r==ref:
                local.append(part);need(pin in part['pins'] and part['pins'][pin] is None and pin not in part.get('no_connect',[]),
                    'floating pin not unmarked on the actual schematic')
    need(len(local)==1 and local[0]['unit_identity']['uid']==ids[ref]['uid'],'ambiguous schematic floating part')
    return ids,blank[0],len(expected)

def static(source,candidate,base,authority,report,before,after,specs,ids,operation):
    """Replayable exact saved-state witness; does not constitute a fresh native capture."""
    from transaction import binding
    src,sb,p,_=inspect_project(source);dst,db,q,_=inspect_project(candidate)
    need(src!=dst and sb.keys()==db.keys() and all(db[k]==v for k,v in sb.items()
         if k!=p.relative_to(src.parent).as_posix()) and _nonpcb(p)==_nonpcb(q),
         'protected design/library identity changed')
    need(report.get('design_files')==report.get('reopened_files')==binding(base) and not report.get('changed_on_open') and
         authority==require_current(base,report.get('native_authority')),'baseline authority stale')
    ident,blank,n=_float_scope(src);ident2,blank2,n2=_float_scope(dst);ident0,blank0,n0=_float_scope(base)
    need(ident==ident0==ident2 and blank==blank0==blank2 and n==n0==n2==authority['matched_pins'] and
         authority.get('empty_native_pins')==1 and authority.get('pcb_parts')==len(ident) and
         read(src)['parts']==read(dst)['parts'],'scope/pose/pins or authority changed')
    warnings=[x for x in report['results']['sch'] if x.get('rule')=='CHECKFLOATPIN']
    need(len(warnings)==1 and warnings[0].get('type')=='warn' and len(warnings[0].get('primitives',[]))==1,
         'missing or ambiguous original floating warning')
    w=warnings[0]['primitives'][0];need((w.get('designator'),w.get('name'))==blank[:2] and
         bool(w.get('primitiveId')) and bool(w.get('sheet')),'floating warning not bound to actual pad')
    prev=list(records(p,'PCB'));post=list(records(q,'PCB'))
    display=_rows_delta(prev,post,specs,ids,operation);guards=_guards(dst,post,prev,specs,ids)
    need(live_noncopper(p)==before and live_noncopper(q,ids)==after,'stale noncopper witness');delta(before,after)
    return {'source_binding':sb,'candidate_binding':db,'physical_pad_count':n,'float_endpoint':list(blank),
        'schematic_warning':warnings[0], 'explicit_nc':False,'unknown_design_intent_unchanged':True,
        'manufacturing_approval':False,'display_metadata':display,'verified_guard_records':guards,
        'baseline_mapping_sha256':authority['mapping_sha256'],'empty_net':{'id':ID,'body':dict(BODY)}}

def probes(path1,path2,facts,identities):
    """No alias translation: the raw probe name must be unchanged and private to one land."""
    raw=[]
    for path in (path1,path2):
        with zipfile.ZipFile(path) as z:raw.append(z.read('FlyingProbeTesting.json'))
    need(raw[0]==raw[1],'source/candidate physical probe export changed')
    p=decode(raw[0].decode('utf-8-sig'));need(p.get('lengthUnit')=='mil','probe units')
    fields=p['pins']['fields'];rows=p['pins']['rows']
    need(len(fields)==len(set(fields)) and all(len(r)==len(fields) for r in rows),'ambiguous flying-probe schema')
    grouped={};numbers=set()
    for row in rows:
        v=dict(zip(fields,row)); num=v.pop('PIN_NO');name=v['PIN_NAME']
        need(type(num) is int and num>0 and num not in numbers,'duplicate or missing probe ordinal');numbers.add(num)
        grouped.setdefault(name,[]).append(v)
    known={r+'_'+pin:net for r,part in identities.items() for pin,net in part['pins'].items()}
    need(len(known)==facts['physical_pad_count'] and set(known)==set(grouped),'ambiguous raw probe/pad identity')
    key='_'.join(facts['float_endpoint'][:2]);label=grouped[key][0]['NET_NAME']
    for name,vs in grouped.items():
        need(len(vs)==1 or (len(vs)==2 and vs[0]==vs[1] and vs[0]['PIN_TYPE']=='DIP'),'duplicate or conflicting physical probe')
        if name!=key:need(known[name] and vs[0]['NET_NAME']==known[name] and vs[0]['NET_NAME']!=label,'raw named net conflict')
    need(isinstance(label,str) and label and re.fullmatch(r'NET_[1-9][0-9]*',label)
         and label not in set(known.values()),'ambiguous floating landing label')
    return {'pin_name':key,'raw_unchanged_label':label,'raw_row_count':len(grouped[key]),
         'probe_sha256':hashlib.sha256(raw[0]).hexdigest(),'alias_assigned':False}

def begin(source,candidate,before,after,*,context,specs,ids,**kwargs):
    from empty_net_normalization import live_witness
    base=Path(context['baseline_index']); report=context['native_baseline'];auth=report['native_authority']
    need(context.get('source_binding')==report.get('design_files') and
         context.get('inherited_import_changes_verified') is None,'source binding or inherited diagnostic scope')
    facts=static(source,candidate,base,auth,report,before,after,specs,ids,kwargs['native_operation'])
    need(context.get('index_binding')==facts['source_binding'],'current stage input changed')
    facts['physical_float_probe']=probes(kwargs['pre_path'],kwargs['post_path'],facts,saved_identity(source)[0])
    return live_witness(source,candidate,facts,**kwargs)

def isolated_lands(cam,facts):
    key=facts['physical_float_probe']['pin_name']
    items=[]
    for phase in ('before','after'):
        v=cam[phase].get('unnamed_land_evidence')
        need(isinstance(v,dict) and set(v)=={key},'actual floating land inventory not covered')
        item=v[key]
        need(item.get('contacts')==[key] and set(item.get('copper_shape_sha256',{}))=={'1','2'} and
             all(isinstance(h,str) and re.fullmatch('[0-9a-f]{64}',h) for h in item['copper_shape_sha256'].values()),
             'actual floating copper land not independently isolated')
        items.append(item)
    need(items[0]==items[1],'floating copper footprint changed in actual repour')
    return items[1]
