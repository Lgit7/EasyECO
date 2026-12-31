"""Read-only EasyEDA Pro PCB evidence extraction."""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def decode(s):
    return json.loads(s, object_pairs_hook=unique)


# The native V3 exporter writes empty-string deletion atoms. A split import
# can omit the last pipe at the end of a document (confirmed against .epru).
# Only observed typed IDs or ordinary native geometry IDs are eligible at EOF.
GEOMETRY_TAGS={"LINE","ARC","VIA","POLY","FILL","POUR","POURED","TEARDROP","REGION","PAD","TRACK","COPPER","SOLIDREGION","PLANE"}
PRIMITIVE_SCOPES={"ALL","COMPONENT","PROPERTY","DESIGNATOR","COMPONENTSILK","TRACK","TESTPOINT","PAD","VIA","SUTUREHOLE","TEXT","PICTURE","IMAGE","FPC_STIFFENER","DIMENSION","D3BODY","BOARDOUTLINE","SLOTREGION","COPPEROUTLINE","FILLREGIEN","LINE","CONSTRAINT","SHELL","BOSS","CREASE","SIDESHELLCUT","TOPSHELLCUT","SIDEENTITY","TOPBOTTOMENTITY","TEARDROP"}
HISTORY_SENSITIVE=GEOMETRY_TAGS|{"ATTR","COMPONENT","PAD_NET","NET","RULE_SELECTOR","PRIMITIVE"}


def ordinary_id(value):
    return isinstance(value,str) and bool(re.fullmatch(r"(?:e[0-9]+|[0-9a-fA-F]{16,64})",value))


def valid_eof_deletion(kind,h,*,explicit=False,confirmed=()):
    tag=h.get("type");ident=h.get("id")
    if not isinstance(ident,str) or not ident:return False
    if kind=="SCH_PAGE":return tag in ("ATTR","LINE")
    if kind!="PCB":return False
    ticket=h.get("ticket")
    ticket_ok=type(ticket) is int and ticket>=0
    if tag in GEOMETRY_TAGS|{"COMPONENT","ATTR"} and tag!="POURED":
        return explicit and ticket_ok and ordinary_id(ident)
    try:key=decode(ident)
    except (ValueError,TypeError):return False
    if not isinstance(key,list) or not key or key[0]!=tag:return False
    if tag=="RULE_SELECTOR":
        if len(key)!=2 or not isinstance(key[1],list) or len(key[1])!=2:return False
        family,value=key[1]
        # Preserve the previously verified REGION case, including old header
        # variants. New selector families require a native ticket.
        return (isinstance(value,str) and ((family=="REGION" and bool(value))
                or (ticket_ok and (explicit or tag in confirmed) and family in ("NET","DIFF_PAIR") and (family=="NET" or bool(value)))))
    if not ticket_ok:return False
    if tag=="PRIMITIVE":return ((explicit or tag in confirmed) and len(key)==3 and isinstance(key[1],str) and key[1] in PRIMITIVE_SCOPES and type(key[2]) is int and key[2]>=0)
    if not explicit:return False
    if tag=="NET":return len(key)==2 and isinstance(key[1],str) and bool(key[1])
    if tag=="PAD_NET":return (len(key)==4 and isinstance(key[1],str) and bool(key[1]) and (isinstance(key[2],str) or type(key[2]) is int) and isinstance(key[3],str) and bool(key[3]))
    if tag=="POURED":return len(key)==2 and ordinary_id(key[1])
    return False


