"""Small audited pin-role registry. Model identity alone never establishes a circuit topology.

The source of the device pin map is the publicly linked Silergy SY21197
datasheet Rev 1.0, p.1-2, and the vendor's product alias SY8156IADC.
No operating conditions, chosen component values or current capability are inferred.
"""
import json
from collections import defaultdict

PROFILE={
    'models':('SY8156IADC','SY21197ADC'),
    'kind':'synchronous_internal',
    'pins':{'1':'FB','2':'EN','3':'GND','4':'IN','5':'LX','6':'BS'},
    'manufacturer_product':'https://www.silergy.com/productsview/sy21197adc',
    'manufacturer_datasheet':'https://www.silergy.com/download/downloadFile?ftype=note&id=3164&type=product',
    'pinout_locator':'DS_SY21197 Rev 1.0, pin description p.2; internal synchronous switch and application p.1',
}

def model_key(v):
    return v.strip().upper() if isinstance(v,str) else ''

def is_supported(v):
    return model_key(v) in PROFILE['models']

def symbol_pin_names(page,symbol,part):
    """Read exact same-document, same-unit Pin Number / Pin Name records.
    Pin IDs are document-scoped. Missing, duplicate, malformed or ambiguous
    bindings do not get recovered by guess or nominal footprint appearance.
    """
    from native import decode
    current=None;found=0;pp={};names=defaultdict(list);numbers=defaultdict(list)
    # PIN and ATTR record identities are scoped to this exact SYMBOL document.
    # An unrelated historical deletion is harmless, but live/deleted overlap is
    # ambiguous in either record order and must never bind a manufacturer pin.
    live_ids=set();tombstones=set()
    for line in page.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip():continue
        head,raw=line.strip().split('||',1);h=decode(head);t=h['type']
        if t=='DOCHEAD':
            b=decode(raw.removesuffix('|'));current=b.get('uuid') if b.get('docType')=='SYMBOL' else None
            if current==symbol:
                found+=1
                if found>1:return None
        elif current==symbol and t in ('PIN','ATTR'):
            rid=h.get('id')
            if not isinstance(rid,str) or not rid:return None
            if raw in ('|','""|'):
                if rid in live_ids:return None
                tombstones.add(rid)
                continue
            if rid in live_ids or rid in tombstones:return None
            live_ids.add(rid)
            b=decode(raw.removesuffix('|'))
            if not isinstance(b,dict):return None
            if b.get('partId')!=part:continue
            if t=='PIN':
                pp[rid]=b
            elif b.get('key') in ('Pin Number','Pin Name'):
                key=b.get('parentId');val=b.get('value')
                if not isinstance(key,str) or not isinstance(val,(int,str)) or isinstance(val,bool) or not str(val).strip():return None
                (numbers if b['key']=='Pin Number' else names)[key].append(str(val).strip())
    if found!=1 or not pp or set(numbers)!=set(pp) or set(names)!=set(pp):return None
    result={}
    for pid in sorted(pp):
        if len(names[pid])!=1 or len(numbers[pid])!=1 or numbers[pid][0] in result:return None
        result[numbers[pid][0]]=names[pid][0]
    return result

def synchronous_pin_roles(entries,pins,grounds,known):
    """Only exact manufacturer-registered part + exact source unit pin-role concordance.
    Returns trusted role/terminal pairs, NOT a claim about supply safety.
    """
    if len(entries)!=1:return None
    e=entries[0]
    if not is_supported(e.get('attributes',{}).get('Manufacturer Part')):return None
    names=e.get('native_symbol_pin_names')
    want=PROFILE['pins']
    if not isinstance(names,dict) or names!=want or set(pins)!=set(want):return None
    rolepins={v:k for k,v in want.items()}
    ns={role:pins[p] for role,p in rolepins.items()}
    # EN tied to IN is an allowed topology; no other aliasing of the five distinct circuits.
    core={ns[r] for r in ('IN','GND','LX','BS','FB')}
    if len(core)!=5 or not core<=known or ns['GND'] not in grounds or (core-{ns['GND']})&grounds:return None
    if ns['EN'] not in known or ns['EN'] in core-{ns['IN']}:return None
    return rolepins,ns

