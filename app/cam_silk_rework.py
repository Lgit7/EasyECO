"""Opt-in, read-only actual CAM *unassigned* text-section diagnostics.

The current exporter groups strokes by artwork section without per-ATTR text
identity. Native label position, nominal size and disconnected intervals cannot
establish literal glyphs or complete character strokes. Never infer ownership,
propose a move, call a native writer, or verify/adopt a changed candidate.
"""
from pathlib import Path
from itertools import groupby
from datetime import datetime
from decimal import Decimal,localcontext
import hashlib,io,json,re,zipfile
from shapely import union_all
from shapely.geometry import LineString,Polygon,box

EPS_AREA=1e-8
OPTION='actual_cam_silk_only'
REQUIRED={'Gerber_TopLayer.GTL','Gerber_BottomLayer.GBL','Gerber_TopSilkscreenLayer.GTO','Gerber_BottomSilkscreenLayer.GBO','Gerber_TopSolderMaskLayer.GTS','Gerber_BottomSolderMaskLayer.GBS','Gerber_BoardOutlineLayer.GKO','Drill_PTH_Through.DRL','FlyingProbeTesting.json'}
OPTIONAL={'Gerber_TopPasteMaskLayer.GTP','Gerber_BottomPasteMaskLayer.GBP','Gerber_DocumentLayer.GDL','Gerber_DrillDrawingLayer.GDD','Drill_PTH_Through_Via.DRL','Drill_NPTH_Through.DRL','PCB下单必读.txt'}

class GlyphAuthorityUnavailable(ValueError):
    pass

def need(ok,msg):
    if not ok:raise ValueError(msg)
def digest(raw):return hashlib.sha256(raw).hexdigest()
def sha(p):return digest(Path(p).read_bytes())
def canon(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)

def read_snapshot(path,expected):
    """One immutable byte authority for hashing, members and physical parser."""
    with Path(path).open('rb') as f:raw=f.read(64*1024*1024+1)
    need(type(expected) is str and len(raw)<=64*1024*1024 and digest(raw)==expected,'actual artifact binding differs')
    return raw

def archive(snapshot,expected=None):
    """No mutable path reopening in any underlying artwork/physical parser."""
    need(type(snapshot) is bytes,'immutable manufacturing bytes required')
    with zipfile.ZipFile(io.BytesIO(snapshot)) as z:
        names=z.namelist()
        need(len(names)==len(set(names)) and REQUIRED<=set(names)<=REQUIRED|OPTIONAL,'missing, duplicate or unmodeled manufacturing member')
        need(sum(x.file_size for x in z.infolist())<=64*1024*1024 and z.testzip() is None,'manufacturing archive size/CRC')
        result={n:z.read(n) for n in names}
    if expected is not None:
        need({n:dict(bytes=len(b),sha256=digest(b)) for n,b in result.items()}==expected,'stale manufacturing member binding')
    for name,raw in result.items():
        if name.startswith('Gerber_'):_layer(raw,name)
        if name.startswith('Drill_'):_unchanged_export_metadata(raw)
    return result

def compose(raw,parse):
    result=Polygon()
    for dark,grp in groupby(parse(raw),key=lambda r:r[0]):
        u=union_all([g for _,g in grp]);result=result.union(u) if dark else result.difference(u)
    need(result.is_valid,'invalid composed manufacturing artwork')
    return result

def _comment_tokens(text):
    """Use the audited parser's actual command framing and normalization.

    The geometry parser removes *all* whitespace from a normal `*` command,
    not just spaces between words. Keep semantic detection at that boundary;
    percent-delimited extended commands are not ordinary comments. Fold case
    conservatively so an unsupported alias cannot hide a duplicate marker.
    """
    need(text.count('%')%2==0,'unclosed Gerber extended command')
    out=[]
    for block in re.split(r'(%[^%]*%)',text):
        if block.startswith('%'):continue
        for part in block.split('*'):
            token=''.join(part.split()).casefold()
            if re.match(r'^g0*4',token):out.append(token)
    return out