def numbered_records(path,kind):
    """Active rows with physical line index; deletion handling shared by readers/editors."""
    active=found=False;live_ids=set();deleted_ids=set();confirmed_deletion_tags=set()
    with Path(path).open(encoding="utf-8-sig") as stream:
        for number,line in enumerate(stream,1):
            line=line.strip()
            if not line:continue
            try:
                header,data=line.split("||",1);h=decode(header);tag=h["type"];ident=h.get("id");key=(tag,ident)
                if (active and data in ("",'""') and valid_eof_deletion(kind,h,explicit=data=='""',confirmed=confirmed_deletion_tags)
                        and key not in live_ids and not stream.read(1)):
                    # PAD_NET/COMPONENT tombstones carry missing/deleted identity
                    # evidence; all other inactive atoms never become geometry.
                    if tag in ("PAD_NET","COMPONENT"):yield number-1,tag,ident,{}
                    continue
                if not data.endswith("|"):
                    if not data.endswith("}") or stream.read(1):raise ValueError("truncated record")
                    data+="|"
                if tag=="DOCHEAD":
                    active=decode(data[:-1])["docType"]==kind
                    if active and found:raise ValueError("multiple main documents")
                    found|=active
                elif active:
                    body=data[:-1];deleted=body in ("",'""')
                    if deleted:
                        if tag in HISTORY_SENSITIVE and key in live_ids:
                            raise ValueError("ambiguous live/deleted history: re-save/export the project before editing")
                        deleted_ids.add(key)
                        if valid_eof_deletion(kind,h,explicit=True):confirmed_deletion_tags.add(tag)
                        # No copper obstacle, board geometry or editable wire from
                        # an inert deletion. Components and pad maps stay explicit.
                        if tag in GEOMETRY_TAGS or tag in {"ATTR","PRIMITIVE","RULE_SELECTOR","NET"}:continue
                        obj={}
                    else:
                        obj=decode(body)
                        if not isinstance(obj,dict):raise ValueError("invalid atomic object")
                        if tag in GEOMETRY_TAGS|{"COMPONENT","PAD_NET"} and not obj:
                            raise ValueError("empty live atomic object (not a deletion)")
                        if ident:
                            if tag in HISTORY_SENSITIVE and key in deleted_ids:
                                raise ValueError("ambiguous deleted/live history: re-save/export the project before editing")
                            live_ids.add(key)
                    yield number-1,tag,ident,obj
            except (KeyError,ValueError,TypeError) as exc:
                raise ValueError(f"{Path(path).name}:{number}: {exc}") from exc
    if not found:raise ValueError(f"missing {kind} in {Path(path).name}")


def records(path,kind):
    for _,tag,ident,obj in numbered_records(path,kind):yield tag,ident,obj


def digest(items):
    return hashlib.sha256(json.dumps(sorted(items), sort_keys=True).encode()).hexdigest()


