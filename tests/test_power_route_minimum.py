"""Synthetic native record/width linkage regression, not CAM approval."""
from copy import deepcopy
import hashlib,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
from shapely.geometry import Point
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import power_route_minimum as m
import skill_pipeline as pipeline
from native import read as native_read
from transaction import binding
from directed_paths import compile_paths

def row(t,i,o):return json.dumps({"type":t,"id":i})+"||"+json.dumps(o)+"|"
def doc(t,u):return row("DOCHEAD",u,{"docType":t,"uuid":u})
def net(n,**kw):return row("NET",json.dumps(["NET",n]),dict(netType=None,specialColor=None,retLine=True,differentialName=None,isPositiveNet=False,equalLengthGroupName=None,**kw))
def rule(state="DEFAULT",lo=5,hi=100,layer=1,name="standard"):
    return row("RULE",json.dumps(["RULE","TRACK",name]),{"ruleState":state,"ruleContext":{"unit":"mm","track":{"isOpen":True,"content":[{"layerId":layer,"stroMin":lo,"stroDef":lo if lo==hi else 10,"stroMax":hi}]}}})

class ExplicitRail(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.index=self.root/"Synthetic.eprj3";self.index.write_text("{}")
        self.board=self.root/"Synthetic.epcb2"
        self.rawfile=self.root/"policy.json"
        self.rows=[]
        self.build_board()
    def build_board(self,rail="VDD3V3",layer=12,track_rules=None,extra=(),bad_layer=False,missing_pad_net=False):
        rows=[doc("PCB","board")]
        for l,typ in ((1,"TOP"),(2,"BOTTOM")):
            rows.append(row("LAYER",json.dumps(["LAYER",l]),dict(layerId=l,layerType=typ,layerName=typ,use=not(bad_layer and l==1))))
        rows += [net(n) for n in (rail,"GND","DATA") if n!=rail]+[net(rail)]
        rows += list(track_rules if track_rules is not None else [rule(),rule("NORMAL",lo=8,hi=90,name="other")])
        rows += list(extra)
        for k,ref in enumerate(("H1","H2")):
            cid="c"+str(k);d="dev"+str(k);fp="fp"+str(k)
            rows.extend([row("ATTR",cid+"a",dict(parentId=cid,key="Designator",value=ref)),
                         row("ATTR",cid+"b",dict(parentId=cid,key="Device",value=d)),
                         row("ATTR",cid+"f",dict(parentId=cid,key="Footprint",value=fp)),
                         row("COMPONENT",cid,dict(x=100+k*300,y=200,angle=0,layerId=1,pinSwapInfo={cid+"p1":{},cid+"p2":{},cid+"p3":{}}))])
            for pin,n in (("1",rail),("2","GND"),("3","DATA")):
                if missing_pad_net and k==1 and pin=="1":continue
                rows.append(row("PAD_NET",json.dumps(["PAD_NET",cid,pin,"p"+pin]),dict(padNet=n,partitionId="",padLen=None,propagationDelay=None,attrsMap={})))
        for k in range(2):
            rows += [doc("DEVICE","dev"+str(k)),row("META","META",dict(attributes={"Footprint":"fp"+str(k)})),
                     doc("FOOTPRINT","fp"+str(k))]
            for j in range(1,4):
                rows.append(row("PAD","p"+str(j),dict(num=str(j),layerId=layer,centerX=j*100,centerY=0,padAngle=0,
                    defaultPad=dict(padType="RECT",width=55,height=55,radius=0),specialPad=[],plated=layer==12,
                    padOffsetX=0,padOffsetY=0,relativeAngle=0,hole=dict(holeType="ROUND",width=30,height=30) if layer==12 else None)))
        self.rows=rows;self.board.write_text("\n".join(rows)+"\n",encoding="utf8")
    def policy(self,rail="VDD3V3",**kw):
        p=dict(route_engine="specified",width_mil=8,clearance_mil=8,ground_nets=["GND"],critical_nets=[rail,"DATA"],
               widths={rail:15,"DATA":10},power_copper_plan=[dict(net=rail,layer=1,width_mm=1.2,min_neck_mm=.5,
                   anchors=[["H1","1"],["H2","1"]],rationale="synthetic low-voltage supply corridor")])
        p.update(kw);return p
    def run_derive(self,p,expected=None):
        self.rawfile.write_text(json.dumps(p,ensure_ascii=False),encoding="utf8")
        # Source file contents and binding are real synthetic native records;
        # only the project-index reader adapter is mocked for this small fixture.
        files=binding(self.index);s=hashlib.sha256(self.rawfile.read_bytes()).hexdigest()
        # The policy file is not included in saved design binding.
        with patch.object(m,"inspect_project",return_value=(self.index,files,self.board,[])),patch.object(m,"read",side_effect=lambda idx:native_read(self.board)):
            out,receipt=m.derive(self.index,p,files if expected is None else expected,s)
        self.assertEqual(binding(self.index),files)
        self.assertEqual(hashlib.sha256(self.rawfile.read_bytes()).hexdigest(),s)
        return out,receipt
    def test_actual_native_bound_target_only_and_hashes(self):
        p=self.policy();before=deepcopy(p)
        effective,proof=self.run_derive(p)
        self.assertEqual(p,before)
        self.assertEqual(effective,dict(before,widths={"VDD3V3":20,"DATA":10}))
        self.assertEqual(proof["source_binding_sha256"],m.digest(binding(self.index)))
        self.assertEqual(proof["requested_normalized_policy_sha256"],m.digest(before))
        self.assertEqual(proof["effective_policy_sha256"],m.digest(effective))
        self.assertEqual(proof["changes"][0]["effective_minimum_mm"],.508)
        self.assertEqual(proof["changes"][0]["native_profile_max_mil"],90)
        self.assertEqual(len(proof["changes"][0]["anchors"]),2)
        self.assertFalse(proof["manufacturing_approval"]);self.assertFalse(proof["cam_neck_verified"])
        m.check_current(effective,proof)
    def test_raw_policy_read_hash_is_bound_and_receipt_cannot_be_supplied(self):
        p=self.policy()
        self.rawfile.write_text(json.dumps(p,ensure_ascii=False),encoding="utf8")
        with patch.object(pipeline,"read",side_effect=lambda idx:native_read(self.board)):
            result,raw=pipeline.policy_load(self.rawfile,self.index,dot_authorized=True)
            self.assertEqual(result,p)
            self.assertEqual(raw,hashlib.sha256(self.rawfile.read_bytes()).hexdigest())
            self.assertEqual(pipeline.layout_rules(dict(result,widths={"VDD3V3":20,"DATA":10}))["widths"]["VDD3V3"],20)
            with patch.object(pipeline,"file_sha",return_value="0"*64):
                with self.assertRaisesRegex(ValueError,"changed during validation"):
                    pipeline.policy_load(self.rawfile,self.index,dot_authorized=True)
            for key in ("effective_power_width_policy","effective_policy_sha256","effective_power_widths"):
                self.rawfile.write_text(json.dumps(dict(p,**{key:"forged"})),encoding="utf8")
                with self.assertRaises(ValueError):pipeline.policy_load(self.rawfile,self.index,dot_authorized=True)
    def test_legacy_or_higher_existing_minimum_unmodified(self):
        for p in (dict(width_mil=8),self.policy(widths={"VDD3V3":25,"DATA":10}),self.policy(power_copper_plan=[])):
            out,receipt=self.run_derive(p);self.assertEqual(p,out);self.assertIsNone(receipt)
    def test_false_signal_and_sensitive_switch(self):
        for n in ("SIGNAL_X","SW_NODE","FB"):
            self.build_board(n);p=self.policy(n)
            with self.subTest(n=n),self.assertRaises(ValueError):self.run_derive(p)
        self.build_board()
        for topology in ({"switch_nets":["VDD3V3"]},{"stages":[{"bootstrap_net":"VDD3V3"}]},
                         {"stages":[{"feedback_net":"VDD3V3"}]},{"stages":[{"ground_net":"VDD3V3"}]}):
            with self.subTest(topology=topology),self.assertRaises(ValueError):
                self.run_derive(self.policy(power_topology=topology))
    def test_invalid_or_missing_anchors_and_wrong_layer(self):
        for anchors in (None,[["H1","1"]],[["H1","1"],["H1","1"]],
                        [["H1","1"],["H2","2"]],[["H1","1"],["H3","1"]]):
            p=self.policy()
            if anchors is None:del p["power_copper_plan"][0]["anchors"]
            else:p["power_copper_plan"][0]["anchors"]=anchors
            with self.subTest(anchors=anchors),self.assertRaises(ValueError):self.run_derive(p)
        self.build_board(layer=2)
        with self.assertRaises(ValueError):self.run_derive(self.policy())
        self.build_board(bad_layer=True)
        with self.assertRaises(ValueError):self.run_derive(self.policy())
        self.build_board()
        with self.assertRaises(ValueError):self.run_derive(self.policy(net_layers={"VDD3V3":[2]}))
    def test_absent_or_fixed_or_tight_native_rule_rejected(self):
        for rows in ([],[rule(hi=18)],[rule(lo=15,hi=15)],[rule(layer=2)],
                     [rule(),rule("NORMAL",hi=18,name="other")],[rule(),rule(name="duplicate")]):
            self.build_board(track_rules=rows)
            with self.subTest(rows=rows),self.assertRaises(ValueError):self.run_derive(self.policy())
        self.build_board(extra=[row("RULE_SELECTOR",json.dumps(["RULE_SELECTOR",["NET","VDD3V3"]]),dict(ruleKeyValue={"TRACK":"fixed"}))])
        with self.assertRaises(ValueError):self.run_derive(self.policy())
        self.build_board(extra=[row("NET_CLASS",json.dumps(["NET_CLASS","x"]),dict(nets=["VDD3V3"]))])
        with self.assertRaises(ValueError):self.run_derive(self.policy())
    def test_explicit_max_fixed_width_and_corridor_or_engine_limits(self):
        for rulekey in ("fixed_widths","max_width_mil","width_limits","trace_rules","impedance_targets"):
            with self.subTest(rulekey=rulekey),self.assertRaises(ValueError):self.run_derive(self.policy(**{rulekey:{"VDD3V3":15}}))
        p=self.policy();p["power_copper_plan"][0]["width_mm"]=.5
        with self.assertRaises(ValueError):self.run_derive(p)
        p=self.policy(route_engine="local");p["power_copper_plan"][0]["min_neck_mm"]=1.
        with self.assertRaises(ValueError):self.run_derive(p)
        p=self.policy();p["power_copper_plan"][0]["min_neck_mm"]=float('inf')
        with self.assertRaises(ValueError):self.run_derive(p)
    def test_wrong_source_binding_and_declared_pcb_rejected(self):
        with self.assertRaises(ValueError):self.run_derive(self.policy(),expected={"Synthetic.epcb2":"0"*64})
        with self.assertRaises(ValueError):self.run_derive(self.policy(source_pcb_sha256="0"*64))
        p=self.policy()
        files=binding(self.index)
        with patch.object(m,"binding",side_effect=[files,dict(files,**{"Synthetic.epcb2":"0"*64})]),\
             patch.object(m,"inspect_project",return_value=(self.index,files,self.board,[])),\
             patch.object(m,"read",side_effect=lambda idx:native_read(self.board)):
            with self.assertRaisesRegex(ValueError,"changed during"):m.derive(self.index,p,files,"a"*64)
    def test_native_ambiguous_pad_net_not_widened(self):
        self.build_board(missing_pad_net=True)
        with self.assertRaises(ValueError):self.run_derive(self.policy())
    def test_ambiguous_multiple_power_layers_not_widened(self):
        p=self.policy();p["power_copper_plan"].append(dict(p["power_copper_plan"][0],layer=2))
        with self.assertRaises(ValueError):self.run_derive(p)
    def test_later_policy_width_or_topology_or_target_change_blocked(self):
        p,receipt=self.run_derive(self.policy())
        for mutated in (dict(p,widths={"VDD3V3":15,"DATA":10}),
                        dict(p,power_topology={"switch_nets":["VDD3V3"]}),
                        dict(p,power_copper_plan=[dict(p["power_copper_plan"][0],min_neck_mm=.4)])):
            with self.assertRaises(ValueError):m.check_current(mutated,receipt)
    def test_effective_rule_drives_concrete_compilation_without_ai_width(self):
        p,proof=self.run_derive(self.policy())
        model={"refs":[dict(des="H1",num="1",net="VDD3V3",layers=["TopLayer"],center=(2.,3.),pad_shape=Point(2,3).buffer(.3)),
                       dict(des="H2",num="1",net="VDD3V3",layers=["TopLayer"],center=(4.,3.),pad_shape=Point(4,3).buffer(.3)),
                       dict(des="H1",num="3",net="DATA",layers=["TopLayer"],center=(2.,5.),pad_shape=Point(2,5).buffer(.3)),
                       dict(des="H2",num="3",net="DATA",layers=["TopLayer"],center=(4.,5.),pad_shape=Point(4,5).buffer(.3))]}
        paths=[dict(net=n,layer=1,**{"from":["H1",pin],"to":["H2",pin]},bends=[]) for n,pin in (("VDD3V3","1"),("DATA","3"))]
        tracks,vias=compile_paths(model,dict(p,route_paths=paths))
        self.assertEqual([x["w"] for x in tracks],[.508,.254]);self.assertFalse(vias)
        paths[0]["width"]=.2
        with self.assertRaises(ValueError):compile_paths(model,dict(p,route_paths=paths))

if __name__=="__main__":
    unittest.main(verbosity=2)
