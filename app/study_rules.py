"""Local, non-electrical ranking hints. Only discrete aggregate values are allowed."""
import json, math, re
from pathlib import Path

PROFILE = Path(__file__).with_name("study.json")
PATTERNS = {
    "clock": r"CLK|XTAL|OSC|SCK|SCL",
    "analog": r"ADC|SENSE|VREF|AIN|ISEN",
    "bus": r"SDA|MOSI|MISO|UART|USB|CAN[HL]|TXD|RXD",
    "switch": r"PWM|GATE|PHASE|DRV",
}

def family(net):
    return next((k for k,v in PATTERNS.items() if re.search(v,net,re.I)), "other")

def load(path=PROFILE):
    if not path.exists():
        return {}
    d=json.loads(path.read_text("utf8"))
    if (type(d) is not dict or set(d)-set(PATTERNS)-{"other"} or
        any(type(v) is not list or len(v)!=2 or type(v[0]) is not int or v[0] not in (5,10,20,40,80)
            or type(v[1]) is not int or v[1] not in (0,1,2,4,8) for v in d.values())):
        raise ValueError("样板统计格式有误")
    return d

def weights(nets):
    data=load()
    # Avoid making an inferred electrical constraint from a signal name.
    return {n:1+min(.20,1/data[family(n)][0]) for n in nets
            if family(n)!="other" and family(n) in data}

def compare(lines,holes):
    data=load()
    values={}
    for t in lines:
        row=values.setdefault(t["net"],[0,0])
        row[0]+=math.hypot(t["x1"]-t["x2"],t["y1"]-t["y2"])
    for v in holes:
        if v["net"] in values:values[v["net"]][1]+=1
    rows=[]
    for n,(length,vias) in sorted(values.items()):
        k=family(n)
        if k=="other" or k not in data:continue
        span,count=data[k]
        rows.append(dict(net=n,group=k,length_mm=round(length,3),vias=vias,
                         reference_mm=span,reference_vias=count,
                         review=length>2*span or vias>count+1))
    return rows
