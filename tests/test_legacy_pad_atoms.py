"""Generic synthetic legacy nonlogical atom identity tests.
No original reference PCB or coordinates are part of these fixtures.
"""
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'app'))
sys.path.insert(1,str(ROOT))
from native import read,digest
from legacy_pad_atoms import verified_receipt,NONLOGICAL_LAYERS
import native_authority as NA

def row(tag,ident,body):
    return [tag,ident,body]
def key(layer):
    return json.dumps(["LAYER",layer],separators=(",",":"))
def pn(parent,pin,atom):
    return json.dumps(["PAD_NET",parent,pin,atom],separators=(",",":"))
def doc(kind,uuid):
    return row("DOCHEAD","head",{"docType":kind,"uuid":uuid})
def layer(z,role=None):
    return row("LAYER",key(z),{"layerType":role or NONLOGICAL_LAYERS[z]})
def physical_pad(num):
    return {"layerId":1,"num":num,"defaultPad":{"padType":"RECT","width":30,"height":30},
            "centerX":10,"centerY":20,"padAngle":0,"plated":False}
def poly(layer=3):
    return {"groupId":0,"layerId":layer,"locked":False,"netName":"","path":[0,0,"L",10,0],
            "width":1,"zIndex":1,"polyType":"NORMAL"}
def fill(layer=7):
    return {"groupId":0,"layerId":layer,"locked":False,"netName":"","path":[["CIRCLE",0,0,5]],
            "width":.2,"zIndex":1,"fillStyle":"SOLID","isBridgingCopper":False,"networkList":[],"refs":[]}
def extra():
    return {"partitionId":"","padNet":"","padLen":0}
def fixture():
    return [doc("PCB","test-board"),
       layer(3),layer(7),
       row("COMPONENT","e1",{"x":100,"y":100,"angle":0,"layerId":1}),
       row("ATTR","e2",{"parentId":"e1","key":"Designator","value":"IC7"}),
       row("ATTR","e3",{"parentId":"e1","key":"Footprint","value":"synthetic-fp"}),
       row("ATTR","e4",{"parentId":"e1","key":"Unique ID","value":"unit-42"}),
       row("PAD_NET",pn("e1","1","e10"),{"padNet":"SIG"}),
       row("PAD_NET",pn("e1","","e20"),extra()),
       row("PAD_NET",pn("e1","","e21"),extra()),
       doc("FOOTPRINT","synthetic-fp"),layer(3),layer(7),
       row("PAD","e10",physical_pad("1")),row("POLY","e20",poly()),row("FILL","e21",fill())]
def dump_rows(file,rows,append=False):
    with file.open("a" if append else "w",encoding="utf-8",newline="\n") as out:
        for t,i,o in rows:
            out.write(json.dumps({"type":t,"id":i})+"||"+json.dumps(o)+"|\n")
def reqproof(legacy):
    p={"passed":True,"kind":"fresh native JLCEDA connectivity only","differences":[],
       "design_files":{"pcb/one.epcb2":"test"},"reopened_files":{"pcb/one.epcb2":"test"},"tool":{},
       "mapping_sha256":"a"*64,"schematic_export_sha256":"b"*64,"pcb_export_sha256":"c"*64,
       "documents":{},"matched_pins":1,"schematic_parts":1,"pcb_parts":1,"resolved_local_issues":[]}
    if legacy is not None:p["verified_nonlogical_pad_atoms"]=legacy
    return p

