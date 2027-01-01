"""Conservative physical envelopes for independently verified zero-pin mechanical locators.

No electrical pads, net edges, copper or manufacturing acceptance are generated.
The source-identity helper alone establishes the native hole atom.
"""
import math
MM=.0254

def number(x):return type(x) in (int,float) and math.isfinite(x)
def point(p):return isinstance(p,(list,tuple)) and len(p)==2 and all(number(x) for x in p)

def envelopes(index,parts,vis,libs,rows):
    missing={r for r,p in parts.items() if not p['pins']}
    if not missing:return {}
    from mechanical_locator import locators
    proofs=locators(index)
    if set(proofs)!=missing:raise ValueError('unbound zero-pin physical component')
    from copper_generation_margin import _native_safe_bound
    safe_mm=float(_native_safe_bound(rows)[0])
    out={}
    for r,p in proofs.items():
        if (p.get('ref')!=r or p.get('locked') is not True or p.get('footprint')!=vis['footprint_bindings'][r]
            or not point(p.get('center_mil')) or not point(p.get('local_center_mil'))
            or not number(p.get('diameter_mil')) or p['diameter_mil']<=0):
            raise ValueError('unverified or unlocked mechanical locator '+r)
        fp=p['footprint'];lc=p['local_center_mil'];actual=p['center_mil'];hole=p['diameter_mil']/2
        if libs[fp] or vis.get('native_device_bound_errors',{}).get(fp) or vis.get('native_device_bounds',{}).get(fp):
            raise ValueError('ambiguous mechanical locator physical envelope '+r)
        # The exact round hole is independently bound to the native FILL.
        # All remaining admitted circular strokes and straight-line silk stay
        # inside the computed conservative radial body envelope (including stroke).
        radius=hole;hole_count=0
        for g in vis['footprints'][fp]:
            w=g.get('width');paths=g.get('paths')
            if not number(w) or w<0 or not isinstance(paths,list) or not paths:raise ValueError('unknown locator graphic '+r)
            if g.get('category')=='hole':
                if (g.get('source_type')!='FILL' or g.get('id')!=p['atom_id'] or g.get('layer')!=12 or g.get('mode')!='solid'
                    or g.get('net')!='' or w!=0 or len(paths)!=1 or len(paths[0])!=1 or len(paths[0][0])!=4
                    or paths[0][0][0]!='CIRCLE' or list(paths[0][0][1:3])!=list(lc) or paths[0][0][3]!=hole):
                    raise ValueError('locator hole visual/native identity changed '+r)
                hole_count+=1
                continue
            if g.get('category') not in ('body','silk') or g.get('mode')!='stroke' or g.get('layer') not in (3,4):
                raise ValueError('unverified locator body graphic '+r)
            for path in paths:
                if (len(path)==1 and len(path[0])==4 and path[0][0]=='CIRCLE'
                    and all(number(x) for x in path[0][1:]) and path[0][3]>0):
                    radius=max(radius,math.dist(path[0][1:3],lc)+path[0][3]+w/2)
                elif (len(path)==2 and path[0][0]=='M' and path[1][0]=='L'
                      and all(len(q)==3 and point(q[1:]) for q in path)):
                    radius=max(radius,*[math.dist(q[1:],lc)+w/2 for q in path])
                else:raise ValueError('unsupported locator outline primitive '+r)
        if hole_count!=1:raise ValueError('locator hole visual inventory mismatch '+r)
        x,y=actual
        out[r]=dict(p,body_radius_mil=radius,box=[x-radius,y-radius,x+radius,y+radius],
            native_safe_mm=safe_mm,scope='fixed mechanical hole and drawn-body radial envelope; no pin, no electrical copper')
    return out

def boxes(locators,frame,rounded=None):
    if locators and not frame:raise ValueError('fixed mechanical locators require a fixed board')
    out=[]
    for r,p in locators.items():
        x,y=p['center_mil'];rad=p['body_radius_mil']
        if rounded:
            from rounded_outline import point_inside
            good=point_inside(rounded,x,y,rad)
        else:good=min(x-frame[0],y-frame[1],frame[2]-x,frame[3]-y)>rad+1e-8
        if not good:raise ValueError('fixed mechanical locator body/hole crosses real board '+r)
        if any(math.dist(p['center_mil'],q['hole_center_mil'])<=rad+q['body_radius_mil']+1e-8 for q in out):
            raise ValueError('overlapping fixed mechanical locator radial envelopes '+r)
        out.append(dict(id=p['component_id'],kind='mechanical_locator',owner_ref=r,box=p['box'],
                        hole_center_mil=p['center_mil'],diameter_mil=p['diameter_mil'],
                        body_radius_mil=rad,native_safe_mm=p['native_safe_mm'],layers=[1,2]))
    return out

def clearance_mil(item,policy_mil):
    # Conserve more than the requested trace spacing: all possible native SAFE
    # spacing rules, plus a small coordinate/geometry tolerance. The body box
    # is already a superset of the independently proven drill disk.
    return max(policy_mil,item['native_safe_mm']/MM)+.025/MM

def expanded_box(item,policy_mil):
    c=clearance_mil(item,policy_mil);a,b,d,e=item['box']
    return (a-c,b-c,d+c,e+c)

def route_obstacles(items,policy_mil):
    return [dict(kind='keepout',label='mechanical-locator:'+p['id'],layers=[1,2],
                 rect_mm=[v*MM for v in expanded_box(p,policy_mil)]) for p in items
            if p.get('kind')=='mechanical_locator']
