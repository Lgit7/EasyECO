"""Read-only EasyEDA Pro preflight. Coordinates in mm. Candidates require review."""
import argparse, hashlib, json, math, re, zipfile
from collections import defaultdict
from pathlib import Path
from shapely import affinity
from shapely.geometry import Point, LineString, box
from shapely.strtree import STRtree

def records(path):
    docs = {}
    for raw in path.read_text('utf-8-sig').splitlines():
        if '||' not in raw:
            continue
        head, text = raw.split('||', 1)
        h = json.loads(head)
        typ = h['type']
        text = text.rstrip('|')
        if typ == 'DOCHEAD':
            b = json.loads(text)
            rows = docs.setdefault((b['docType'], b['uuid']), {})
        elif typ in ('COMPONENT','ATTR','META','PAD_NET','PAD','VIA','LINE','ARC','POUR','FILL','POURED'):
            key = typ, h.get('id')
            if text:
                rows[key] = json.loads(text)
            else:
                rows.pop(key, None)
    return docs

def track(b, kind):
    a,c = [(b[k+'X']*.0254,b[k+'Y']*.0254) for k in ('start','end')]
    pts = [a,c]
    if kind == 'ARC':
        theta = math.radians(b['angle'])
        if abs(math.sin(theta/2)) < 1e-10:
            raise ValueError('unsupported arc sweep')
        t = .5/math.tan(theta/2)
        x = (a[0]+c[0])/2-(c[1]-a[1])*t
        y = (a[1]+c[1])/2+(c[0]-a[0])*t
        r = math.dist(a,(x,y))
        phi = math.atan2(a[1]-y,a[0]-x)
        count = max(8, math.ceil(abs(theta)*math.sqrt(r/.008)))
        pts = [(x+r*math.cos(phi+theta*j/count),y+r*math.sin(phi+theta*j/count)) for j in range(count+1)]
    return LineString(pts).buffer(b['width']*.0127)