def board(path, *, allow_empty=False, allow_blank=False):
    parts, labels, pads, geometry = {}, {}, {}, []
    deleted, tombstones, pad_ids = set(), [], set()
    unnumbered = []
    pad_atom_counts=Counter()
    invalid_atom_parents=set()
    rows=[]
    for tag, ident, obj in records(path, "PCB"):
        if allow_blank: rows.append((tag,ident,obj))
        if tag == "COMPONENT" and not obj:
            if not ident or ident in deleted:
                raise ValueError("ambiguous deleted component ID")
            deleted.add(ident)
            continue
        if tag == "COMPONENT":
            if not ident or ident in parts:
                raise ValueError("ambiguous component ID")
            parts[ident] = {k: obj[k] for k in ("x", "y", "angle", "layerId")}
        elif tag == "ATTR" and obj.get("key") in ("Designator", "Footprint"):
            fields = labels.setdefault(obj["parentId"], {})
            key = obj["key"]
            if key in fields:
                raise ValueError(f"duplicate {key}")
            fields[key] = obj["value"]
        elif tag == "PAD_NET":
            key = decode(ident)
            if not isinstance(key, list) or len(key) < 3 or key[0] != tag:
                raise ValueError("invalid PAD_NET ID")
            pin = str(key[2])
            if not isinstance(key[1],str) or not key[1] or key[2] is None:
                raise ValueError("invalid PAD_NET identity")
            if not pin.strip() and key[2]!="":
                raise ValueError("invalid PAD_NET identity")
            if ident in pad_ids:
                raise ValueError("ambiguous PAD_NET history: re-save/export the project before editing")
            pad_ids.add(ident)
            if len(key)==4 and ordinary_id(key[3]):pad_atom_counts[key[1],key[3]]+=1
            else:invalid_atom_parents.add(key[1])
            if key[2]=="":
                # Official legacy upgrades can produce unnumbered empty-net
                # records for nonlogical footprint atoms. Preserve a digest and
                # report an incomplete physical mapping; never count them as NC.
                if obj:
                    if obj.get("padNet")!="":
                        raise ValueError("unnumbered PAD_NET has unknown or named net; cannot verify")
                    unnumbered.append((key[1],ident,obj))
                continue
            if not obj:
                tombstones.append((key[1],pin))
                continue
            # Missing padNet is an unresolved live pad, never an implicit NC.
            net = obj.get("padNet")
            if "padNet" in obj and not isinstance(net, str):
                raise ValueError(f"invalid padNet value: component {key[1]}, pin {pin}")
            pins = pads.setdefault(key[1], {})
            if pin in pins and pins[pin] != net:
                raise ValueError("conflicting pad map")
            pins[pin] = net
        elif obj and tag in {"LINE", "VIA", "ARC", "POLY", "POUR", "TEARDROP", "REGION"}:
            geometry.append(json.dumps([tag, obj], sort_keys=True))
    if deleted & parts.keys():
        raise ValueError("ambiguous component history: re-save/export the project before editing")
    # A tombstone for an absent component is an explicitly deleted record.
    # For a live component only an explicit replacement pad map supplies evidence.
    # With no replacement the logical pin is unresolved, not connected and not NC.
    for parent,pin in tombstones:
        if parent in parts:
            pads.setdefault(parent,{}).setdefault(pin,None)
    if (pads.keys()-parts.keys()) or any(parent not in parts for parent,_,_ in unnumbered):
        raise ValueError("orphan live pad data")
    # Exact official blank document: a single META record and no board atoms.
    # Opt-in preview only. Ordinary evidence readers keep failing closed.
    blank=bool(allow_blank and len(rows)==1 and rows[0][0:2]==("META","META")
               and isinstance(rows[0][2].get("title"),str) and rows[0][2]["title"])
    if blank:
        return {"parts":{},"geometry":digest([]),"geometry_count":0,"blank_pcb":True}
    if (not parts or not pads) and not (allow_empty and not parts and not pads and not unnumbered and geometry):
        raise ValueError("missing components or live pad data")
    result = {}
    for ident, pos in parts.items():
        fields = labels.get(ident, {})
        ref = fields.get("Designator")
        if not ref or ref in result:
            raise ValueError(f"missing or ambiguous reference: {ref}")
        result[ref] = dict(pos, footprint=fields.get("Footprint"), pins=pads.get(ident, {}))
    result={"parts":result,"geometry":digest(geometry),"geometry_count":len(geometry)}
    if unnumbered:
        result["unnumbered_pad_atoms"]={"count":len(unnumbered),"digest":digest([json.dumps(x,sort_keys=True) for x in unnumbered])}
        # The original raw marker remains visible for auditing and editing
        # restrictions. Verify only a complete exact nonlogical subset proof.
        from legacy_pad_atoms import classify
        try:
            result["verified_nonlogical_pad_atoms"]=classify(Path(path),labels,unnumbered,pad_atom_counts,invalid_atom_parents)
        except (ValueError,KeyError,TypeError,AttributeError,OSError,OverflowError) as exc:
            result["unnumbered_pad_atoms"]["classification_error"]=str(exc)
    return result


def read(source, *, allow_empty=False, allow_blank=False):
    path = Path(source)
    if path.suffix.lower() == ".eprj3":
        if not isinstance(decode(path.read_text(encoding="utf-8-sig")), dict):
            raise ValueError("invalid project index")
        files = list((path.parent / "pcb").glob("*.epcb2"))
        if len(files) != 1:
            raise ValueError("select exactly one .epcb2 explicitly")
        path = files[0]
    if path.suffix.lower() != ".epcb2":
        raise ValueError("expected .eprj3 or .epcb2")
    return board(path,allow_empty=allow_empty,allow_blank=allow_blank)
