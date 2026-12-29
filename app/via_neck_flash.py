'''Strict positive pad/via flashes for the supported two-layer CAM exporter.'''
import re,math
from shapely.geometry import Point,box
def flashes(data,layer):
    # Local, deliberately restricted exporter subset; full copper evaluation is
    # still performed independently by the normal bound CAM graph.
    ls=data.decode("ascii",errors="strict").splitlines()
    ls=[x.strip() for x in ls if x.strip()]
    wanted={1:"TopLayer",2:"BottomLayer"}.get(layer)
    if (not wanted or ls.count("G04 Layer: "+wanted+"*")!=1 or ls.count("%MOMM*%")!=1
        or ls.count("%FSLAX45Y45*%")!=1 or ls.count("G04 Scale: 100 percent, Rotated: No, Reflected: No*")!=1
        or any(x.startswith(("%MO","%FS")) and x not in ("%MOMM*%","%FSLAX45Y45*%") for x in ls)
        or any(x.startswith(("%LM","%LR","%LS","%AS","%MI","%OF","%SF","%SR","%AB","%IP","%IR","%IJ","G91","G90","G70","G71")) for x in ls)):
        raise ValueError("unsupported flash transform, unit or coordinate mode")
    ap={};result=[];part=None;code=None;dark=True;sections=set()
    for x in ls:
        if x.startswith("%LP"):
            if x not in ("%LPC*%","%LPD*%"):raise ValueError("unknown polarity")
            dark=x=="%LPD*%"
            if part and not dark:raise ValueError("negative pad/via flash section")
            continue
        if x.startswith("%ADD"):
            m=re.fullmatch(r"%ADD(\d+)([A-Z0-9_.]+),([^*]+)\*%",x)
            if not m:raise ValueError("unsupported aperture declaration")
            n,s,pars=m.groups()
            if n in ap:raise ValueError("duplicate aperture")
            ap[n]=(s,pars);continue
        m=re.fullmatch(r"G04 (Pad|Via) (Start|End)\*",x)
        if m:
            name,which=m.groups()
            if which=="Start":
                if part or name in sections or not dark:raise ValueError("invalid flash region")
                part=name;sections.add(name);code=None
            else:
                if part!=name:raise ValueError("unmatched flash section")
                part=None;code=None
            continue
        if not part:continue
        m=re.fullmatch(r"(?:G54)?D([1-9]\d+)\*",x)
        if m:
            code=m.group(1)
            if code not in ap:raise ValueError("missing aperture")
            continue
        m=re.fullmatch(r"(?:G01)?X(-?\d+)Y(-?\d+)D03\*",x)
        if not m or code is None:raise ValueError("unsupported pad/via drawing command")
        s,pars=ap[code]
        try: sizes=[float(v) for v in pars.split("X")]
        except ValueError:raise ValueError("unsupported aperture parameters")
        if not all(math.isfinite(d) and d>0 for d in sizes):raise ValueError("invalid flash size")
        cx,cy=(int(q)*1e-5 for q in m.groups())
        if s=="C" and len(sizes)==1:g=Point(cx,cy).buffer(sizes[0]/2,quad_segs=96)
        elif s=="R" and len(sizes)==2:
            w,h=sizes;g=box(cx-w/2,cy-h/2,cx+w/2,cy+h/2)
        else:raise ValueError("unsupported flash type")
        result.append((part,code,(cx,cy),g))
    if part or "Pad" not in sections:raise ValueError("incomplete flash sections")
    return result
