"""Recognize only exact, already captured native copper geometry blockers.
Never authorizes a pass. This permits skipping useless repeated native writes.
"""
from pathlib import Path
import hashlib,json,math,zipfile
from transaction import binding
from native_authority import saved_identity


def _valid_hash(s):
    return isinstance(s,str) and len(s)==64 and all(c in '0123456789abcdef' for c in s)


def _hash_file(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def _nonneg(x):return type(x) in (int,float) and math.isfinite(x) and x>=0

def _digest(x):return hashlib.sha256(json.dumps(x,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(",",":")).encode()).hexdigest()


def captured_copper_blocker(stages):
    """Return exact repeat input key only when trusted stage records prove it.

    The owning pipeline already rechecked all stage artifacts; these checks also
    independently bind the actual candidate/index and Gerber bytes and require
    positive evidence of a real, specific copper/keepout geometry failure.
    Unsupported source/transport/empty capture/fabricated approval never count.
    """
    try:
        layout,route,copper=[next(s for s in stages if s['stage']==k) for k in ('layout','route','copper')]
        if sum(s['stage']=='copper' for s in stages)!=1 or route['status']!='passed' or copper['status']!='needs_review':return None
        l=layout['evidence']['repeat_copper_input']; e=copper['evidence']; key=l['key']
        if not _valid_hash(key) or not all(_valid_hash(l[x]) for x in ('policy_sha256','engine_sha256','pad_identity_sha256','layout_plan_sha256')):return None
        keys=("layout_plan_sha256","policy_sha256","engine_sha256","pad_identity_sha256")
        if _digest({x:l[x] for x in keys})!=key:return None
        if e.get('repeat_copper_policy_sha256')!=l['policy_sha256'] or e.get('repeat_copper_engine_sha256')!=l['engine_sha256']:return None
        if copper['input_binding']!=route['output_binding'] or e['input_binding']!=route['output_binding']:return None
        path=Path(copper['candidate']).resolve(strict=True)
        if copper['output_binding']!=e['candidate_binding'] or binding(path)!=e['candidate_binding']:return None
        for stage,pad in ((layout,Path(layout["candidate"]).resolve(strict=True)),(route,Path(route["candidate"]).resolve(strict=True))):
            if binding(pad)!=stage["output_binding"] or _digest(saved_identity(pad)[0])!=l["pad_identity_sha256"]:return None
        if _digest(saved_identity(path)[0])!=l["pad_identity_sha256"]:return None
        g=e['post_gerber']; arc=Path(g['path']).resolve(strict=True)
        if not arc.is_relative_to(path.parent.parent) or not _valid_hash(g['sha256']) or _hash_file(arc)!=g['sha256']:return None
        names=g['files'];
        if not {'Gerber_TopLayer.GTL','Gerber_BottomLayer.GBL','FlyingProbeTesting.json'}<=set(names):return None
        if not all(_valid_hash(x['sha256']) and x['bytes']>0 for x in names.values()):return None
        with zipfile.ZipFile(arc) as z:
            members=z.namelist()
            if len(set(members))!=len(members) or {n for n in members if not n.endswith("/")}!=set(names):return None
            if z.testzip() is not None:return None
            for member,expected in names.items():
                if type(expected["bytes"]) is not int or z.getinfo(member).file_size!=expected["bytes"]:return None
                with z.open(member) as f:
                    if hashlib.file_digest(f,"sha256").hexdigest()!=expected["sha256"]:return None
        n=e['native_operation']; i=e['session_identity_proof']; d=e['post_drc']; r=e['post_ratlines']
        if n.get('saved') is not True or type(n.get('rebuilt')) is not int or n['rebuilt']<=0:return None
        if i.get('all_other_raw_fields_equal') is not True or e.get('post_native_netlist') in (None,{ },[]):return None
        if d['state']!='passed' or d['totalCount']!=0 or d['failedItems']!=0 or d.get('violations')!=[]:return None
        if r.get('total')!=0 or r.get('items')!=[] or r.get('hasMore') is not False:return None
        c=e['cam']['after']
        if c['shorts']!=[] or c['splits']!={} or type(c['ground_root_count']) is not int or c['ground_root_count']!=1 or type(c['probe_pins']) is not int or c['probe_pins']<=0:return None
        if set(c['orphan_area_mm2'])!={"1","2"}:return None
        if any(not _nonneg(x) or x>.005 for x in c['orphan_area_mm2'].values()):return None
        # The failure must be material and real: an independently captured row
        # in the raw physical CAM report, not a string, no evidence or a mere
        # user/AI assumption. Keepout violations are specific actual shapes.
        actual=[x for x in c.get('power_regions',[]) if isinstance(x,dict) and x.get('status')=='retryable_geometry' and (x.get('neck_supported') is False or x.get('added_supported') is False)]
        actual.extend(x for x in c.get('keepout_actual',[]) if isinstance(x,dict) and x.get('status')=='retryable_geometry')
        given=e['geometry_feedback']
        if not actual or not isinstance(given,list) or not given or not all(x in actual for x in given):return None
        if not any(x.get('kind')=='retryable_geometry' and 'Actual CAM power neck/keepout' in x.get('message','') for x in copper['feedback']):return None
        return key
    except (StopIteration,KeyError,TypeError,ValueError,OSError,RuntimeError,zipfile.BadZipFile):return None