def board(path):
    docs = records(path)
    boards = [d for (kind,_),d in docs.items() if kind=='PCB']
    if len(boards)!=1:
        raise ValueError('require one PCB per file')
    rows = boards[0]
    props, nets = defaultdict(dict), defaultdict(dict)
    parts, tracks, vias, errors = {}, [], [], []
    for (kind,i),b in rows.items():
        if kind=='COMPONENT':
            parts[i]=b
            props[i].update(b.get('attrs') or {})
    for (kind,i),b in rows.items():
        if kind=='ATTR':
            props[b.get('parentId')][b['key']]=b.get('value')
        if kind=='PAD_NET':
            _,owner,pin,pad=json.loads(i)[:4]
            nets[owner][pad]=b.get('padNet') or ''
        if kind in ('LINE','ARC') and b.get('layerId') in (1,2):
            tracks.append((b['layerId'], b.get('netName',''),i,track(b,kind)))
        if kind=='VIA':
            vias.append((b.get('netName',''), Point(b['centerX']*.0254,b['centerY']*.0254)))
    tree=STRtree([t[-1] for t in tracks])
    capacitors=defaultdict(list)
    for i,b in parts.items():
        if b['layerId']==1 and re.fullmatch(r'C[0-9]+',props[i].get('Designator') or '',re.I):
            for net in nets[i].values():
                if net and net.upper() not in ('GND','AGND','DGND','VSS','PGND'):
                    capacitors[net].append((props[i]['Designator'],b['x']*.0254,b['y']*.0254))
    fuse_gaps=[]
    gaps, clocks, two, materials = [], [], 0, []
    for i,b in parts.items():
        a=props[i]
        dev=docs.get(('DEVICE',a.get('Device')),{}).get(('META','META'),{}).get('attributes',{})
        a={**dev,**a}
        ref=a.get('Designator') or i
        fp=docs.get(('FOOTPRINT',a.get('Footprint')), {})
        title=fp.get(('META','META'),{}).get('title','')
        pads=[(j,p) for (t,j),p in fp.items() if t=='PAD']
        if not pads:
            errors.append([ref,'no footprint pads'])
            continue
        if re.fullmatch(r'(F|FU|PF|D|TVS)\d+',ref,re.I):
            materials.append([ref,title,a.get('Manufacturer Part'),a.get('Supplier Part'),a.get('Manufacturer')])
        if b['layerId']!=1:
            errors.append([ref,'not top side'])
            continue
        x,y=b['x']*.0254,b['y']*.0254
        if re.fullmatch(r'(Y|X|XTAL|OSC)\d+',ref,re.I):
            names=set(nets[i].values())
            roi=box(x-3,y-2.5,x+3,y+2.5)
            loads=[c for name in names for c in capacitors[name] if math.hypot(c[1]-x,c[2]-y)<=6]
            for _,cx,cy in loads:
                roi=roi.union(box(cx-1.25,cy-1,cx+1.25,cy+1))
            crossing=sorted({tracks[j][1] for j in tree.query(roi,predicate='intersects')
                             if tracks[j][0]==2 and tracks[j][1] not in names and tracks[j][1]})
            clocks.append(dict(ref=ref,footprint=title,xy=[round(x,3),round(y,3)],nets=sorted(names),
                load_refs=sorted(set(c[0] for c in loads)),bottom_other=crossing,ground_vias_5mm=sum(n.upper() in ('GND','VSS','DGND','AGND') and
                Point(x,y).distance(pt)<=5 for n,pt in vias)))
        if len(pads)!=2:
            continue
        shapes=[]
        for j,p in pads:
            d=p.get('defaultPad') or {}
            if d.get('padType') not in ('RECT','ELLIPSE') or not d.get('width') or not d.get('height'):
                break
            w,h=d['width']*.0127,d['height']*.0127
            g=box(-w,-h,w,h) if d['padType']=='RECT' else affinity.scale(Point(0,0).buffer(1),w,h)
            g=affinity.translate(affinity.rotate(g,p.get('padAngle') or 0),p['centerX']*.0254,p['centerY']*.0254)
            shapes.append(affinity.translate(affinity.rotate(g,b['angle'],origin=(0,0)),x,y))
        if len(shapes)!=2 or any(j not in nets[i] for j,_ in pads):
            errors.append([ref,'unsupported pad or missing mapping'])
            continue
        if re.fullmatch(r'(F|FU|PF)\d+',ref,re.I):
            fuse_gaps.append(dict(ref=ref,mpn=a.get('Manufacturer Part'),inner_mm=round(shapes[0].distance(shapes[1]),5)))
        two+=1
        joined=shapes[0].union(shapes[1])
        gap=joined.convex_hull.difference(joined)
        for ix in tree.query(gap,predicate='intersects'):
            layer,net,k,g=tracks[ix]
            if layer!=1 or net in nets[i].values() and net:
                continue
            if gap.intersection(g).area>1e-6:
                gaps.append(dict(ref=ref,net=net,track=k,xy=[round(x,3),round(y,3)]))
    return dict(file=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),parts=len(parts),
                fuses=fuse_gaps,top_pairs=two,other_net_in_gap=gaps,clock_candidates=clocks,parts_to_verify=materials,
                skipped=errors,regions={k:sum(t==k for t,_ in rows) for k in ('FILL','POUR','POURED')})

