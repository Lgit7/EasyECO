"""Read-only EasyEDA Pro geometry triage. Python 3.10+. Coordinates are native units."""
import argparse
import collections as c
import hashlib
import json
import math
import re
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(data, kind):
    rows, uid, active = {}, None, False
    for line in data.decode('utf-8-sig').splitlines():
        if not line.strip():
            continue
        head, raw = line.split('||', 1)
        h = json.loads(head)
        typ = h['type']
        if typ == 'DOCHEAD':
            doc = json.loads(raw.removesuffix('|'))
            active = doc['docType'] == kind
            if active:
                if uid:
                    raise ValueError('Multiple target documents in one file')
                uid = doc['uuid']
        elif active:
            if raw == '|':
                rows.pop((typ,h['id']),None)
                continue
            val = json.loads(raw.removesuffix('|'))
            key = (typ, h['id'])
            if key in rows or not isinstance(val, dict):
                raise ValueError(f'Unsupported record {key}')
            rows[key] = val
    if not uid or not rows:
        raise ValueError(f'No readable {kind}')
    return uid, rows


def objects(rows, kind):
    return {i: v for (k, i), v in rows.items() if k == kind}


def attrs(rows, name):
    return {a['parentId']: str(a['value']) for a in objects(rows,'ATTR').values()
            if a.get('key') == name and a.get('value') is not None}


def ends(v):
    return [(v[t+'X'], v[t+'Y']) for t in ('start','end')]


def bounds(points):
    x,y = zip(*points)
    return min(x), min(y), max(x), max(y)


def inside(p, b):
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def review(rows, grid=5):
    names = attrs(rows,'Designator')
    nets = attrs(rows,'NET')
    parts = {names[i]:(v['x'],v['y']) for i,v in objects(rows,'COMPONENT').items() if i in names}
    frames = {}
    for i,r in objects(rows,'RECT').items():
        b = bounds([(r['dotX1'],r['dotY1']), (r['dotX2'],r['dotY2'])])
        if b[2]-b[0] >= 16*grid and b[3]-b[1] >= 12*grid:
            frames[i] = b
    flags, wires, points = [], c.defaultdict(list), set(parts.values())
    def flag(test, **kw):
        flags.append(dict(test=test, **kw))
    total = 0
    for i,v in objects(rows,'LINE').items():
        if not v.get('lineGroup'):
            continue
        p,q = ends(v)
        total += math.dist(p,q)
        points.update((p,q))
        wires[v['lineGroup']].append((p,q))
    for i,segs in wires.items():
        # Only trace simple paths. A branched net has no single detour ratio.
        adj = c.defaultdict(list)
        for p,q in segs:
            adj[p].append(q)
            adj[q].append(p)
        tips = [p for p in adj if len(adj[p]) == 1]
        if len(tips)!=2 or max(map(len,adj.values()))>2:
            continue
        seen, stack = set(), [tips[0]]
        while stack:
            p = stack.pop()
            if p not in seen:
                seen.add(p)
                stack.extend(adj[p])
        if len(seen)!=len(adj):
            continue
        length = sum(math.dist(p,q) for p,q in segs)
        direct = sum(abs(x-y) for x,y in zip(*tips))
        if length > max(1.5*direct, direct+6*grid):
            flag('detour',group=i,net=nets.get(i),ends=tips,length=length,direct=direct)
    off = sorted(p for p in points if any(abs(x/grid-round(x/grid))>1e-6 for x in p))
    boxes = {}
    for i,b in frames.items():
        local = [p for p in points if inside(p,b)]
        if not local:
            continue
        x,y,X,Y = bounds(local)
        w,h = b[2]-b[0], b[3]-b[1]
        dx,dy = (x+X-b[0]-b[2])/2, (y+Y-b[1]-b[3])/2
        boxes[i] = dict(frame=b,margins_LBRT=[x-b[0],y-b[1],b[2]-X,b[3]-Y],
                        center_offset=[dx,dy],span_ratio=[round((X-x)/w,3),round((Y-y)/h,3)])
        if abs(dx)>.13*w or abs(dy)>.16*h:
            flag('center',frame=i,offset=[dx,dy])
        for j in boxes:
            if i==j:
                continue
            a = frames[j]
            for axis in (0,1):
                other = 1-axis
                if min(a[other+2],b[other+2])>max(a[other],b[other]):
                    continue
                ds = [abs(a[t]-b[t]) for t in (axis,axis+2)]
                if min(ds)<=grid and max(ds)>grid and max(ds)<.45*max(w,h):
                    flag('edges',frames=[i,j],axis='xy'[axis],delta=ds)
    anchors = {r:p for r,p in parts.items() if re.match(r'(U|J|IC|Q|CN|P)\d',r)}
    groups = c.defaultdict(list)
    for r,p in parts.items():
        if not re.match(r'[RCL]\d',r):
            continue
        near = [k for k,b in frames.items() if inside(p,b)]
        pool = {k:q for k,q in anchors.items() if not near or any(inside(q,frames[t]) for t in near)}
        if pool:
            d,k = min((math.dist(p,q),k) for k,q in pool.items())
            if d>34*grid:
                flag('far_passive',ref=r,nearest=k,distance=round(d,1))
        elif not any(q!=p and math.dist(p,q)<20*grid for q in parts.values()):
            flag('isolated',ref=r)
        for axis in (0,1):
            groups[tuple(near),r[0],axis,p[axis]].append((p[1-axis],r))
    arrays = []
    for (_,_,axis,pos),g in groups.items():
        if len(g)>=3:
            g.sort()
            pitch = [b[0]-a[0] for a,b in zip(g,g[1:])]
            arrays.append(dict(axis='xy'[axis],pos=pos,refs=[r for _,r in g],pitch=pitch))
    # Conservative proxy, not actual font outlines. Only compare positioned visible attributes.
    labels = []
    for i,a in objects(rows,'ATTR').items():
        if not a.get('valueVisible') or a.get('x') is None or a.get('y') is None or a.get('rotation'):
            continue
        x,y = a['x'],a['y']
        s = str(a.get('value') or '')
        h = a.get('fontSize') or 10
        if not isinstance(h,(float,int)):
            h = 10
        w = sum(.53 if ord(t)<128 else 1 for t in s)*h
        align = a.get('align') or 'LEFT_BOTTOM'
        x -= w if 'RIGHT' in align else w/2 if 'CENTER' in align else 0
        y -= h if 'TOP' in align else h/2 if 'MIDDLE' in align else 0
        for j,t,l,b,r,u in labels:
            if min(x+w,r)-max(x,l)>1 and min(y+h,u)-max(y,b)>1:
                flag('text_proxy',ids=[i,j],labels=[s,t],xy=[x,y])
        labels.append((i,s,x,y,x+w,y+h))
    return dict(wire_length=round(total,3),frames=boxes,off_grid=off,arrays=arrays,
                candidates=flags,scope='Geometry only. Verify actual glyphs, pins, NC, circuit ownership and ERC in editor.')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path)
    cli.add_argument('--grid',type=float,default=5)
    args = cli.parse_args()
    if not math.isfinite(args.grid) or args.grid<=0:
        cli.error('positive finite grid required')
    files = sorted(args.source.rglob('*.esch2')) if args.source.is_dir() else [args.source]
    if not files:
        cli.error('no .esch2')
    for p in files:
        data = p.read_bytes()
        uid,rows = read(data,'SCH_PAGE')
        print(json.dumps(dict(path=str(p),uuid=uid,sha256=sha(data),**review(rows,args.grid))))
