"""Rebuild pad/via contact candidates from native footprint geometries (mm), independent
of both the contact ledger and target-index counters. Exact pin coordinates are checked
against a reopened native API readback, including bottom-side transforms.
"""
import json,math
from collections import Counter,defaultdict
from shapely import STRtree,affinity
from shapely.geometry import Point, box,LineString
from board_preflight import track
from composition import loop
from teardrop_cam import need
S=.0254

def footprints(p):
    lib=defaultdict(dict);doc=None
    for s in p.read_text('utf-8-sig').splitlines():
        if '||' not in s:continue
        h,v=s.split('||',1);h=json.loads(h);k=h['type'];v=v.rstrip('|')
        if k=='DOCHEAD':
            d=json.loads(v);doc=d['uuid'] if d['docType']=='FOOTPRINT' else None
        elif doc and k=='PAD':
            if v and v!='null':lib[doc][h['id']]=json.loads(v)
            else:lib[doc].pop(h['id'],None)
    return lib

def padgeom(p):
    s=p['defaultPad'];t=s['padType'];x,y=p['centerX']*S,p['centerY']*S
    if t=='POLYGON':g=loop(s['path'],S)
    else:
        w,h=s['width']*S,s['height']*S;need(w>0 and h>0,'empty pad')
        if t=='ELLIPSE':g=affinity.scale(Point(0,0).buffer(1,quad_segs=32),w/2,h/2,origin=(0,0))
        elif t=='RECT' and not s.get('radius'):g=box(-w/2,-h/2,w/2,h/2)
        elif t=='OVAL':
            dx=max(0,w-h)/2;dy=max(0,h-w)/2
            g=Point(0,0).buffer(w/2,quad_segs=32) if abs(w-h)<1e-9 else LineString([(-dx,-dy),(dx,dy)]).buffer(min(w,h)/2,quad_segs=32)
        else:raise ValueError('unsupported native pad geometry '+t)
        g=affinity.translate(affinity.rotate(g,p.get('padAngle',0),origin=(0,0)),x,y)
    need(g is not None and g.is_valid and g.area>0,'invalid footprint pad')
    return g,Point(x,y)

def transform(g,c):
    if c['layerId']==2:g=affinity.scale(g,1,-1,origin=(0,0))
    return affinity.translate(affinity.rotate(g,c.get('angle') or 0,origin=(0,0)),c['x']*S,c['y']*S)

def contact(c,k,i,t,p):
    # Source emits endpoint coordinates rounded to 4 decimals (mm); match via a nearest
    # endpoint token, not 4-decimal coincidental equality for boardwide positions.
    return k,i,t,tuple(p)

def compare_contacts(path,board,targets,api,ledger,ly):
    lib=footprints(path);table={x['id']:x for x in targets};actual={(x['ref'],str(p['pin'])):p for x in api for p in x['pads']}
    net={}
    for k,d in board['PAD_NET'].items():
        _,o,pin,j=json.loads(k)[:4];net[o,j]=d.get('padNet') or ''
    attrs={i:dict(b.get('attrs') or {}) for i,b in board['COMPONENT'].items()}
    for d in board['ATTR'].values():
        if d.get('parentId') in attrs:attrs[d['parentId']][d['key']]=d.get('value')
    objects=[];err=0.;count=0
    for i,c in board['COMPONENT'].items():
        a=attrs[i];f=lib.get(a.get('Footprint'))
        need(f,'unresolved package: '+str(a.get('Designator',i)))
        for j,p in f.items():
            oid=i+j;ref,pin=a['Designator'],str(p['num']);entry=actual[ref,pin];n=net[i,j];k='PTH' if p.get('hole') else 'SMD'
            g,ctr=padgeom(p);g=transform(g,c);ctr=transform(ctr,c)
            xy=tuple(ctr.coords[0]);e=math.dist(xy,[entry['x']*S,entry['y']*S]);need(e<=.002,'native pad coordinate frame/mirror mismatch '+ref+'.'+pin);err=max(e,err)
            need(oid in table and (table[oid]['ref'],str(table[oid]['pin']),table[oid]['net'])==(ref,pin,n),'footprint/target-index identity')
            objects.append((oid,k,n,ly if k=='PTH' else {c['layerId']},g,xy));count+=1
    for i,v in board['VIA'].items():
        # This narrow revision gate supports through vias only.
        need(v.get('viaType','NORMAL')=='NORMAL' and not v.get('unusedInnerLayers') and not v.get('startLayer') and not v.get('endLayer'),'blind/buried via requires a stack-specific adapter')
        xy=(v['centerX']*S,v['centerY']*S);objects.append((i,'via',v['netName'],ly,Point(*xy).buffer(v['viaDiameter']*S/2,quad_segs=48),xy))
    tr=STRtree([d[4] for d in objects]);expected=Counter()
    for typ in ('LINE','ARC'):
        for i,b in board[typ].items():
            netname,l=b.get('netName'),b.get('layerId');ends=[(b[t+'X']*S,b[t+'Y']*S) for t in ('start','end')] if l in ly else []
            if not netname or not ends or math.dist(*ends)<.0001:continue
            geom=track(b,typ);pts=[Point(q) for q in ends]
            for z in tr.query(geom.buffer(.002)):
                oid,k,n,ls,g,ctr=objects[z]
                if l not in ls or netname!=n:continue
                ds=[q.distance(g) for q in pts];im=[j for j in range(2) if ds[j]<.002]
                if im:
                    for j in im:
                        cl='via-edge' if k=='via' and math.dist(ends[j],ctr)>=.005 else k
                        expected[contact(None,cl,i,oid,ends[j])]+=1
                elif geom.intersects(g):
                    pt=ctr if k=='via' else ends[ds.index(min(ds))]
                    expected[contact(None,k+'-edge',i,oid,pt)]+=1
    actualcounts=Counter(contact(None,x['kind'],x['line'],x['target'],x['end_mm']) for x in ledger if x['kind']!='width')
    # Pair by immutable target/track/class, then by endpoint to 0.00008 mm;
    # published ledger rounds individual coordinates to 0.0001 mm (max 0.000071 mm radial).
    # Do not round twice at bucket boundaries or collapse two physically distinct endpoints.
    rem=defaultdict(list);extra=Counter()
    for key,n in expected.items():rem[key[:3]].extend([key[3]]*n)
    for key,n in actualcounts.items():
        group=rem[key[:3]]
        for _ in range(n):
            if group:
                ix=min(range(len(group)),key=lambda i:math.dist(key[3],group[i]))
                if math.dist(group[ix],key[3])<=.00008:group.pop(ix);continue
            extra[key]+=1
    missing=Counter(k+(p,) for k,value in rem.items() for p in value)
    need(not missing and not extra,'native contact geometry vs ledger: missing='+str(list(missing.items())[:3])+' extra='+str(list(extra.items())[:3]))
    return {'authoritative_pads':count,'max_native_pad_center_error_mm':err,'native_nonwidth_contacts':sum(expected.values())}
