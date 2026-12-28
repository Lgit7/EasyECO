"""Read-only native PCB area preview; no repour, geometry writes, or CAM claims.

EasyEDA V3 PCB records use mil for ordinary geometry. Cached POURED paths and
strokeWidth use a 10-mil encoding (verified against real native/Gerber pairs).
POUR/REGION use their first path only in the current native decoder. FILL paths
are independent shapes. POURED fill groups use odd/even contours, while open
stroke groups must never become filled shapes.
"""
import json
import math
from collections import Counter

TAGS={"LAYER","LAYER_PHYS","POUR","POURED","FILL","POLY","REGION"}
CATEGORIES=("pour","cached","fill","keepout")
PROHIBIT_NAMES={"COMPONENT":"元件","VIA":"过孔","TRACK":"走线","FILL":"填充",
                "COPPER":"铺铜","PLANE":"内电层"}
OLD_PROHIBIT={1:("TRACK","FILL"),2:("COMPONENT",),3:("VIA",),4:("COPPER","PLANE"),
              5:("TRACK",),6:("FILL",),7:("COPPER",),8:("PLANE",)}
COPPER_TYPES={"TOP","BOTTOM","SIGNAL","PLANE"}


def number(v):
    if not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v):
        raise ValueError("无效数值")
    return float(v)


def path_commands(a,scale=1,closed=True):
    """Strictly decode unambiguous native L/ARC/R/CIRCLE, preserving signed arcs.
    The output is portable logical commands in mil; the UI alone projects Y up
    to screen Y down. Unsupported or malformed commands fail closed.
    """
    if not isinstance(a,list) or not a:
        raise ValueError("空或无效路径")
    if a[0]=="R":
        if len(a)!=7:
            raise ValueError("未支持的 R 矩形字段")
        x,y,w,h,rot,r=map(number,a[1:])
        if rot!=0 or min(w,h)<=0 or r<0 or r>min(w,h)/2:
            raise ValueError("未支持的旋转/圆角矩形")
        return [["R",x*scale,y*scale,w*scale,h*scale,r*scale]]
    if a[0]=="CIRCLE":
        if len(a)!=4:
            raise ValueError("未支持的 CIRCLE 字段")
        x,y,r=map(number,a[1:])
        if r<=0:
            raise ValueError("无效圆半径")
        return [["CIRCLE",x*scale,y*scale,r*scale]]
    if len(a)<5:
        raise ValueError("路径缺少线段")
    x,y=number(a[0])*scale,number(a[1])*scale
    start=(x,y)
    out=[["M",x,y]]
    i=2; mode=None
    while i<len(a):
        v=a[i]
        if v=="L":
            mode="L";i+=1
            if i>=len(a) or isinstance(a[i],str):
                raise ValueError("L 指令缺少坐标")
            continue
        if v=="ARC":
            if i+3>=len(a):
                raise ValueError("ARC 参数缺失")
            deg=number(a[i+1]);X=number(a[i+2])*scale;Y=number(a[i+3])*scale
            i+=4;mode=None
            if not 0<abs(deg)<360 or math.hypot(X-x,Y-y)<1e-9:
                raise ValueError("退化 ARC")
            theta=math.radians(deg)
            tangent=math.tan(theta/2)
            if abs(tangent)<1e-10:
                raise ValueError("退化 ARC 角度")
            k=.5/tangent
            cx=(x+X)/2-(Y-y)*k;cy=(y+Y)/2+(X-x)*k
            radius=math.hypot(x-cx,y-cy)
            if not all(map(math.isfinite,(cx,cy,radius))) or radius<=0:
                raise ValueError("无效 ARC 圆心")
            start_angle=math.degrees(math.atan2(y-cy,x-cx))
            out.append(["A",cx,cy,radius,start_angle,deg,X,Y])
            x,y=X,Y
            continue
        if isinstance(v,str):
            raise ValueError("未支持路径指令 "+v)
        if mode!="L" or i+1>=len(a):
            raise ValueError("直线坐标缺少 L/终点")
        X,Y=number(v)*scale,number(a[i+1])*scale
        i+=2
        if math.hypot(X-x,Y-y)>1e-9:
            out.append(["L",X,Y])
        x,y=X,Y
    if len(out)<2 or (closed and len(out)<3 and out[1][0]!="A"):
        raise ValueError("退化路径")
    if closed:
        # Native decoder closes polygons. Do not apply this to POURED strokes/POLY.
        out.append(["Z"])
    return out



def board_outline_commands(a):
    """Read actual board-only half-turn rectangle around its native anchor.

    The native heart01 e77 R, and all four corner centers shared by the two
    saved POURED planes (their radii 285.9 mil vs board radius 300 mil) establish
    the left-upper anchor, 180-degree rotation, and radius units. Normalize
    exactly equivalent 180-degree geometry into R without changing any copper.
    Other rotations remain unsupported rather than assuming a pivot.
    """
    if isinstance(a,list) and len(a)==7 and a[0]=="R":
        x,y,w,h,rot,r=map(number,a[1:])
        if abs(rot)==180:
            return path_commands(["R",x-w,y+h,w,h,0,r],closed=True)
    return path_commands(a,closed=True)


