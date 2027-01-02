"""Strictly bounded fingerprint for native fixed silkscreen artwork.

The ALL-commands scan is performed before removing any text. Only the
diameter token of a never-selected, simple circle may be disregarded.
Other dialects retain the previous byte-strict metadata-normalized test.
"""
import hashlib
import re
from shapely import normalize, to_wkb
from cam_silk_rework import _text_strokes, _unchanged_export_metadata

_C = re.compile(r'%ADD([1-9][0-9]{1,2})C,([0-9]{1,3}(?:\.[0-9]{1,9})?)\*%')
_S = re.compile(r'(?:G54)?D([1-9][0-9]{1,2})\*')
_M = re.compile(r'G0([123])X-?[0-9]{1,9}Y-?[0-9]{1,9}(I-?[0-9]{1,9}J-?[0-9]{1,9})?D0([123])\*')

def _never_selected(raw):
    if len(raw)>2_000_000:
        return set()
    lines=raw.decode('ascii').splitlines()
    if len(lines)>40000:
        return set()
    fmt=units=body=region=ended=have_point=False
    defs=set(); selected=set(); current=None
    for line in lines:
        if not line: continue
        if ended or len(line)>4096: return set()
        if re.fullmatch(r'G04 [^*%\x00-\x1f]*\*',line):
            if '#@!' in line: return set()
            continue
        if line=='%FSLAX45Y45*%' and not fmt and not units and not body:
            fmt=True; continue
        if line=='%MOMM*%' and fmt and not units and not body:
            units=True; continue
        if not (fmt and units): return set()
        d=_C.fullmatch(line)
        if d:
            if body or d[1] in defs or not 0<float(d[2])<=100: return set()
            defs.add(d[1]); continue
        if line=='G75*' and defs and not body:
            body=True; continue
        if not body: return set()
        s=_S.fullmatch(line)
        if s:
            if region or s[1] not in defs: return set()
            current=s[1]; selected.add(current); continue
        if line=='M02*' and not region:
            ended=True; continue
        if current is None: return set()
        if line=='G36*' and not region:
            region=True; have_point=False; continue
        if line=='G37*' and region and have_point:
            region=False; have_point=False; continue
        m=_M.fullmatch(line)
        if not m: return set()
        mode,offset,op=m.groups()
        if (mode=='1')!=(offset is None) or (mode!='1' and op!='1'): return set()
        if (op=='1' and not have_point) or (op=='3' and region): return set()
        have_point=True
    return defs-selected if ended else set()

def fixed_signature(raw, artwork):
    # Existing sector parser still proves the literal labels and explicit
    # restart of the nontext artwork; never infer uses from the cut-down layer.
    fixed=_unchanged_export_metadata(_text_strokes(raw)[2])
    unused=_never_selected(raw)
    if unused:
        def redact(m):
            return '%ADD'+m[1]+'C,<never-selected-circle>*%' if m[1] in unused else m[0]
        fixed=_C.sub(redact,fixed)
    if not artwork.is_valid: raise ValueError('invalid actual fixed silkscreen')
    # Physical equality, not just equal total area: strict normalized WKB
    # rejects equal-area translations or substitutions as well.
    geom=to_wkb(normalize(artwork),byte_order=1,output_dimension=2)
    return hashlib.sha256(b'fixed-silk-v2\0'+fixed.encode('ascii')+b'\0'+geom).hexdigest()
