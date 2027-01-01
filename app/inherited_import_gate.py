"""Narrow opt-in diagnostic continuation, not a native-error waiver.

Only call with two reports and raw exports returned by this execution's real
native_drc.run on independent disposable copies. Never load external receipts
as authority. Every native finding remains present; manufacturing stays HOLD.
"""
import hashlib,json
from pathlib import Path
from bom import inventory
from pcb_review import inspect_project
from native_drc import summarize
from native_authority import require_current,reconcile,saved_identity
from import_changes_diagnostic import diagnose
from native import decode

HOLD=("HOLD: inherited original native Import Changes remains unresolved; "
      "only isolated diagnostic layout/routing is authorized, never release.")

def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)

def digest(value):
    return hashlib.sha256(canonical(value).encode('utf8')).hexdigest()

def require(ok,why):
    if not ok:raise ValueError("inherited Import Changes diagnostic: "+why)

def same(a,b):
    return canonical(a)==canonical(b)

def one_report(index,report,capture,files):
    require(isinstance(report,dict) and isinstance(capture,dict)
            and set(capture)=={'source','layout'} and all(isinstance(x,(str,dict)) and x for x in capture.values()),
            "fresh report/raw exports missing")
    p=require_current(index,report.get('native_authority'),original_source=index)
    require(isinstance(p,dict) and p.get('differences')==[]
            and report.get('design_files')==report.get('reopened_files')==files
            and report.get('changed_on_open')==[]
            and report.get('documents')==p.get('documents')
            and p.get('design_files')==p.get('reopened_files')==files,
            "saved/native/reopened binding differs")
    replay=reconcile(index,capture['source'],capture['layout'],pcb_scope=True)
    require(all(k in p and same(p[k],v) for k,v in replay.items()),
            "raw paired native exports contradict fresh authority")
    expected={k:p[k] for k in ('schematic_parts','pcb_parts','matched_pins','differences','by_field')}
    require(isinstance(report.get('netlists'),dict)
            and all(same(report['netlists'].get(k),v) for k,v in expected.items()),
            "native netlist summary differs")
    checked=summarize(report)
    require(checked['unchanged_readback'] is True and not checked['schematic'].get('fatalError')
            and not checked['schematic'].get('error') and checked['clean'] is False,
            "native readback, schematic or diagnostic condition invalid")
    raw=report['results']
    observed=diagnose(capture['source'],capture['layout'],raw,p)
    require(isinstance(observed,dict) and observed.get('state')=='native_import_changes_observed'
            and observed.get('all_actual_pin_nets_and_ref_equal') is True
            and observed.get('release_ready') is False
            and same(observed,report.get('import_changes_diagnostic')),
            "real paired Import Changes finding/diagnostic missing or different")
    return p,checked,raw,observed

