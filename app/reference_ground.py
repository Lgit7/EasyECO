"""Conservative exact single reference-net selection. No net renaming or ground-domain merging."""
import re

# Recognise conventional reference-net tokens, not arbitrary user-declared signals.
# Preserve exact original spelling and case; this is a name guard, not electrical proof.
_NAME=re.compile(r"^(?:GND|[APDSCLFBHEMR]GND|GND[APD]|0V|VSS[AD]?)(?:[_-][A-Z0-9]{1,16})?$",re.I)

def reference_name(value):
    return type(value) is str and bool(_NAME.fullmatch(value))

def _names(policy,key):
    if key not in policy:return None
    v=policy[key]
    if type(v) is not list or not v or any(type(n) is not str or not n.strip() or n!=n.strip() for n in v) or len(set(v))!=len(v):
        raise ValueError("invalid or ambiguous reference declaration: "+key)
    return v

def declared_references(policy):
    """Exact declared references for excluding supply-bank candidates; legacy GND protected."""
    g=_names(policy,'ground')
    n=_names(policy,'ground_nets')
    if g is not None and n is not None and set(g)!=set(n):
        raise ValueError("reference declarations disagree")
    return set((n if n is not None else g) or ['GND'])|{'GND'}

def actual_reference_anchors(parts,net):
    if not isinstance(parts,dict):raise ValueError("actual physical reference inventory required")
    anchors=[]
    for ref,part in parts.items():
        if not isinstance(part,dict) or not isinstance(part.get('pins'),dict):
            raise ValueError("invalid actual reference pin inventory")
        anchors.extend((ref,str(pin)) for pin,n in part['pins'].items() if n==net)
    if len(set(anchors))<2:raise ValueError("no unique multi-pad actual reference: "+net)
    return anchors

def single_reference(policy,parts=None,*,plane_net=None,require_actual=False):
    """One exact declared reference; non-GND needs BOTH declarations and conventional name."""
    g=_names(policy,'ground')
    n=_names(policy,'ground_nets')
    if g is not None and n is not None and g!=n:raise ValueError("reference declarations disagree")
    names=n if n is not None else g if g is not None else ['GND']
    if len(names)!=1:raise ValueError("single reference required; separate ground domains never merged")
    ref=names[0]
    if not reference_name(ref):raise ValueError("not a recognised reference-net name: "+ref)
    if ref!='GND' and (g!=[ref] or n!=[ref]):
        raise ValueError("non-default ground requires exact explicit ground and ground_nets declarations")
    if 'copper_plan' in policy and policy['copper_plan'] is not None:
        if not isinstance(policy['copper_plan'],dict):raise ValueError("invalid explicit reference plane")
        if policy['copper_plan'].get('net')!=ref:raise ValueError("copper plane does not exactly match declared reference")
    if plane_net is not None and plane_net!=ref:raise ValueError("copper plane does not exactly match declared reference")
    if require_actual or (parts is not None and ref!='GND'):actual_reference_anchors(parts,ref)
    return ref

def projection_reference(policy,parts=None):
    """Preserve legacy domain-CAM helper's GND view, not a merged domain projection."""
    names=_names(policy,'ground_nets')
    if names is not None and len(names)>1:
        if 'GND' not in names:raise ValueError("legacy multi-domain capture requires its explicit GND reference")
        declared_references(policy)
        return 'GND'
    return single_reference(policy,parts)