def _layer(raw,name):
    """Filename and exactly one canonical actual Gerber layer marker agree."""
    expected=Path(name).stem.removeprefix('Gerber_')
    text=raw.decode('ascii');canonical='G04 Layer: '+expected+'*'
    semantic=[v for v in _comment_tokens(text) if re.match(r'^g0*4layer:',v)]
    need(semantic==['g04layer:'+expected.casefold()] and text.splitlines().count(canonical)==1,'unverified or ambiguous Gerber layer identity')
    _unchanged_export_metadata(raw)

def rectangle_gko(raw,outline):
    """Independently bind actual GKO centreline to the native rectangular edge.
    Unknown contour grammar (including internal milling) is unsupported here.
    """
    _layer(raw,'Gerber_BoardOutlineLayer.GKO')
    s=raw.decode('ascii')
    need(s.count('%FSLAX45Y45*%')==s.count('%MOMM*%')==s.count('M02*')==1 and re.search(r'M02\*\s*$',s),'unknown GKO units/terminator')
    m=list(re.finditer(r'G04 Rect Start\*(.*?)G04 Rect End\*',s,re.S))
    need(len(m)==1 and s.count('G04 Rect Start*')==s.count('G04 Rect End*')==1,'unsupported GKO contour blocks')
    residual=s[:m[0].start()]+s[m[0].end():]
    allowed=r'(?:G04 [^*]*\*|%FSLAX45Y45\*%|%MOMM\*%|%ADD\d+C,[0-9.]+\*%|G75\*|M02\*)'
    need(all(re.fullmatch(allowed,x.strip()) for x in residual.splitlines() if x.strip()),'unbound GKO command')
    lines=[x.strip() for x in m[0][1].splitlines() if x.strip()]
    need(len(lines)==6,'unsupported rectangle segment count')
    ap=re.fullmatch(r'G54D(\d+)\*',lines[0]);need(ap is not None,'missing perimeter aperture')
    diam=re.findall(r'%ADD'+ap[1]+r'C,([0-9.]+)\*%',s)
    need(len(diam)==1 and 0<float(diam[0])<=.5,'unverified perimeter stroke')
    coords=[]
    for j,x in enumerate(lines[1:]):
        t=re.fullmatch(r'G01X(-?\d+)Y(-?\d+)D0'+('2' if j==0 else '1')+r'\*',x)
        need(t is not None,'unsupported rectangle coordinate command')
        coords.append(tuple(int(a)/100000 for a in t.groups()))
    xs={a[0] for a in coords};ys={a[1] for a in coords}
    need(coords[0]==coords[-1] and len(set(coords[:-1]))==4 and len(xs)==len(ys)==2 and all((a[0]==b[0])!=(a[1]==b[1]) for a,b in zip(coords,coords[1:])),'invalid rectangular perimeter')
    actual=box(min(xs),min(ys),max(xs),max(ys))
    need(outline.geom_type=='Polygon' and not outline.interiors and outline.equals(box(*outline.bounds)) and max(abs(a-b) for a,b in zip(actual.bounds,outline.bounds))<=.00002,'native/GKO rectangle mismatch')
    return actual