def complex_paths(obj):
    paths=obj.get("path")
    if not isinstance(paths,list) or not paths or not all(isinstance(p,list) and p for p in paths):
        raise ValueError("无有效子路径")
    return paths


def prohibition_flags(values):
    if not isinstance(values,list) or not values:
        raise ValueError("禁止项为空或未知")
    out=[]
    for v in values:
        if isinstance(v,str) and v in PROHIBIT_NAMES:
            flags=[v]
        elif isinstance(v,int) and not isinstance(v,bool) and v in OLD_PROHIBIT:
            flags=OLD_PROHIBIT[v]
        else:
            raise ValueError("未知/约束禁止项 "+str(v))
        for flag in flags:
            if flag not in out:
                out.append(flag)
    return out


def collect_regions(rows):
    """Rows are confined to PCB DOCHEAD by native.records; exclude footprints."""
    live={};duplicates=set()
    for tag,ident,obj in rows:
        if tag not in TAGS:
            continue
        key=(tag,ident)
        if not obj:
            live.pop(key,None)
            duplicates.discard(key)
        else:
            if key in live:
                duplicates.add(key)
            live[key]=obj
    layers={};physical={}
    for (tag,ident),obj in live.items():
        try:
            if tag=="LAYER":
                code=json.loads(ident)
                if code[0]!="LAYER" or code[1]!=obj.get("layerId",code[1]):
                    continue
                layers[code[1]]=dict(name=obj.get("layerName",""),type=obj.get("layerType",""),use=obj.get("use",True))
            elif tag=="LAYER_PHYS":
                code=json.loads(ident)
                if code[0]=="LAYER_PHYS":
                    physical[code[1]]=obj.get("zIndex")
        except (ValueError,TypeError,IndexError):
            continue

    def copper(layer):
        if not isinstance(layer,int) or isinstance(layer,bool):
            return False
        if layer in layers:
            return layers[layer]["type"] in COPPER_TYPES and layers[layer]["use"] is not False
        # Documented V3 layer codes; no inference from physical stack order.
        return layer in (1,2) or 15<=layer<=46

    objects=[];outlines=[];omitted=[];excluded=Counter();totals=Counter();missing=[]
    parents={i:o for (t,i),o in live.items() if t=="POUR" and (t,i) not in duplicates}
    caches=set()
    def reject(category,t,i,o,reason):
        omitted.append(dict(category=category,source_type=t,id=i,layer=o.get("layerId"),reason=str(reason)))
    def meta(category,t,i,o,**kw):
        net=o.get("netName")
        if not isinstance(net,str):
            net=""
        return dict(kind="region",category=category,source_type=t,id=i,layer=o.get("layerId"),
                    net=net,locked=o.get("locked"),**kw)
    for (t,i),o in live.items():
        if t in ("LAYER","LAYER_PHYS"):
            continue
        layer=o.get("layerId")
        if t=="POLY" and o.get("polyType")=="BOARD_OUTLINE":
            if layer!=11:
                reject("outline",t,i,o,"板框类型/层冲突")
                continue
            try:
                if (t,i) in duplicates:raise ValueError("重复活动对象 ID")
                outlines.append(dict(id=i,commands=board_outline_commands(o["path"])))
            except (KeyError,ValueError,TypeError) as exc:reject("outline",t,i,o,exc)
            continue
        if t=="POURED":
            category="cached"
        elif t=="REGION":
            if o.get("regionType")!="PROHIBIT":
                excluded["other_region"]+=1;continue
            category="keepout"
            if layer!=12 and not copper(layer):
                excluded["non_copper_region"]+=1;continue
        elif t in ("FILL","POLY"):
            if t=="FILL" and layer==12:
                excluded["slot"]+=1;continue
            if not copper(layer):
                excluded["non_copper_"+t.lower()]+=1;continue
            category="fill"
        else:
            category="pour"
        if category=="cached":
            try:cache_key=json.loads(i)
            except (ValueError,TypeError):cache_key=None
            if (isinstance(cache_key,list) and len(cache_key)==2 and cache_key[0]=="POURED"
                    and isinstance(cache_key[1],str) and cache_key[1] not in parents and isinstance(o.get("pourFill"),list)):
                excluded["orphan_cache_shapes" if o["pourFill"] else "orphan_cache_empty"]+=1
                continue
        totals[category]+=1
        try:
            if not isinstance(i,str) or not i or (t,i) in duplicates:
                raise ValueError("缺失或重复活动对象 ID")
            if category=="cached":
                key=json.loads(i)
                if not isinstance(key,list) or len(key)!=2 or key[0]!="POURED" or key[1] not in parents:
                    raise ValueError("孤立或不明确的 POURED 父对象")
                parent_id=key[1];parent=parents[parent_id]
                if not copper(parent.get("layerId")):
                    raise ValueError("父对象非活动铜层")
                if not isinstance(parent.get("netName"),str) or not parent["netName"]:
                    raise ValueError("父覆铜未指定有效网络")
                fills=o.get("pourFill")
                if not isinstance(fills,list) or not fills:
                    raise ValueError("无缓存铜形")
                # All-or-none per parent: an unsupported child invalidates the
                # preview of that cache; never show a partially filled plane.
                groups=[]
                for g in fills:
                    fill=g.get("fill") if isinstance(g,dict) else None
                    if not isinstance(fill,bool):
                        raise ValueError("缓存填充/描边标记未知")
                    width=number(g.get("strokeWidth"))
                    if (fill and width!=0) or (not fill and width<=0):
                        raise ValueError("缓存填充/描边线宽冲突")
                    decoded=[path_commands(p,scale=10,closed=fill) for p in complex_paths(g)]
                    groups.append(dict(paths=decoded,mode="solid" if fill else "stroke",width=width*10))
                obj=meta(category,t,i,parent,parent_id=parent_id,name=parent.get("name"),
                    source_status="已保存的覆铜计算缓存；未验证是否最新重铺/未核对 Gerber",
                    group_count=len(groups),paths_count=sum(len(g["paths"]) for g in groups))
                obj["groups"]=groups;objects.append(obj);caches.add(parent_id)
            elif category=="pour":
                if not copper(layer):
                    raise ValueError("覆铜不在活动铜层")
                paths=complex_paths(o)
                groups=[dict(paths=[path_commands(paths[0])],mode="outline",width=0)]
                obj=meta(category,t,i,o,name=o.get("name"),priority=o.get("order"),pour_type=o.get("pourType"),
                    keep_island=o.get("keepIsland"),ignored_paths=len(paths)-1,
                    source_status="仅覆铜定义边界（不是铜形）；原生解码使用首个子路径")
                obj["groups"]=groups;objects.append(obj)
            elif category=="keepout":
                paths=complex_paths(o)
                flags=prohibition_flags(o.get("prohibitType"))
                obj=meta(category,t,i,o,prohibit_types=flags,
                    prohibit_labels=[PROHIBIT_NAMES[f] for f in flags],
                    ignored_paths=len(paths)-1,source_status="明确 PROHIBIT 禁止区域；不是实铜")
                obj["groups"]=[dict(paths=[path_commands(paths[0])],mode="keepout",width=0)]
                objects.append(obj)
            elif t=="FILL":
                paths=complex_paths(o)
                style=o.get("fillStyle")
                if style not in ("SOLID","GRID","PLANE"):
                    raise ValueError("未支持填充类型 "+str(style))
                # Ordinary FILL subpaths are separate shapes, not an outer+hole group.
                mode="solid" if style=="SOLID" else "outline"
                groups=[dict(paths=[path_commands(p)],mode=mode,width=0) for p in paths]
                extra=o.get("networkList",[])
                if not isinstance(extra,list) or not all(isinstance(x,str) for x in extra):
                    raise ValueError("桥接网络字段无效")
                obj=meta(category,t,i,o,fill_style=style,bridge=bool(o.get("isBridgingCopper")),
                    networks=extra,source_status=("原生实心填充形状；非 Gerber 核对" if style=="SOLID"
                    else "仅网格/内电层填充定义轮廓；未推导实际铜形"))
                obj["groups"]=groups;objects.append(obj)
            elif t=="POLY":
                if o.get("polyType")!="NORMAL":
                    raise ValueError("未支持的铜层 POLY 类型")
                width=number(o.get("width"))
                if width<=0:
                    raise ValueError("铜层 POLY 线宽无效")
                obj=meta(category,t,i,o,poly_type=o.get("polyType"),width_mil=width,
                    source_status="铜层连续折线描边，不是实心填充")
                obj["groups"]=[dict(paths=[path_commands(o["path"],closed=False)],mode="stroke",width=width)]
                objects.append(obj)
        except (ValueError,KeyError,TypeError,IndexError,AttributeError) as exc:
            # Resolve parent layer solely for diagnostic display; not rendering.
            error_obj=o
            if t=="POURED":
                try:error_obj=parents.get(json.loads(i)[1],o)
                except (ValueError,IndexError,TypeError):pass
            reject(category,t,i,error_obj,exc)
    for obj in objects:
        if obj["category"]=="pour":
            obj["cache_available"]=obj["id"] in caches
            if not obj["cache_available"]:
                missing.append(obj["id"])
    used={o["layer"] for o in objects if o.get("layer")!=12}
    used|={i for i in layers if copper(i)}
    return dict(objects=objects,outlines=outlines,layer_names={str(i):o["name"] for i,o in layers.items()},
                copper_layers=sorted(used,key=lambda i:(physical.get(i) if isinstance(physical.get(i),(int,float)) else 20000,i)),
                totals=dict(totals),drawn=dict(Counter(o["category"] for o in objects)),omitted=omitted,
                excluded=dict(excluded),missing_cache=missing)
