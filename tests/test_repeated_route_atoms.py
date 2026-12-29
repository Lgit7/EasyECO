"""Portable strict repeated physical route-identity tests; no approval or native writes."""
import argparse,json,sys,copy,tempfile,unittest
from pathlib import Path
if __name__=="__main__":
 p=argparse.ArgumentParser(add_help=False);p.add_argument("--app");o,remaining=p.parse_known_args();sys.argv=[sys.argv[0],*remaining]
 if o.app:sys.path.insert(0,o.app)
if "physical_pad_binding" not in sys.modules and not any((Path(str(v))/"physical_pad_binding.py").is_file() for v in sys.path):
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from pcb_visual import pad_meta
from physical_pad_binding import bind_route_atoms
from directed_paths import compile_paths
from shapely.geometry import box
class RepeatedRoute(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup);self.p=Path(self.tmp.name)/"pcb.epcb2"
        self.part=dict(pins={"1":"GND"},footprint="fp",x=100.,y=200.,angle=0,layerId=1)
        self.parts={"U1":self.part}
        self.pads={"p1":self.pad(-20),"p2":self.pad(20)}
        self.vis={"pads":[pad_meta(i,p,"U1",self.part) for i,p in self.pads.items()],"footprint_bindings":{"U1":"fp"}}
        self.rows=[self.doc("PCB","board"),self.row("ATTR","a1",dict(parentId="c",key="Designator",value="U1")),self.row("ATTR","a2",dict(parentId="c",key="Device",value="dev")),self.row("ATTR","a3",dict(parentId="c",key="Footprint",value="fp")),self.row("COMPONENT","c",dict(pinSwapInfo={"cp1":{},"cp2":{}})),self.row("PAD_NET",json.dumps(["PAD_NET","c","1","p1"]),{"padNet":"GND"}),self.row("PAD_NET",json.dumps(["PAD_NET","c","1","p2"]),{"padNet":"GND"}),self.doc("DEVICE","dev"),self.row("META","META",dict(attributes={"Footprint":"fp"})),self.doc("FOOTPRINT","fp"),self.row("PAD","p1",self.pads["p1"]),self.row("PAD","p2",self.pads["p2"])]
    def pad(self,x):return dict(layerId=1,num="1",centerX=x,centerY=0,padAngle=0,hole=None,defaultPad={"padType":"RECT","width":10,"height":15,"radius":0},specialPad=[],padOffsetX=0,padOffsetY=0,relativeAngle=0,plated=True)
    def row(self,t,i,x):return json.dumps(dict(type=t,id=i))+"||"+json.dumps(x)+"|"
    def doc(self,t,u):return self.row("DOCHEAD",u,dict(docType=t,uuid=u))
    def bind(self):
        self.p.write_text("\n".join(self.rows)+"\n",encoding="utf8")
        return bind_route_atoms(self.p,self.parts,self.vis)
    def probes(self):
        return [dict(PIN_NAME="U1_1",PIN_NO=i+1,NET_NAME="GND",PIN_X=x,PIN_Y=200.,PIN_TYPE="SMD",LAYER="T",
            PAD_SHAPE="R",PAD_SIZEX=10.,PAD_SIZEY=15.,PAD_ANGLE=0.,HOLE_SIZE=0.,HOLE_LEN=0.) for i,x in enumerate((80.,120.))]
    def capture(self,rows):
        from physical_pad_binding import bind_repeated_smd
        self.p.write_text("\n".join(self.rows)+"\n",encoding="utf8")
        return bind_repeated_smd(self.p,self.parts,self.vis,{"U1_1":"GND"},rows)
    def test_probe_reordering_keeps_each_uuid(self):
        seen,native,proof=self.capture(self.probes()[::-1]);self.assertEqual(set(seen),{"U1_1@p1","U1_1@p2"})
        self.assertEqual({v["pad_uuid"]:v["probe_number"] for v in proof["U1_1"]},{"p1":1,"p2":2});self.assertEqual({v["id"] for v in native.values()},{"p1","p2"})
    def test_probe_missing_extra_and_duplicate_number(self):
        raw=self.probes()
        for rows in (raw[:1],raw+[dict(raw[1],PIN_NO=3)], [raw[0],dict(raw[1],PIN_NO=1)], [raw[0],dict(raw[1],PIN_NO=True)]):
            with self.subTest(size=len(rows)),self.assertRaises(ValueError):self.capture(rows)
    def test_repeated_wrong_side_net_shape_angle_and_hole(self):
        for change in ({"NET_NAME":"NET_3"},{"LAYER":"B"},{"PAD_SHAPE":"C"},{"PAD_ANGLE":90},{"HOLE_LEN":4},{"PIN_X":80},{"PAD_SIZEY":20},{"PIN_X":float('nan')}):
            x=self.probes();x[1].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):self.capture(x)
    def test_complete_rect_not_just_centreline(self):
        from physical_pad_binding import require_physical_shape
        raw=self.probes();seen,native,_=self.capture(raw);k="U1_1@p1";p=raw[0];x=p["PIN_X"]*.0254;y=p["PIN_Y"]*.0254
        require_physical_shape(k,native[k],seen[k],box(x-.13,y-.20,x+.13,y+.20))
        with self.assertRaises(ValueError):require_physical_shape(k,native[k],seen[k],box(x-.005,y-.20,x+.005,y+.20))
    def test_regular_pin_remains_unmodified(self):
        from physical_pad_binding import bind_repeated_smd
        visual=dict(self.vis,pads=self.vis["pads"][:1]);self.assertEqual(bind_repeated_smd(self.p,self.parts,visual,{"U1_1":"GND"},self.probes()[:1]),({},{},{}))

    def test_engine_fingerprint_ties_physical_pad_binding_helper(self):
        import hashlib
        from types import SimpleNamespace
        from unittest.mock import patch
        import skill_pipeline
        key='physical_pad_binding';ctx=dict(version=0,missing=False)
        def spec(name):return None if name==key and ctx['missing'] else SimpleNamespace(origin='/synthetic/'+name+'.py')
        def hash_file(path):return hashlib.sha256((path.name+(str(ctx['version']) if path.name==key+'.py' else '')).encode()).hexdigest()
        with patch('importlib.util.find_spec',side_effect=spec),patch.object(skill_pipeline,'file_sha',side_effect=hash_file):
            a=skill_pipeline.copper_repeat_engine_sha256();self.assertIsInstance(a,str)
            ctx['version']=1;b=skill_pipeline.copper_repeat_engine_sha256();self.assertIsInstance(b,str);self.assertNotEqual(a,b)
            ctx['missing']=True;self.assertIsNone(skill_pipeline.copper_repeat_engine_sha256())

    def test_exact_physical_atoms(self):
        r=self.bind();self.assertEqual(set(r),{("U1","p1"),("U1","p2")})
        self.assertEqual({v["physical_pin"] for v in r.values()},{"1@p1","1@p2"})
        self.assertEqual({v["logical_pin"] for v in r.values()},{"1"})
    def test_missing_native_pad_net(self):
        self.rows.pop(5)
        with self.assertRaises(ValueError):self.bind()
    def test_wrong_native_pad_net(self):
        self.rows[5]=self.row("PAD_NET",json.dumps(["PAD_NET","c","1","p1"]),{"padNet":"OTHER"})
        with self.assertRaises(ValueError):self.bind()
    def test_raw_pin_swap_incomplete(self):
        self.rows[4]=self.row("COMPONENT","c",dict(pinSwapInfo={"cp1":{}}))
        with self.assertRaises(ValueError):self.bind()
    def test_wrong_visual_pad_position(self):
        self.vis["pads"][0]["x"]+=1
        with self.assertRaises(ValueError):self.bind()
    def test_collision_with_actual_logical_pin(self):
        self.part["pins"]["1@p1"]="GND"
        with self.assertRaises(ValueError):self.bind()
    def test_unassigned_net(self):
        self.part["pins"]["1"]=""
        with self.assertRaises(ValueError):self.bind()
    def test_unique_internal_endpoint_compiles_no_native_label_edit(self):
        r=self.bind();refs=[]
        for v in r.values():
            x,y=[x*.0254 for x in v["xy_native"]]
            refs.append(dict(des="U1",num=v["physical_pin"],logical_num="1",net="GND",layers=("TopLayer",),center=(x,y),pad_shape=box(x-.1,y-.1,x+.1,y+.1)))
        m={"refs":refs}
        policy={"route_paths":[dict(net="GND",**{"from":["U1","1@p1"],"to":["U1","1@p2"],"layer":1,"bends":[]})],"critical_nets":["GND"],"clearance_mil":6,"width_mil":6,"widths":{}}
        tracks,vias=compile_paths(m,policy);self.assertEqual(len(tracks),1);self.assertEqual(vias,[]);self.assertEqual(self.part["pins"],{"1":"GND"})
        policy["route_paths"][0]["from"]=["U1","1"]
        with self.assertRaises(ValueError):compile_paths(m,policy)
if __name__=="__main__":unittest.main(argv=[sys.argv[0]],verbosity=2)