def artwork(text):
    """EasyEDA positive-polarity 4.5 mm Gerber subset. Reject unsupported geometry."""
    from shapely.geometry import Polygon
    if '%FSLAX45Y45*%' not in text or '%MOMM*%' not in text or re.search(r'%(LPC|SR|LM|LR|LS|IPNEG)',text):
        raise ValueError('unsupported Gerber format, polarity or transformation')
    apertures={i:(t,list(map(float,v.split('X')))) for i,t,v in re.findall(r'%ADD(\d+)([a-zA-Z]+),(.*?)\*%',text)}
    region=None
    last=None
    tool=None
    for raw in text.splitlines():
        line=raw.strip()
        if not line or line.startswith(('G04','%')) or line in ('G75*','M02*'):
            continue
        if line=='G36*':
            region=[]
            continue
        if line=='G37*':
            if not region:
                raise ValueError('empty region')
            yield Polygon(region).buffer(0)
            region=None
            continue
        m=re.fullmatch(r'(?:G54)?D(\d+)\*',line)
        if m:
            tool=apertures[m[1]]
            continue
        m=re.fullmatch(r'(G0[123])?X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([123])\*',line)
        if not m:
            raise ValueError('unrecognized Gerber command '+line[:60])
        mode,x,y,i,j,k=m.groups()
        x,y=int(x)/1e5,int(y)/1e5
        if k=='3':
            t,d=tool
            if t=='C' and len(d)==1:
                yield Point(x,y).buffer(d[0]/2)
            elif t=='RoundRect' and len(d)==5:
                a,b=abs(d[1]),abs(d[2])
                yield box(x-a,y-b,x+a,y+b).buffer(d[0]/2)
            elif t in ('R','O') and len(d)==2:
                yield box(x-d[0]/2,y-d[1]/2,x+d[0]/2,y+d[1]/2)
            else:
                raise ValueError('unknown flash '+t)
        elif k=='1':
            pts=[last,(x,y)]
            if i:
                a,b=last[0]+int(i)/1e5,last[1]+int(j)/1e5
                ang=math.atan2(last[1]-b,last[0]-a)
                radius=math.dist(last,(a,b))
                sign=-1 if mode=='G02' else 1
                sweep=((math.atan2(y-b,x-a)-ang)*sign)%(2*math.pi) or 2*math.pi
                pts=[(a+radius*math.cos(ang+sign*sweep*u/96),b+radius*math.sin(ang+sign*sweep*u/96)) for u in range(97)]
            if region is None:
                if tool[0]!='C':
                    raise ValueError('non-circular stroke')
                yield LineString(pts).buffer(tool[1][0]/2)
            else:
                region.extend(pts[1:])
        elif region is not None:
            if region:
                raise ValueError('multi-contour region')
            region.append((x,y))
        last=x,y
    if region is not None:
        raise ValueError('unterminated region')

def gerber(path):
    with zipfile.ZipFile(path) as z:
        mask,silk=[list(artwork(z.read(n).decode())) for n in ('Gerber_TopSolderMaskLayer.GTS','Gerber_TopSilkscreenLayer.GTO')]
    if not mask or not silk:
        raise ValueError('missing mask or silk features')
    tree=STRtree(silk)
    hits=[(round(m.centroid.x,3),round(m.centroid.y,3)) for m in mask if len(tree.query(m,predicate='intersects'))]
    return dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),openings=len(mask),overlap_xy=hits)

def run(pcb,cam=None,lengths=None):
    r=board(pcb)
    flags=[]
    for fuse in r['fuses']:
        size=(lengths or {}).get(fuse['mpn'])
        if size is None:
            flags.append('fuse_length_not_checked')
        elif not math.isfinite(size) or size<=0:
            raise ValueError('invalid nominal fuse length')
        else:
            fuse['nominal_mm']=size
            if size<=fuse['inner_mm']:
                flags.append('fuse_too_short')
    if not r['parts']:
        flags.append('empty_board')
    if r['other_net_in_gap']:
        flags.append('pad_gap')
    if r['skipped']:
        flags.append('incomplete_geometry')
    if any(c['bottom_other'] for c in r['clock_candidates']):
        flags.append('clock_window')
    if any(not all(x[2:]) for x in r['parts_to_verify']):
        flags.append('missing_material_fields')
    if cam:
        r['gerber']=gerber(cam)
        if r['gerber']['overlap_xy']:
            flags.append('silk_mask')
    else:
        flags.append('gerber_not_checked')
    r['review']=flags
    return r

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('pcb',type=Path)
    cli.add_argument('--gerber',type=Path)
    cli.add_argument('--fuse-lengths',type=Path,help='JSON mapping exact MPN to nominal body length in mm')
    args=cli.parse_args()
    result=run(args.pcb,args.gerber,json.loads(args.fuse_lengths.read_text('utf-8-sig')) if args.fuse_lengths else None)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(2 if result['review'] else 0)
