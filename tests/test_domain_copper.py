import argparse,sys,unittest,copy
from pathlib import Path
from unittest.mock import patch
from shapely.geometry import box
p=argparse.ArgumentParser();p.add_argument("--app",required=True);o=p.parse_args();sys.path.insert(0,o.app)
from domain_copper import build
from skill_copper_stage import geom_commands

def fix():
    outline=box(0,0,20,10)
    zones=[dict(kind="allowed_zone",rect_mm=[0,0,8,10],layers=[1,2],label="A",nets=["AGND","A"]),dict(kind="allowed_zone",rect_mm=[12,0,20,10],layers=[1,2],label="B",nets=["GND","B"])]
    policy=dict(ground_nets=["AGND","GND"],zones=zones,edge_mm=.5,mechanical_keepouts=[dict(kind="keepout",rect_mm=[8,0,12,10],layers=[1,2],label="gap")])
    x,y,w,h=8/.0254,10/.0254,4/.0254,10/.0254
    model=dict(copper_layers=[1,2],objects=[dict(category="keepout",source_type="REGION",id=f"id{l}",layer=l,net="",locked=True,prohibit_types=["TRACK","VIA","COPPER","FILL"],ignored_paths=0,groups=[{"paths":[[["R",x,y,w,h,0]]]}]) for l in (1,2)])
    return policy,model,outline