def _text_strokes(raw):
    """Exact integer-grid, ordered stroke inventory; no source identity claim."""
    _layer(raw,'Gerber_TopSilkscreenLayer.GTO')
    s=raw.decode('ascii')
    lines=s.splitlines(keepends=True)
    need(s.count('%FSLAX45Y45*%')==s.count('%MOMM*%')==s.count('M02*')==1 and re.search(r'M02\*\s*$',s),'unsupported text artwork format')
    canonical=['G04 Text Start*','G04 Text End*']
    markers=[(i,line.rstrip('\r\n')) for i,line in enumerate(lines) if line.rstrip('\r\n') in canonical]
    semantic=[v for v in _comment_tokens(s) if re.match(r'^g0*4text(?:start|end)',v)]
    need(semantic==['g04textstart','g04textend'] and [q for _,q in markers]==canonical,'unique actual text block missing or ambiguous/noncanonical semantic marker')
    i,j=markers[0][0],markers[1][0]
    need(all(''.join(v.split())!='LPC*' for v in re.findall(r'%([^%]*)%',s)),'clear polarity in top silk sector unsupported')
    prefix=''.join(lines[:i]);need(len(re.findall(r'(?<![A-Z0-9])G36\*',prefix))==len(re.findall(r'(?<![A-Z0-9])G37\*',prefix)),'text sector crosses region boundary')
    tail=''.join(lines[j+1:]);commands=[x.strip() for x in tail.split('*') if x.strip() and not x.strip().startswith('G04')]
    need(commands and (commands==['M02'] or (len(commands)>=2 and re.fullmatch(r'G54D\d+',commands[0]) is not None and re.fullmatch(r'G01X-?\d+Y-?\d+D0[23]',commands[1]) is not None)),'nontext artwork must restart an explicit aperture and absolute move or flash after text section')
    body=''.join(lines[i+1:j]);tokens=[t.strip() for t in body.split('*') if t.strip()]
    need(body.rstrip().endswith('*') and tokens and (a:=re.fullmatch(r'G54D(\d+)',tokens[0])) is not None,'unsupported text aperture command')
    dims=re.findall(r'%ADD'+a[1]+r'C,([0-9]+(?:\.[0-9]+)?)\*%',s)
    need(len(dims)==1 and Decimal('.05')<=Decimal(dims[0])<=Decimal('1'),'unsupported glyph stroke aperture')
    # No duplicate aperture identifiers or overlapping aperture definitions.
    defs=re.findall(r'%ADD(\d+)[^%]+\*%',s)
    need(len(defs)==len(set(defs)),'ambiguous aperture identifiers')
    strokes=[];path=None
    for t in tokens[1:]:
        q=re.fullmatch(r'G01X(-?\d{1,9})Y(-?\d{1,9})D0([12])',t);need(q is not None,'unsupported text stroke grammar')
        xy=(int(q[1]),int(q[2]))
        if q[3]=='2':
            if path is not None:strokes.append(tuple(path))
            path=[xy]
        else:
            need(path is not None and xy!=path[-1],'missing move or zero-length actual text stroke');path.append(xy)
    if path is not None:strokes.append(tuple(path))
    need(0<len(strokes)<=4096 and all(len(x)>1 for x in strokes),'empty/oversized text stroke inventory')
    edges=[tuple(sorted((a,b))) for p in strokes for a,b in zip(p,p[1:])]
    need(len(edges)==len(set(edges)),'repeated actual text segment is unsupported')
    fixedraw=(''.join(lines[:i]+lines[j+1:])).encode('ascii')
    return tuple(strokes),Decimal(dims[0]),fixedraw

def ink_inventory(raw,parse):
    """Reconstruct *unassigned* exported text-section ink and other artwork.
    A section is not a glyph, a component, or a designator identity.
    """
    strokes,width,other_raw=_text_strokes(raw)
    text=union_all([LineString([(a[0]/100000,a[1]/100000),(b[0]/100000,b[1]/100000)]).buffer(float(width)/2,quad_segs=32)
                    for q in strokes for a,b in zip(q,q[1:])])
    other=compose(other_raw,parse);whole=compose(raw,parse)
    need(text.is_valid and not text.is_empty and whole.symmetric_difference(union_all([text,other])).area<=EPS_AREA,'text-sector reconstruction or polarity mismatch')
    return dict(strokes=strokes,width=width,text_section=text,other_artwork=other,whole=whole,raw_sha256=digest(raw))

def require_exact_trace_translation(before_raw,after_raw,delta_grid):
    """Geometry-only future building block: never proves a literal glyph/owner.
    Both complete raw ordered integer tracks and circular aperture must match.
    """
    need(type(delta_grid) in (list,tuple) and len(delta_grid)==2 and all(type(x) is int for x in delta_grid),'exact RS274X integer translation required')
    a,w,_=_text_strokes(before_raw);b,v,_=_text_strokes(after_raw);dx,dy=delta_grid
    need(w==v and tuple(tuple((x+dx,y+dy) for x,y in p) for p in a)==b,'actual ordered stroke inventory changed beyond exact translation')
    return True

def own_text(*_args,**_kwargs):
    raise GlyphAuthorityUnavailable('actual per-native-primitive literal glyph and complete stroke authority unavailable; position/interval count is not identity')
def plan_moves(*_args,**_kwargs):
    raise GlyphAuthorityUnavailable('no authorized designator movement without actual primitive/glyph authority')