def verify(original,index,original_report,current_report,original_exports,current_exports,*,
           original_files,current_files,session_id,policy_sha256):
    """Verify a narrow inherited baseline issue; NEVER change any rule/result."""
    try:
        original,actual_a,board_a,_=inspect_project(original)
        index,actual_b,board_b,_=inspect_project(index)
        original=Path(original).resolve(strict=True);index=Path(index).resolve(strict=True)
        require(original!=index and original.parent!=index.parent
                and original.parent not in index.parents and index.parent not in original.parents,
                "independent original native source required")
        require(original.suffix.lower()==index.suffix.lower()=='.eprj3',
                "native source format required")
        ba=board_a.relative_to(original.parent).as_posix();bb=board_b.relative_to(index.parent).as_posix()
        require(actual_a==original_files and actual_b==current_files and ba==bb
                and set(actual_a)==set(actual_b) and ba in actual_a
                and {k for k in actual_a if actual_a[k]!=actual_b[k]}=={ba},
                "only saved PCB byte differences allowed; schematic/index/other binding changed")
        require(isinstance(session_id,str) and bool(session_id)
                and isinstance(policy_sha256,str) and len(policy_sha256)==64
                and all(c in '0123456789abcdef' for c in policy_sha256),
                "explicit local run and policy binding required")
        require(inventory(original)==inventory(index) and saved_identity(original)==saved_identity(index),
                "saved component/UID/footprint/BOM/net identity differs")
        a,ac,ar,ad=one_report(original,original_report,original_exports,actual_a)
        b,bc,br,bd=one_report(index,current_report,current_exports,actual_b)
        require(a['documents']==b['documents'] and a['tool']==b['tool']
                and a['mapping_sha256']==b['mapping_sha256']
                and a.get('verified_nonlogical_pad_atoms')==b.get('verified_nonlogical_pad_atoms'),
                "independent actual documents/tool/pin/legacy identity changed")
        # A privately verified reference may predate the explicit lock on the
        # independent working locators; no geometry, UID, extent or pin change.
        if a.get("mechanical_locator_sources") or b.get("mechanical_locator_sources"):
            ma=a.get("mechanical_locator_sources",{});mb=b.get("mechanical_locator_sources",{})
            unlabel=lambda m:{r:{k:v for k,v in q.items() if k!="locked"} for r,q in m.items()}
            require(same(unlabel(ma),unlabel(mb)) and all(q["locked"] is True for q in mb.values()),
                    "reference/working mechanical identity differs or working locator unlocked")
        # Do not weaken to a comparison of pin counts or selected metadata.
        # Full actual exported component properties and rules must agree between
        # runs, excluding only the temporary native project's own projectId.
        for k in ('source','layout'):
            x,y=(decode(z[k]) if isinstance(z[k],str) else z[k] for z in (original_exports,current_exports))
            require(isinstance(x,dict) and isinstance(y,dict) and x.get('projectId') and y.get('projectId')
                    and same({t:v for t,v in x.items() if t!='projectId'},
                             {t:v for t,v in y.items() if t!='projectId'}),
                    "native export content/property/rule changed")
        require(same(ar['sch'],br['sch']) and same(ad,bd),"native schematic warnings or finding changed")
        old=ar['pcb']['violations'];new=br['pcb']['violations']
        target=lambda v:v.get('errorType')=='Netlist Error' and v.get('ruleName')=='Import Changes' \
            and v.get('obj1Type')=='Schematic Netlist' and v.get('obj2Type')=='PCB Netlist' \
            and v.get('obj1')=='' and v.get('layerIds')==[]
        nonopens=[v for v in new if v.get('errorType')!='No Connection']
        require(len(old)==1 and target(old[0]) and len(nonopens)==1 and target(nonopens[0])
                and same(old,nonopens) and ac['pcb']=={'Netlist Error':1}
                and set(bc['pcb'])<={'No Connection','Netlist Error'},
                "original/current must retain only the exact single inherited Import Changes plus current opens")
        return dict(schema='inherited-import-changes-diagnostic-v1',state='needs_review',
                    diagnostic_only=True,release_ready=False,manufacturing_approval=False,
                    limitation=HOLD,session_id=session_id,policy_sha256=policy_sha256,
                    original_binding=actual_a,current_binding=actual_b,
                    original_report_sha256=digest(original_report),
                    current_report_sha256=digest(current_report),
                    original_native_exports_sha256={k:a[k+'_export_sha256'] for k in ('schematic','pcb')},
                    current_native_exports_sha256={k:b[k+'_export_sha256'] for k in ('schematic','pcb')},
                    mapping_sha256=a['mapping_sha256'],
                    original_schematic_findings=ar['sch'],current_schematic_findings=br['sch'],
                    original_pcb_findings=old,current_pcb_findings=new,
                    original_native_summary=ac,current_native_summary=bc)
    except (KeyError,TypeError,AttributeError,OSError) as exc:
        raise ValueError("inherited Import Changes diagnostic: incomplete evidence") from exc