class TestDomain(unittest.TestCase):
    def check(self,a,m,o):
        parts={"U1":{"pins":{"1":"AGND","2":"A"}},"U2":{"pins":{"1":"GND","2":"B"}}}
        with patch("domain_copper.read",return_value={"parts":parts}):
            return build(None,a,m,o,geom_commands)
    def test_separate_explicit(self):
        p,m,o=fix();d,n,b,r,ids=self.check(p,m,o)
        self.assertEqual(set(n.items()),{("A","AGND"),("AGND","AGND"),("B","GND"),("GND","GND")})
        self.assertEqual(len(r),4);self.assertEqual(set(r0["net"] for r0 in r),{"AGND","GND"})
        self.assertEqual(len(ids),2)
        self.assertFalse(d["AGND"]["inner"].intersects(d["GND"]["inner"]))
    def test_overlap(self):
        p,m,o=fix();p["zones"][1]["rect_mm"][0]=7
        with self.assertRaises(ValueError):self.check(p,m,o)
    def test_missing_barrier(self):
        p,m,o=fix();m["objects"].pop()
        with self.assertRaises(ValueError):self.check(p,m,o)
    def test_wrong_barrier_layer(self):
        p,m,o=fix();m["objects"][1]["layer"]=1
        with self.assertRaises(ValueError):self.check(p,m,o)
    def test_unlocked_barrier(self):
        p,m,o=fix();m["objects"][1]["locked"]=False
        with self.assertRaises(ValueError):self.check(p,m,o)
    def test_missing_prohibition(self):
        p,m,o=fix();m["objects"][0]["prohibit_types"].remove("COPPER")
        with self.assertRaises(ValueError):self.check(p,m,o)
    def test_missing_net(self):
        p,m,o=fix();p["zones"][0]["nets"].remove("A")
        with self.assertRaises(ValueError):self.check(p,m,o)
    def test_reference_overlap(self):
        p,m,o=fix();p["zones"][0]["nets"].append("GND")
        with self.assertRaises(ValueError):self.check(p,m,o)
    def test_other_power_plan_unsafe(self):
        p,m,o=fix();p["power_copper_plan"]=[{}]
        with self.assertRaises(ValueError):self.check(p,m,o)
    def test_foreign_native_fill(self):
        p,m,o=fix();m["objects"].append({"category":"fill","source_type":"FILL"})
        with self.assertRaises(ValueError):self.check(p,m,o)
    def test_board_margin(self):
        p,m,o=fix();p["edge_mm"]=False
        with self.assertRaises(ValueError):self.check(p,m,o)
    def test_same_domain_projection_not_host_ground(self):
        from domain_copper import projection
        rows=[("LINE","a",dict(netName="A",layerId=1,startX=0,startY=0,endX=100,endY=0)),
              ("LINE","b",dict(netName="B",layerId=1,startX=0,startY=0,endX=100,endY=0))]
        # A gets only the AGND shape, regardless of overlapping host GND.
        geom={("AGND",2):box(0,-1,1,1),("GND",2):box(0,-1,2.54,1)}
        with patch("domain_copper.inspect_project",return_value=(None,None,None,None)),patch("domain_copper.records",return_value=rows):
            r=projection(None,["A","B"],{"A":"AGND","B":"GND"},geom)
        self.assertAlmostEqual(r["A"]["uncovered_mm"],1.54)
        self.assertEqual(r["A"]["reference_ground"],"AGND")
        self.assertAlmostEqual(r["B"]["uncovered_mm"],0)
    def test_complete_cam_rejects_cross_domain_short(self):
        from domain_copper import replay
        from shapely.geometry import Polygon
        p,m,o=fix()
        fakeparts={"U1":{"pins":{"1":"AGND","2":"A"}},"U2":{"pins":{"1":"GND","2":"B"}}}
        atoms={("AGND",l):box(1,1,2,2) for l in (1,2)}
        atoms.update({("A",l):box(3,1,4,2) for l in (1,2)})
        atoms.update({("GND",l):box(13,1,14,2) for l in (1,2)})
        atoms.update({("B",l):box(15,1,16,2) for l in (1,2)})
        # Models the upstream actual graph report refusing a galvanic bridge.
        def capture(*args,**kw):return dict(shorts=[["AGND","GND"]],splits={}),{1:Polygon(),2:Polygon()},None,{1:Polygon(),2:Polygon()},atoms
        _,candidate,_=self.cached_fixture()
        with patch("domain_copper.read",return_value={"parts":fakeparts}),patch("domain_copper.inspect_project",side_effect=[(None,None,"source",None),(None,None,"candidate",None)]):
            with self.assertRaisesRegex(ValueError,"cross-domain short"):
                replay(None,None,None,None,p,region_model=lambda path: (m if path=="source" else candidate,o),geom_commands=geom_commands,cam_capture=capture)
    def test_domain_pose_crosses_only_body(self):
        from domain_layout import limits,legal
        d={"zones":{"AGND":(0,0,8,10),"GND":(12,0,20,10)},"owners":{"A":"AGND","B":"GND"}}
        q={"pads":[{"net":"A","box":(-5,-1,-4,1)},{"net":"B","box":(4,-1,5,1)}]}
        self.assertEqual(limits(d,q,.5),(8.5,1.5,11.5,8.5))
        self.assertTrue(legal(d,q,(10,5,0),.5))
        self.assertFalse(legal(d,q,(11.8,5,0),.5))
    def test_domain_pose_swapped_pin_domains_rejected(self):
        from domain_layout import limits
        d={"zones":{"AGND":(0,0,8,10),"GND":(12,0,20,10)},"owners":{"A":"AGND","B":"GND"}}
        q={"pads":[{"net":"B","box":(-5,-1,-4,1)},{"net":"A","box":(4,-1,5,1)}]}
        self.assertIsNone(limits(d,q,.5))
    def test_domain_pose_unbound_net(self):
        from domain_layout import limits
        d={"zones":{"AGND":(0,0,8,10)},"owners":{"A":"AGND"}}
        self.assertIsNone(limits(d,{"pads":[{"net":"unowned","box":(-1,-1,1,1)}]},.5))
    def test_unsupported_critical_arc_refuses_projection(self):
        from domain_copper import projection
        rows=[("ARC","a",{"netName":"A","layerId":1})]
        with patch("domain_copper.inspect_project",return_value=(None,None,None,None)),patch("domain_copper.records",return_value=rows):
            with self.assertRaisesRegex(ValueError,"critical ARC"):
                projection(None,["A"],{"A":"AGND"},{})
    def cached_fixture(self):
        p,m,o=fix();m["missing_cache"]=[];m["omitted"]=[]
        for l in (1,2):
            for net,x in (("AGND",0.5),("GND",12.5)):
                name=f"EasyECO_DOMAIN_{net}_{l}";ident=f"def_{net}_{l}"
                path=[["R",x/.0254,9.5/.0254,7/.0254,9/.0254,0]]
                m["objects"] += [dict(category="pour",id=ident,net=net,layer=l,name=name,ignored_paths=0,keep_island=False,groups=[{"paths":[path]}]),
                                 dict(category="cached",source_type="POURED",id="cache_"+ident,parent_id=ident,net=net,layer=l,name=name,group_count=1,paths_count=2,groups=[{"paths":[[1],[2]]}])]
        return p,m,o
    def cached_check(self,p,m,o):
        parts={"U1":{"pins":{"1":"AGND","2":"A"}},"U2":{"pins":{"1":"GND","2":"B"}}}
        with patch("domain_copper.read",return_value={"parts":parts}):
            return build(None,p,m,o,geom_commands,allow_pours=True)
    def test_real_cache_schema_without_ignored_paths_field(self):
        p,m,o=self.cached_fixture();self.assertTrue(self.cached_check(p,m,o))
    def test_cache_foreign_parent(self):
        p,m,o=self.cached_fixture();m["objects"][-1]["parent_id"]="unknown"
        with self.assertRaises(ValueError):self.cached_check(p,m,o)
    def test_cache_mismatched_layer(self):
        p,m,o=self.cached_fixture();m["objects"][-1]["layer"]=1
        with self.assertRaises(ValueError):self.cached_check(p,m,o)
    def test_cache_group_count_inconsistent(self):
        p,m,o=self.cached_fixture();m["objects"][-1]["paths_count"]=1
        with self.assertRaises(ValueError):self.cached_check(p,m,o)
    def test_cache_definition_missing(self):
        p,m,o=self.cached_fixture();m["objects"].pop()
        with self.assertRaises(ValueError):self.cached_check(p,m,o)
if __name__=="__main__":unittest.main(argv=[sys.argv[0]],verbosity=2)