class LegacyPadAtoms(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file=Path(self.tmp.name)/"one.epcb2"

    def load(self,rows):
        dump_rows(self.file,rows)
        return read(self.file)

    def invalid(self,rows):
        q=self.load(rows)
        self.assertEqual(q["unnumbered_pad_atoms"]["count"],2)
        self.assertIsNone(verified_receipt(q))
        self.assertNotIn("verified_nonlogical_pad_atoms",q)
        self.assertIn("classification_error",q["unnumbered_pad_atoms"])
        with patch("pcb_review.inspect_project",return_value=(self.file,{},self.file,[])):
            with self.assertRaisesRegex(ValueError,"unresolved unnumbered logical pad atoms"):
                NA.saved_identity(self.file)

    def test_verified_nonlogical_no_mutation_and_no_nc(self):
        r=fixture();b=self.load(r);sha=hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.assertEqual(b["parts"]["IC7"]["pins"],{"1":"SIG"})
        p=verified_receipt(b)
        self.assertIsNotNone(p);self.assertEqual(p["count"],2)
        self.assertEqual(p["record_digest"],b["unnumbered_pad_atoms"]["digest"])
        self.assertEqual(p["type_counts"],{"POLY":1,"FILL":1})
        self.assertEqual(p["layer_counts"],{"3:TOP_SILK":1,"7:TOP_PASTE_MASK":1})
        self.assertEqual(len(p["binding_digest"]),64)
        with patch("pcb_review.inspect_project",return_value=(self.file,{},self.file,[])):
            ident,fallback=NA.saved_identity(self.file)
            self.assertEqual(ident["IC7"]["pins"],{"1":"SIG"})
            self.assertEqual(fallback,{})
        self.assertEqual(read(self.file),b)
        self.assertEqual(hashlib.sha256(self.file.read_bytes()).hexdigest(),sha)

    def test_missing_wrong_footprint_duplicate_footprint_and_atom(self):
        for mutant in ("missing","other_footprint","wrong_attr","duplicate_doc","duplicate_atom","deleted_then_live"):
            with self.subTest(mutant=mutant):
                r=fixture()
                if mutant=="missing":r.pop(-2)
                elif mutant=="other_footprint":
                    item=r.pop(-2);r.extend([doc("FOOTPRINT","foreign"),layer(3),item])
                elif mutant=="wrong_attr":r[5][2]["value"]="other"
                elif mutant=="duplicate_doc":r.append(doc("FOOTPRINT","synthetic-fp"))
                elif mutant=="duplicate_atom":r.append(deepcopy(r[-2]))
                elif mutant=="deleted_then_live":r.insert(-2,row("POLY","e20",""))
                self.invalid(r)

    def test_unsupported_electrical_and_unknown_atom_types_not_ignored(self):
        for tag in ("PAD","VIA","HOLE","LINE","UNKNOWN"):
            with self.subTest(tag=tag):
                r=fixture();r[-2][0]=tag;self.invalid(r)
        for z in (1,2,12,15,33,99):
            with self.subTest(z=z):
                r=fixture();r[-2][2]["layerId"]=z;self.invalid(r)

    def test_actual_layer_declarations_both_domains_strict(self):
        for mutation in ("pcb_role","fp_role","duplicate_pcb","duplicate_fp","missing_pcb","missing_fp","conflicting_layer_id"):
            with self.subTest(mutation=mutation):
                r=fixture()
                if mutation=="pcb_role":r[1][2]["layerType"]="TOP"
                elif mutation=="fp_role":r[11][2]["layerType"]="SIGNAL"
                elif mutation=="duplicate_pcb":r.insert(1,layer(3))
                elif mutation=="duplicate_fp":r.insert(11,layer(3))
                elif mutation=="missing_pcb":r.pop(1)
                elif mutation=="missing_fp":r.pop(11)
                elif mutation=="conflicting_layer_id":r[1][2]["layerId"]=1
                self.invalid(r)

    def test_reject_named_or_unknown_assignment_and_graphic_fields(self):
        for mutation in ("graphic_net","body_path","bridging","network_list","refs","unknown_field","pad_length","partition","assignment_unknown"):
            with self.subTest(mutation=mutation):
                r=fixture()
                if mutation=="graphic_net":r[-2][2]["netName"]="SUPPLY"
                elif mutation=="body_path":r[-2][2]["path"]=[]
                elif mutation=="bridging":r[-1][2]["isBridgingCopper"]=True
                elif mutation=="network_list":r[-1][2]["networkList"]=["SIG"]
                elif mutation=="refs":r[-1][2]["refs"]=["unknown"]
                elif mutation=="unknown_field":r[-2][2]["holeDiameter"]=3
                elif mutation=="pad_length":r[8][2]["padLen"]=1
                elif mutation=="partition":r[8][2]["partitionId"]="foreign"
                elif mutation=="assignment_unknown":r[8][2]["unknown"]=False
                self.invalid(r)
        r=fixture();r[8][2]["padNet"]="VDD"
        with self.assertRaisesRegex(ValueError,"unnumbered PAD_NET has unknown or named net"):
            self.load(r)

    def test_duplicate_conflicting_physical_or_malformed_numbered_identity(self):
        for mutation in ("same_physical_numbered","malformed_numbered"):
            with self.subTest(mutation=mutation):
                r=fixture()
                i=pn("e1","2","e20") if mutation=="same_physical_numbered" else json.dumps(["PAD_NET","e1","2"])
                r.insert(8,row("PAD_NET",i,{"padNet":"SIG"}))
                self.invalid(r)

    def test_crosscheck_exposes_verified_receipt_not_waiver(self):
        root=Path(self.tmp.name)/"pair"
        shutil.copytree(ROOT/'examples'/'pair',root)
        idx=root/'pair.eprj3';board=root/'pcb'/'board.epcb2'
        addition=[layer(3),row("PAD_NET",pn("J1","","e90"),extra()),
                  doc("FOOTPRINT","pkg-J1"),layer(3),row("POLY","e90",poly())]
        data=board.read_bytes()
        dump_rows(board,addition,append=True)
        from crosscheck import audit
        a=audit(idx);self.assertTrue(a["passed"]);self.assertEqual(a["summary"]["matched_pins"],4)
        self.assertEqual(a["verified_nonlogical_pad_atoms"]["count"],1)
        from easyeco import plan
        # General pin-permutation edits still retain legacy restrictions.
        with self.assertRaisesRegex(ValueError,"legacy unnumbered"):
            plan(read(idx),"J1",{"1":"2","2":"1"})
        board.write_bytes(data)
        addition[-1][2]["layerId"]=1
        dump_rows(board,addition,append=True)
        a=audit(idx);self.assertFalse(a["passed"]);self.assertNotIn("verified_nonlogical_pad_atoms",a)
        self.assertTrue(any("legacy unnumbered" in x["issue"] for x in a["issues"]))

    def test_authority_fresh_proof_bound_and_no_silent_graphic_deletion(self):
        b=self.load(fixture());legacy=verified_receipt(b);proof=reqproof(legacy)
        with patch.object(NA,"binding",return_value=proof["design_files"]),patch.object(NA,"_tool_valid",return_value=True):
            self.assertEqual(NA.require_current(self.file,proof),proof)
            for other in [None,dict(legacy,binding_digest="f"*64)]:
                with self.assertRaisesRegex(ValueError,"legacy nonlogical footprint proof"):
                    NA.require_current(self.file,reqproof(other))
        changed=deepcopy(proof);changed["verified_nonlogical_pad_atoms"]["binding_digest"]="b"*64
        with patch.object(NA,"require_current",side_effect=[proof,changed]):
            with self.assertRaisesRegex(ValueError,"legacy nonlogical records or footprint graphics changed"):
                NA.require_pair(self.file,self.file,{"native_authority":proof},{"native_authority":changed})

if __name__=="__main__":unittest.main()