def verify_geometry(*_args,**_kwargs):
    raise GlyphAuthorityUnavailable('no post-verification without actual before/after primitive/glyph authority')
def verify_bound_candidate(*_args,**_kwargs):
    raise GlyphAuthorityUnavailable('actual native per-designator differential proof and Windows transaction are not implemented')

def diagnostic(ink,mask,outline):
    need(not mask.is_empty and mask.is_valid and outline.is_valid and not outline.is_empty,'unverified actual mask/outline')
    def geometry(g):
        return dict(area_mm2=g.area,mask_overlap_mm2=g.intersection(mask).area,mask_gap_mm=None if g.is_empty else g.distance(mask),outside_outline_mm2=g.difference(outline).area)
    return dict(state='hold_unverified_glyph_authority',moves=[],ownership_verified=False,writer_enabled=False,release_authorized=False,
                text_section_unassigned=geometry(ink['text_section']),other_artwork_unassigned=geometry(ink['other_artwork']),all_artwork=geometry(ink['whole']),
                text_stroke_paths=len(ink['strokes']),text_stroke_segments=sum(len(x)-1 for x in ink['strokes']),
                exact_text_stroke_inventory_sha256=digest(canon(ink['strokes']).encode('utf-8')),text_aperture_mm=str(ink['width']),raw_top_silk_sha256=ink['raw_sha256'],
                reason='exported text section has no verified literal glyph/primitive association; no ownership or move is inferred')

def _physical(index,cam_snapshot,policy,outline):
    from skill_copper_stage import cam_capture
    need(type(cam_snapshot) is bytes,'immutable manufacturing snapshot required')
    report,copper,ground,orphan,nets=cam_capture(index,io.BytesIO(cam_snapshot),policy,outline,include_nets=True)
    need(not report['shorts'] and not report['splits'] and report['ground_root_count']==1 and all(v<=EPS_AREA for v in report['orphan_area_mm2'].values()),'actual manufacturing connectivity not clean')
    need('actual_snapshot_sha256' not in report,'unexpected physical receipt collision')
    return dict(report,actual_snapshot_sha256=digest(cam_snapshot)),copper,ground,nets

def _parse_exact(text):
    from native import unique
    def constant(v):raise ValueError('nonfinite native JSON number')
    def floating(v):
        need(len(v)<=128,'unbounded native decimal')
        x=Decimal(v);need(x.is_finite() and abs(x.adjusted())<=128,'nonfinite/unbounded native decimal');return x
    return json.loads(text,object_pairs_hook=unique,parse_float=floating,parse_constant=constant)

def _equal(a,b):
    if type(a) is not type(b):return False
    if type(a) is dict:return a.keys()==b.keys() and all(_equal(a[k],b[k]) for k in a)
    if type(a) is list:return len(a)==len(b) and all(_equal(x,y) for x,y in zip(a,b))
    return a==b

