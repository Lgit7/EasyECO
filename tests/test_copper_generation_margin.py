"""Synthetic copper-generation edge bounds; no native or manufacturing approval."""
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from shapely.geometry import box,Polygon
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import copper_generation_margin as m
import skill_copper_stage as copper
import power_copper
import skill_pipeline
from native import records,decode
from region_preview import path_commands
from transaction import binding


def row(t,i,o):
    return json.dumps({"type":t,"id":i})+"||"+json.dumps(o)+"|"


def safe_rule(name="test-default",state="DEFAULT",value=10,**kw):
    matrix=[[value]*n for n in list(range(1,12))+[11,12]]
    scope=dict(unit="mm",isForAll="ALL",safeSpacing=[dict(layerId=1,isOpen=True,content=matrix,columnNames=[])])
    scope.update(kw)
    return row("RULE",json.dumps(["RULE","SAFE",name]),dict(ruleState=state,ruleContext=scope))


def policy(**kw):
    p=dict(ground_nets=["GND"],width_mil=8,clearance_mil=8,
           copper_plan=dict(net="GND",layers=[1,2],edge_clearance_mm=.5,excluded_regions_mm=[],rationale="local synthetic fixture"))
    p.update(kw)
    return p


class BoundGuard(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.idx=self.root/"Synthetic.eprj3";self.idx.write_text("{}")
        self.board=self.root/"Synthetic.epcb2"
        self.create_board()
    def create_board(self,size=(12,8),rules=None,locked=False,missing=False,extra=()):
        data=[row("DOCHEAD","PCB",dict(docType="PCB",uuid="fixture"))]
        for l,typ in ((1,"TOP"),(2,"BOTTOM")):
            if missing and l==2:continue
            data.append(row("LAYER",json.dumps(["LAYER",l]),dict(layerId=l,layerType=typ,layerName=typ,use=True,locked=(locked and l==1))))
        data.extend(rules if rules is not None else [safe_rule(),safe_rule("test-other","NORMAL",11.811)])
        data+=list(extra)
        path=["R",0,0,size[0]/.0254,size[1]/.0254,0,0]
        data.append(row("POLY","outline",dict(partitionId="",groupId=0,netName="",layerId=11,width=10,path=path,locked=False,zIndex=-1,polyType="BOARD_OUTLINE")))
        self.board.write_text("\n".join(data)+"\n",encoding="utf8")
    def inspected(self,index):
        return self.idx,binding(self.idx),self.board,[]
    def derive(self,p,expect=None):
        before=binding(self.idx)
        with patch.object(m,'inspect_project',side_effect=self.inspected):
            eff,proof=m.derive(self.idx,p,before if expect is None else expect,"1"*64)
        self.assertEqual(binding(self.idx),before)
        return eff,proof
    def test_real_safe_matrix_bound_and_original_minimum_immutable(self):
        p=policy();orig=copy.deepcopy(p);g,proof=self.derive(p)
        self.assertEqual(p,orig);self.assertEqual(g["copper_plan"],p["copper_plan"])
        self.assertEqual(g["copper_generation_edge_mm"],.51)
        self.assertEqual(proof["conservative_native_safe_matrix_upper_bound_mm"],.2999994)
        self.assertEqual(proof["generation_margin_mm"],.01)
        self.assertEqual(proof["requested_edge_clearance_mm"],.5)
        self.assertFalse(proof["manufactured_clearance_verified"])
        self.assertEqual(proof["effective_policy_sha256"],m.digest(g))
        self.assertEqual(g, self.derive(g)[0])
    def test_native_bound_larger_and_limited_config_extra(self):
        self.create_board(rules=[safe_rule(value=21)])
        p=policy(copper_generation_margin_mm=.02)
        g,r=self.derive(p)
        self.assertEqual(g["copper_plan"]["edge_clearance_mm"],.5)
        self.assertEqual(r["conservative_native_safe_matrix_upper_bound_mm"],.5334)
        self.assertEqual(m.generation_edge_mm(g),.5534)
        for v in (0,.009,-.1,.051,True,float("inf")):
            with self.subTest(v=v),self.assertRaises(ValueError):self.derive(policy(copper_generation_margin_mm=v))
    def test_wrong_source_changed_profile_even_if_margin_still_same(self):
        g,r=self.derive(policy())
        with self.assertRaises(ValueError):self.derive(policy(),expect={"Synthetic.epcb2":"0"*64})
        self.create_board(rules=[safe_rule(value=12),safe_rule("test-other","NORMAL",11.811)])
        with self.assertRaisesRegex(ValueError,"profiles changed"):
            self.derive(g)
    def test_missing_unknown_or_unsupported_rule_fails_closed(self):
        for rules in ([],[safe_rule(state="NORMAL")],[safe_rule(isForAll="LAYER")],
                     [safe_rule(safeSpacing=[])],[safe_rule(unit="unknown")],
                     [safe_rule(safeSpacing=[dict(layerId=1,isOpen=True,content=[[5],[5,5]],columnNames=[])])]):
            self.create_board(rules=rules)
            with self.subTest(rules=rules),self.assertRaises(ValueError):self.derive(policy())
        self.create_board(extra=[row("RULE_SELECTOR",json.dumps(["RULE_SELECTOR",["NET","GND"]]),dict(ruleKeyValue={"SAFE":"unknown-bound"}))])
        with self.assertRaises(ValueError):self.derive(policy())
        for opts in (dict(locked=True),dict(missing=True)):
            self.create_board(**opts)
            with self.subTest(opts=opts),self.assertRaises(ValueError):self.derive(policy())
    def test_legacy_no_plan_keeps_legacy_geometry_estimate_and_no_receipt(self):
        out,r=self.derive(dict(ground_nets=["GND"]))
        self.assertEqual(out,dict(ground_nets=["GND"]));self.assertIsNone(r)
        self.assertEqual(m.generation_edge_mm(out),.5)
        with self.assertRaises(ValueError):self.derive(dict(ground_nets=["GND","AGND"],copper_generation_margin_mm=.01))
    def test_outer_generation_on_various_frames_and_holes(self):
        p=policy()
        for frame in (box(0,0,31,19),box(-5,2,5,12),box(-20,-10,-15,-3)):
            g=m.outer_generation_region(frame,p)
            self.assertAlmostEqual(g.distance(frame.boundary),.51,places=8)
            self.assertTrue(frame.covers(g))
        a=box(0,0,12,8);hole=box(3,2,5,4);physical=a.difference(hole)
        g=m.outer_generation_region(physical,p)
        self.assertEqual(g,a.buffer(-.51,join_style=2))
        # Outer guard does not expand internal exclusion/milled hole.
        self.assertTrue(g.difference(hole).equals(g.intersection(physical)))
        irregular=Polygon([(0,0),(6,0),(5,4),(0,4)])
        with self.assertRaises(ValueError):m.outer_generation_region(irregular,p)
        with self.assertRaises(ValueError):m.outer_generation_region(box(0,0,1,1),p)
    def test_new_ground_regions_both_layers_and_explicit_exclusion_unchanged(self):
        p=policy();p["copper_plan"]["excluded_regions_mm"]=[dict(layer=2,bounds_mm=[-1,-5,2,-3],reason="synthetic existing edge-connected exclusion")]
        before=copy.deepcopy(p)
        with patch.object(m,'inspect_project',side_effect=self.inspected),\
             patch.object(copper,'inspect_project',side_effect=self.inspected),\
             patch.object(copper,'read',return_value={'parts':{'a':{'pins':{'1':'GND'}},'b':{'pins':{'1':'GND'}}}}),\
             patch.object(power_copper,'inspect_project',side_effect=self.inspected):
            action,regions,model=copper.plan_regions(self.idx,p)
        self.assertEqual(action,"create");self.assertEqual(p,before)
        self.assertEqual(len(regions),2)
        self.assertEqual(model["copper_generation_guard"]["generation_edge_mm"],.51)
        outer=box(0,-8,12,0);guard=outer.buffer(-.51,join_style=2)
        geom={r["layer"]:copper.geom_commands(path_commands(r["path"])) for r in regions}
        for layer in (1,2):
            expected=guard if layer==1 else guard.difference(box(-1,-5,2,-3))
            if layer==1:
                self.assertTrue(expected.covers(geom[layer]))
                self.assertLess(expected.area-geom[layer].area,.001)
                self.assertGreaterEqual(geom[layer].distance(outer.boundary),.51)
            else:
                self.assertLess(geom[layer].symmetric_difference(expected).area,1e-10)
                self.assertAlmostEqual(geom[layer].distance(outer.boundary),.51,places=8)
        self.assertEqual([v["layer"] for v in model["ground_generation_grid"]],[1])
    def test_fixed_existing_definition_is_never_moved_to_gain_margin(self):
        p=policy();outer=box(0,0,10,6)
        for edge,locked in ((.5,False),(.6,True),(.52,False)):
            shape=outer.buffer(-edge,join_style=2)
            pts=list(shape.exterior.coords);path=[pts[0][0]/.0254,pts[0][1]/.0254,"L"]+[v/.0254 for xy in pts[1:] for v in xy]
            item=dict(category="pour",id="fixed",net="GND",layer=1,ignored_paths=0,locked=locked,groups=[dict(paths=[path_commands(path)])])
            model={"objects":[item],"copper_layers":[1,2]}
            with patch.object(copper,'inspect_project',return_value=(self.idx,{},self.board,[])),\
                 patch.object(copper,'region_model',return_value=(model,outer)),\
                 patch.object(copper,'read',return_value={'parts':{}}):
                if edge==.52:
                    action,regions,_=copper._legacy_plan_regions(self.idx,p)
                    self.assertEqual(action,"rebuild");self.assertEqual(regions,[])
                else:
                    with self.assertRaises(ValueError):copper._legacy_plan_regions(self.idx,p)
            self.assertEqual(item["groups"][0]["paths"][0],path_commands(path))
    def fixed_contour(self,commands,outer):
        item=dict(category="pour",id="fixed",net="GND",layer=1,ignored_paths=0,locked=False,groups=[dict(paths=[commands])])
        model={"objects":[item],"copper_layers":[1,2]}
        with patch.object(copper,'inspect_project',return_value=(self.idx,{},self.board,[])),\
             patch.object(copper,'region_model',return_value=(model,outer)),\
             patch.object(copper,'read',return_value={'parts':{}}):
            return copper._legacy_plan_regions(self.idx,policy())

    def test_existing_arc_sample_underestimates_true_guard_extremum(self):
        import math
        outer=box(0,0,10,6);guard=outer.buffer(-.51,join_style=2)
        center=(7.49003,3.);r=2.
        def point(deg):
            return [(center[0]+r*math.cos(math.radians(deg)))/.0254,
                    (center[1]+r*math.sin(math.radians(deg)))/.0254]
        # The true arc crosses the generation guard by 30nm, but
        # tessellation with the existing preview path falls entirely inside.
        raw=[*point(-87),"ARC",173,*point(86),"L",*point(-87)]
        commands=path_commands(raw)
        self.assertGreater(center[0]+r,guard.bounds[2])
        self.assertTrue(guard.covers(copper.geom_commands(commands)))
        before=copy.deepcopy(commands)
        with self.assertRaisesRegex(ValueError,"curve|unsupported"):
            self.fixed_contour(commands,outer)
        self.assertEqual(commands,before)

    def test_fixed_exact_straight_contours_or_hold_without_approximation(self):
        outer=box(0,0,10,6)
        for left,accepted in ((.52,True),(.51,True),(.50999,False)):
            path=["R",left/.0254,5.4/.0254,5/.0254,3/.0254,0,0]
            commands=path_commands(path)
            before=copy.deepcopy(commands)
            if accepted:
                action,regions,_=self.fixed_contour(commands,outer)
                self.assertEqual((action,regions),("rebuild",[]))
            else:
                with self.assertRaisesRegex(ValueError,"positive outer generation margin"):
                    self.fixed_contour(commands,outer)
            self.assertEqual(commands,before)
        # A curved shape may be perfectly inside the board, but the
        # supported straight-only guard must not award exact proof to it.
        unsupported=[
            path_commands(["CIRCLE",4/.0254,3/.0254,1/.0254]),
            path_commands(["R",1/.0254,5/.0254,3/.0254,2/.0254,0,.2/.0254]),
            [["M",40,40],["L",200,40],["L",200,100],["L",40,100],["FUTURE"],["Z"]],
        ]
        for commands in unsupported:
            with self.subTest(commands=commands),self.assertRaisesRegex(ValueError,"curve|unsupported"):
                self.fixed_contour(commands,outer)

    def test_actual_cam_comparison_preserves_original_requested_limit_and_raw_gap(self):
        p=policy(copper_generation_edge_mm=.51)
        outline=box(0,0,8,8);zero=Polygon()
        diagram={"reference_projection":{"SIGNAL":{"length_mm":2.,"opposite_ground_projection_mm":1.,"uncovered_mm":1.}}}
        # The .505mm region is inside the ACTUAL requested .5 rule but
        # outside the prospective .51 guard. CAM comparison must keep .5,
        # while a .499mm actual edge still has positive forbidden area.
        for left in (.505,.499):
            added=box(left,2,1.,3.)
            before=(copy.deepcopy(diagram),{1:zero,2:zero},{1:zero,2:zero},{1:zero,2:zero},{})
            after=(copy.deepcopy(diagram),{1:added,2:zero},{1:added,2:zero},{1:zero,2:zero},{})
            with patch.object(copper,'inspect_project',return_value=(self.idx,{},self.board,[])),\
                 patch.object(copper,'region_model',return_value=({},outline)),\
                 patch.object(copper,'cam_capture',side_effect=[before,after]):
                out=copper.cam_compare("s","t","before","after",p)
            forbidden=out["after"]["delta"]["1"]["outside_allowed_mm2"]
            self.assertEqual(forbidden==0,left==.505)
            self.assertEqual(out["after"]["reference_projection"],diagram["reference_projection"])
    def test_power_corridor_retains_anchors_and_internal_rules_or_blocks(self):
        # Actual prospective power_specs uses same outer guard, preserves
        # original internal mill/exclusion distance, never moves anchor/path.
        from rail_bank import envelope
        outer=box(0,0,10,6);hole=box(5,4,6,5);outline=outer.difference(hole)
        p=policy(power_copper_plan=[dict(net="VDD3V3",layer=1,width_mm=1.,
             min_neck_mm=.45,anchors=[["H1","1"],["H2","1"]],rationale="synthetic rail")])
        keepouts=[dict(layer=1,flags=["POUR"],bounds_mm=[8,4,9,5])]
        for first in (2.,.505):
            centres=[(first,2.),(8.,2.)]
            rows=[("LINE","line",dict(netName="VDD3V3",layerId=1,startX=first/.0254,startY=2/.0254,endX=8/.0254,endY=2/.0254,width=20))]
            parts={'parts':{ref:dict(pins={'1':'VDD3V3'}) for ref in ('H1','H2')}}
            vis=dict(missing_footprints=[],omitted=[],pads=[dict(ref=ref,pin='1',net="VDD3V3",known=True,layer=12,
                     x=0.,y=0.,instance=dict(layer=1,x=x/.0254,y=y/.0254,angle=0)) for ref,(x,y) in zip(('H1','H2'),centres)])
            with patch.object(power_copper,'inspect_project',return_value=(self.idx,{},self.board,[])),                 patch.object(power_copper,'records',return_value=rows),patch.object(power_copper,'read',return_value=parts),                 patch.object(power_copper,'collect_visual',return_value=(vis,{})),                 patch.object(power_copper,'collect_regions',return_value={'copper_layers':[1,2]}),                 patch('power_bank_realization.prepared_bank_report',return_value=None),patch('rail_bank.envelope',wraps=envelope) as e:
                if first<.51:
                    with self.assertRaises(ValueError):power_copper.power_specs(self.idx,p,outline,keepouts)
                else:
                    specs,proof=power_copper.power_specs(self.idx,p,outline,keepouts)
                    self.assertEqual([tuple(a['xy']) for a in proof[0]['anchors']],centres)
                    self.assertEqual(len(specs),1)
                    expected=outline.buffer(-.5,join_style=2).intersection(outer.buffer(-.51,join_style=2)).difference(box(8,4,9,5))
                    self.assertTrue(e.call_args.args[3].equals(expected))
                    self.assertEqual(proof[0]['min_neck_mm'],.45)
    def test_policy_loader_cannot_supply_internal_generation_authority(self):
        p=policy()
        file=self.root/"policy.json"
        parts={'parts':{'H':{'pins':{'1':'GND'}}}}
        with patch.object(skill_pipeline,"read",return_value=parts):
            for k in ("copper_generation_edge_mm","copper_generation_rule_sha256","effective_copper_generation_guard"):
                file.write_text(json.dumps(dict(p,**{k:"forged"})),encoding="utf8")
                with self.assertRaises(ValueError):skill_pipeline.policy_load(file,self.idx)
            good=policy(copper_generation_margin_mm=.02)
            file.write_text(json.dumps(good),encoding="utf8")
            out,raw=skill_pipeline.policy_load(file,self.idx)
            self.assertEqual(raw,hashlib.sha256(file.read_bytes()).hexdigest())
            self.assertEqual(out["copper_plan"]["edge_clearance_mm"],.5)
        eff,_=self.derive(p)
        self.assertEqual(skill_pipeline.layout_rules(eff)["copper_generation_edge_mm"],.51)
        self.assertEqual(skill_pipeline.layout_rules(eff)["copper_plan"]["edge_clearance_mm"],.5)

if __name__=='__main__':
    unittest.main(verbosity=2)
