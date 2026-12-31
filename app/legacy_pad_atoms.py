"""Narrow read-only proof for legacy unnumbered PAD_NET entries.
Only exact saved footprint-local non-conductive graphic atoms are supported.
These atoms are still physical records (including paste/silk); this never
suppresses a physical geometry, DRC, CAM or assembly check.
"""
import hashlib
import json
import math
import re
from collections import Counter, defaultdict

# Observed fixed native layer IDs and their required declarations. Unknown
# layers, electrical pads/vias/holes and future formats are not guessed.
NONLOGICAL_LAYERS={
    3:"TOP_SILK",
    7:"TOP_PASTE_MASK",
    13:"DOCUMENT",
    48:"COMPONENT_SHAPE",
    49:"COMPONENT_MARKING",
    50:"PIN_SOLDERING",
    51:"PIN_FLOATING",
}
SCHEMA="exact-legacy-footprint-nonlogical-pad-net-v1"
COMMON={"groupId","layerId","locked","netName","path","width","zIndex"}
FIELDS={"POLY":COMMON|{"polyType"},
        "FILL":COMMON|{"fillStyle","isBridgingCopper","networkList","refs"}}

def need(ok,message):
    if not ok:
        raise ValueError("legacy PAD_NET: "+message)

def number(value):
    return type(value) in (int,float) and math.isfinite(value)

def canon(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)

def verify_atom(tag,obj):
    from region_preview import path_commands
    need(tag in FIELDS and isinstance(obj,dict) and set(obj)==FIELDS[tag],
         "unknown/non-graphic footprint atom or unverified fields")
    layer=obj["layerId"]
    need(type(layer) is int and layer in NONLOGICAL_LAYERS,
         "unverified or conductive footprint layer")
    need(obj["netName"]=="" and type(obj["groupId"]) is int and obj["groupId"]==0
         and type(obj["locked"]) is bool and number(obj["width"]) and obj["width"]>0
         and number(obj["zIndex"]),"nonempty/ambiguous graphic electrical or geometry properties")
    path=obj["path"]
    if tag=="POLY":
        need(obj["polyType"]=="NORMAL","unknown POLY role")
        path_commands(path,closed=False)
    else:
        need(obj["fillStyle"]=="SOLID" and obj["isBridgingCopper"] is False
             and obj["networkList"]==[] and obj["refs"]==[],
             "ambiguous or conductive FILL properties")
        need(isinstance(path,list) and bool(path) and all(isinstance(x,list) for x in path),
             "missing verified fill paths")
        for sub in path:path_commands(sub,closed=True)
    return layer