def _authorized_coordinate(x):
    # No binary floats: require decimal source strings or exact integer input.
    need(type(x) in (str,int,Decimal),'authorized anchor must retain exact native decimal')
    if type(x) is str:need(re.fullmatch(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?',x) is not None and len(x)<=128,'invalid exact anchor')
    v=Decimal(x);need(v.is_finite() and abs(v.adjusted())<=128,'unbounded anchor');return v

def verify_native_container(before,after,moves):
    """Independent typed precision guard, not authorizing a move or writer."""
    def atoms(path):
        out=[]
        for line in Path(path).read_text('utf-8-sig').splitlines():
            if not line.strip():continue
            h,b=line.split('||',1);need(b.endswith('|'),'unmodeled native record terminator')
            out.append((_parse_exact(h),_parse_exact(b[:-1])))
        return out
    old,new=atoms(before),atoms(after);need(len(old)==len(new),'native container record count changed')
    ids={r['id']:r for r in moves};need(ids and len(ids)==len(moves),'empty/duplicate designator authorization')
    seen=set();active=False;heads=0
    for (h,a),(j,b) in zip(old,new):
        need(_equal(h,j),'native record header changed')
        if h.get('type')=='DOCHEAD':
            active=a.get('docType')=='PCB';heads+=int(active)
        key=h.get('id')
        if active and h.get('type')=='ATTR' and key in ids:
            r=ids[key];need(key not in seen and a.get('key')=='Designator' and a.get('value')==r['ref'] and a.get('layerId')==3 and a.get('valueVisible') is True and not a.get('keyVisible') and not a.get('locked'),'unverified native target identity')
            oldxy=r['old_xy_mil'];delta=r['delta_mil']
            need(len(oldxy)==len(delta)==2 and all(type(v) is int for v in delta),'unverified translation coordinates')
            need(type(a) is type(b) is dict and a.keys()==b.keys(),'native designator fields changed')
            need(all(_equal(v,b[k]) for k,v in a.items() if k not in ('x','y')),'nontranslation native designator mutation')
            with localcontext() as c:
                c.prec=512
                for k,z,dd in zip(('x','y'),oldxy,delta):
                    need(type(a[k]) in (int,Decimal) and type(b[k]) in (int,Decimal) and Decimal(a[k])==_authorized_coordinate(z) and Decimal(a[k])+dd==Decimal(b[k]),'exact native coordinate mismatch')
            seen.add(key)
        else:need(_equal(a,b),'protected native container atom changed')
    need(heads==1 and seen==set(ids),'main PCB move identities missing')
    return dict(original_records=len(old),only_designator_translation=True,ownership_verified=False,writer_enabled=False,release_authorized=False)

def _unchanged_export_metadata(raw):
    """Normalize only a unique exact exporter comment with a valid date."""
    text=raw.decode('ascii');lines=text.splitlines(keepends=True);out=[];seen=0
    all_comments=re.findall(r'G\s*0*4\s*EasyEDA\s+Pro[^*]*\*',text,re.I)
    if all_comments:need(len(all_comments)==1 and any(x.rstrip('\r\n')==all_comments[0] for x in lines),'noncanonical/ambiguous exporter date comment')
    for line in lines:
        v=line.rstrip('\r\n');end=line[len(v):]
        if re.match(r'^\s*(?:G\s*0*4\s*EasyEDA\s+Pro|;\s*EasyEDA\s+Pro)',v,re.I):
            m=re.fullmatch(r'(G04 EasyEDA Pro v[0-9]+(?:\.[0-9]+)*, |;EasyEDA Pro Client v[0-9]+(?:\.[0-9]+)*, )(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(\*?)',v)
            need(m is not None and (m[1].startswith('G04')==(m[3]=='*')),'unsupported exporter date comment')
            datetime.strptime(m[2],'%Y-%m-%d %H:%M:%S')
            seen+=1;need(seen==1,'ambiguous exporter date comment')
            v=m[1]+'<TIME>'+m[3]
        out.append(v+end)
    return ''.join(out)

def verify_protected_artwork(old,new,parse=None):
    """Old/new exact protected byte commands except validated date comment.
    Geometrical union equality alone can hide duplicate/deleted raw commands.
    """
    need(set(old)==set(new),'manufacturing member inventory changed')
    for n,raw in old.items():
        need(n in REQUIRED|OPTIONAL,'unmodeled manufacturing member')
        if n.startswith('Gerber_'):
            _layer(raw,n);_layer(new[n],n)
            if n=='Gerber_TopSilkscreenLayer.GTO':continue
            need(_unchanged_export_metadata(raw)==_unchanged_export_metadata(new[n]),'protected actual artwork commands changed')
        elif n.startswith('Drill_'):
            need(_unchanged_export_metadata(raw)==_unchanged_export_metadata(new[n]),'actual hole commands changed')
        else:need(raw==new[n],'protected probe/ancillary members changed')
    return True


def plan_from_prior(index,context):
    """Read only an already recorded, actually native copper export. No new
    native request, copy, or write; this is the optional standard finish entry.
    """
    from pcb_review import inspect_project
    from native_authority import saved_identity
    from transaction import binding
    from skill_copper_stage import region_model,cam_parser
    from output_paths import plain
    policy=context.get('policy',{});auth=context.get('authorization',{})
    need(policy.get(OPTION) is True and auth.get('operate_copies') is True and auth.get('native_offline') is True and auth.get('publish') is False,'explicit local read-only plan scope required')
    idx,files,board,_=inspect_project(index)
    need(context.get('index_binding')==files,'stale finish input')
    source=Path(context['source_index']).resolve(strict=True);source_binding=context['source_binding']
    need(binding(source)==source_binding and saved_identity(source)[0]==saved_identity(idx)[0],'source/pin/footprint binding changed')
    prevs=context.get('previous');need(isinstance(prevs,list) and prevs and prevs[-1].get('stage')=='copper','no preceding native copper receipt')
    prev=prevs[-1];need(prev.get('status') in ('passed','needs_review'),'preceding copper capture not accepted for diagnostic')
    e=prev.get('evidence',{});entry=e.get('post_gerber',{})
    p=Path(entry.get('path',''));cam=p.resolve(strict=True)
    need(cam.name=='after-copper.zip' and p==cam,'unverified capture path')
    # Ordinary finish and copper are sibling stage directories. Verify the
    # exact immutable stage report and its saved artifact receipt, not arbitrary
    # user-supplied JSON or an external CAM file.
    stage=Path(context['stage_dir']).resolve(strict=True)
    need(cam.parent.parent==stage.parent and stage!=cam.parent,'capture outside preceding stage')
    prior_index=Path(prev.get('candidate','')).resolve(strict=True)
    need(prior_index.is_relative_to(cam.parent) and binding(prior_index)==files,'preceding saved candidate changed')
    need(isinstance(entry.get('files'),dict) and bool(entry['files']),'missing manufacturing member receipt')
    for q in (cam,cam.parent,cam.parent/'stage-result.json'):plain(q,q.is_dir())
    report=cam.parent/'stage-result.json'
    report_raw=read_snapshot(report,prev.get('report_sha256'))
    need(_equal(_parse_exact(report_raw),_parse_exact(canon({k:v for k,v in prev.items() if k!='report_sha256'}))),'preceding copper stage report changed')
    need(prev.get('output_binding')==files==e.get('candidate_binding') and prev.get('artifacts',{}).get(cam.name)==entry.get('sha256'),'preceding CAD/CAM artifact binding differs')
    d=e.get('post_drc',{});rats=e.get('post_ratlines',{})
    need(e.get('native_operation',{}).get('saved') is True and d.get('state')=='passed' and d.get('failedItems')==d.get('totalCount')==0 and d.get('violations')==[] and
         rats.get('total')==0 and rats.get('items')==[] and rats.get('hasMore') is False and isinstance(e.get('post_native_netlist'),str) and re.fullmatch(r'[0-9a-f]{64}',e['post_native_netlist']),'preceding native DRC/flyline authority unavailable')
    snapshot=read_snapshot(cam,entry.get('sha256'))
    proof=dict(design_files=files,pcb_sha256=sha(board),gerber_sha256=digest(snapshot))
    arch=archive(snapshot,entry.get('files'))
    model,outline=region_model(board);need(set(model['copper_layers'])=={1,2} and not model.get('milled_cutouts'),'unsupported board contour/layer scope')
    outline=rectangle_gko(arch['Gerber_BoardOutlineLayer.GKO'],outline)
    phys,_,_,_=_physical(idx,snapshot,policy,outline)
    need(phys.get('actual_snapshot_sha256')==proof['gerber_sha256'],'actual physical CAM snapshot differs')
    parser,parser_hash=cam_parser()
    ink=ink_inventory(arch['Gerber_TopSilkscreenLayer.GTO'],parser.parse)
    mask=compose(arch['Gerber_TopSolderMaskLayer.GTS'],parser.parse)
    result=diagnostic(ink,mask,outline)
    need(binding(idx)==files and binding(source)==source_binding and sha(board)==proof['pcb_sha256'] and sha(cam)==proof['gerber_sha256'] and sha(report)==prev['report_sha256'],'input changed during read-only diagnostic')
    return dict(scope='read-only actual CAM unassigned text/other artwork diagnostic; no literal text or primitive attribution or candidate movement',
                source_binding=source_binding,actual_capture=proof,prior_report_sha256=prev['report_sha256'],actual_cam_parser_sha256=parser_hash,
                actual_contact_graph=phys,plan=result,ownership_verified=False,writer_enabled=False,release_authorized=False)
