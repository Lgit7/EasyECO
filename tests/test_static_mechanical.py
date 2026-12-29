"""Synthetic paired NPTH / fixed-axis static geometry; not CAM or release proof."""
import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from static_mechanical import *

def fixture():
    pad=dict(locked=True,layerId=12,plated=False,netName="",num="",hole={"holeType":"ROUND","width":100.,"height":100.},
        defaultPad={"padType":"ELLIPSE","width":100.,"height":100.},centerX=160.,centerY=160.,specialPad=[],padOffsetX=0,padOffsetY=0,topSolderExpansion=0,bottomSolderExpansion=0,topPasteExpansion=-100.,bottomPasteExpansion=-100.)
    region=dict(locked=True,regionType="PROHIBIT",prohibitType=["COPPER"],layerId=1,path=[["R",50.,270.,220.,220.,0,0]])
    rows=[("PAD","npth",pad),("REGION","r1",region),("REGION","r2",dict(region,layerId=2)),("POLY","board",dict(polyType="BOARD_OUTLINE",path=["R",0.,1000.,1000.,1000.,0,0])),
          ("COMPONENT","sensor",dict(locked=True,x=500.,y=500.,angle=0,layerId=1,groupId=0)),("ATTR","d",dict(key="Designator",value="U1",parentId="sensor",locked=True))]
    return rows
class FixedMechanical(unittest.TestCase):
    def test_positive_exact_pair(self):
        r=fixture();k,boxes=objects(r,(0,0,1000,1000));self.assertEqual(len(k),3);self.assertEqual(len(boxes),1);self.assertEqual(route_keepouts(boxes)[0]["layers"],[1,2]);assert_preserved(r,copy.deepcopy(r),"layout")
    def test_unrecognized_pad_or_region_not_allowed(self):
        rows=fixture()
        for kind in ("PAD","REGION"):
            new=copy.deepcopy(rows);v=copy.deepcopy(next(o for t,i,o in rows if t==kind));v["locked"]=False;new.append((kind,"unexpected",v))
            with self.assertRaises(ValueError):assert_preserved(rows,new,"layout")
    def test_original_geometry_or_identity_changes_rejected(self):
        r=fixture()
        for i,key,value in [(0,"plated",True),(1,"prohibitType",["TRACK"]),(2,"locked",False),(4,"x",501)]:
            new=copy.deepcopy(r);new[i][2][key]=value
            with self.assertRaises(ValueError):assert_preserved(r,new,"route")
        with self.assertRaises(ValueError):assert_preserved(r,r[:1]+r[2:],"layout")
    def test_frame_outside_rejected(self):
        with self.assertRaises(ValueError):objects(fixture(),(100,100,1000,1000))
    def rule(self):
        p={"U1":{"x":500.,"y":500.,"layerId":1}}
        binding=dict(ref="U1",footprint="fixture",center_mm=[500*MM,500*MM],radius_mm=3.,tolerance_mm=.05,evidence="synthetic mechanical fixture")
        return p,binding
    def test_explicit_axis_and_locked_binding(self):
        p,b=self.rule();locked=locked_refs(fixture());self.assertEqual(locked,{"U1"})
        axis=axis_binding(b,p,{"U1":"fixture"},locked,(0,0,1000,1000))
        self.assertTrue(axis_body_issue(axis,"C1",(480,480,510,510)));self.assertFalse(axis_body_issue(axis,"U1",(480,480,510,510)));self.assertFalse(axis_body_issue(axis,"C1",(800,800,900,900)))
    def test_wrong_axis_policy_rejected(self):
        p,b=self.rule()
        for key,value in [("ref","C1"),("footprint","other"),("center_mm",[1.,1.]),("radius_mm",0),("tolerance_mm",.5),("evidence","")]:
            with self.assertRaises(ValueError):axis_binding(dict(b,**{key:value}),p,{"U1":"fixture"},{"U1"},(0,0,1000,1000))
        with self.assertRaises(ValueError):axis_binding(b,p,{"U1":"fixture"},set(),(0,0,1000,1000))
    def test_no_inferred_axis_when_missing(self):self.assertIsNone(axis_binding(None,{}, {},set(),None))
    def test_copper_added_region_needs_existing_stage_gate(self):
        r=fixture();v=dict(r[1][2],locked=False);after=copy.deepcopy(r)+[("REGION","new-unrecognized",v)]
        # This test only isolates the helper policy: copper's separate evidence
        # gate must still verify every new region; no stage approval here.
        assert_preserved(r,after,"copper")
if __name__=="__main__":unittest.main(verbosity=2)