def classify(path,labels,unnumbered,pad_atom_counts,invalid_atom_parents):
    from native import decode,digest,ordinary_id
    targets=defaultdict(set)
    bindings=[]
    for parent,ident,obj in unnumbered:
        k=decode(ident)
        need(isinstance(k,list) and len(k)==4 and k[:3]==["PAD_NET",parent,""]
             and ordinary_id(k[3]),"unbound/noncanonical atom identity")
        atom=k[3]
        need(parent not in invalid_atom_parents,"unknown physical PAD_NET identity on bound component")
        need(pad_atom_counts[parent,atom]==1,
             "duplicate/conflicting physical PAD_NET identity")
        need(isinstance(obj,dict) and set(obj)=={"partitionId","padNet","padLen"}
             and obj["partitionId"]=="" and obj["padNet"]==""
             and number(obj["padLen"]) and obj["padLen"]==0,
             "unknown/nonempty unnumbered pad assignment")
        fp=labels.get(parent,{}).get("Footprint")
        need(isinstance(fp,str) and bool(fp),"no exact saved footprint binding")
        bindings.append((parent,fp,atom,ident,obj))
        targets[fp].add(atom)
    docs=Counter();matches=defaultdict(list);layers=defaultdict(list)
    active=None
    # Only inspect requested actual saved footprint domains and the real PCB
    # layer declarations. A matching ID under any other footprint is useless.
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():continue
            head,raw=line.strip().split("||",1)
            h=decode(head);tag=h["type"];ident=h.get("id")
            def body():
                need(raw.endswith("|"),"truncated embedded atom")
                x=raw[:-1]
                return decode(x) if x else None
            if tag=="DOCHEAD":
                o=body()
                need(isinstance(o,dict),"invalid document binding")
                kind=o.get("docType");uuid=o.get("uuid")
                active=("PCB","") if kind=="PCB" else ("FOOTPRINT",uuid) if kind=="FOOTPRINT" and uuid in targets else None
                if active:docs[active]+=1
                continue
            if active is None:continue
            if tag=="LAYER":
                key=decode(ident)
                if (isinstance(key,list) and len(key)==2 and key[0]=="LAYER"
                    and type(key[1]) is int and key[1] in NONLOGICAL_LAYERS):
                    layers[active,key[1]].append(body())
            if active[0]=="FOOTPRINT" and ident in targets[active[1]]:
                # Any duplicate live, tombstone, or different atom type with
                # the same saved ID makes the proposed exact match ambiguous.
                matches[active[1],ident].append((tag,body()))
    need(docs["PCB",""]==1 and all(docs["FOOTPRINT",fp]==1 for fp in targets),
         "missing or duplicate exact embedded footprint document")
    layer_counts=Counter();type_counts=Counter();witness=[]
    for parent,fp,atom,ident,padnet in bindings:
        rows=matches[fp,atom]
        need(len(rows)==1,"missing/ambiguous physical footprint atom")
        tag,obj=rows[0];layer=verify_atom(tag,obj);role=NONLOGICAL_LAYERS[layer]
        for d in (("PCB",""),("FOOTPRINT",fp)):
            decl=layers[d,layer]
            need(len(decl)==1 and isinstance(decl[0],dict)
                 and decl[0].get("layerType")==role
                 and ("layerId" not in decl[0] or type(decl[0]["layerId"]) is int and decl[0]["layerId"]==layer),
                 "unverified actual PCB/footprint layer declaration")
        type_counts[tag]+=1;layer_counts[str(layer)+":"+role]+=1
        witness.append(canon([parent,fp,atom,tag,layer,role,hashlib.sha256(canon(obj).encode()).hexdigest()]))
    need(len(witness)==len(unnumbered) and len(set(witness))==len(witness),
         "ambiguous proof cardinality")
    return {"schema":SCHEMA,"count":len(witness),
            "record_digest":digest([json.dumps(x,sort_keys=True) for x in unnumbered]),
            "binding_digest":digest(witness),"type_counts":dict(type_counts),
            "layer_counts":dict(layer_counts),"scope":"nonlogical identity only; preserve original graphic and PAD_NET records"}
 
def verified_receipt(board):
    # The supplied board must have been read from the actual local file. This
    # is not an API for approving a caller-supplied receipt or declaring NC.
    marker=board.get("unnumbered_pad_atoms")
    proof=board.get("verified_nonlogical_pad_atoms")
    if not isinstance(marker,dict) or not isinstance(proof,dict):return None
    n=marker.get("count")
    if (proof.get("schema")!=SCHEMA or type(n) is not int or n<=0 or proof.get("count")!=n
        or "classification_error" in marker or proof.get("record_digest")!=marker.get("digest")
        or not isinstance(proof.get("binding_digest"),str) or not re.fullmatch("[0-9a-f]{64}",proof["binding_digest"])):
        return None
    for field,allowed in (("type_counts",set(FIELDS)),("layer_counts",{str(k)+":"+v for k,v in NONLOGICAL_LAYERS.items()})):
        counts=proof.get(field)
        if (not isinstance(counts,dict) or not counts or not set(counts)<=allowed
            or not all(type(k) is int and k>0 for k in counts.values()) or sum(counts.values())!=n):
            return None
    return proof
