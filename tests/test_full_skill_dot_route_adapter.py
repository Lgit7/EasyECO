"""Invented source files and actual local route stage/Flow. No native EDA or AI."""
import argparse,collections,copy,hashlib,json,math,os,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
if __name__=="__main__":
    a=argparse.ArgumentParser(add_help=False);a.add_argument("--app",default=str(Path(__file__).resolve().parents[1]/"app"));op,args=a.parse_known_args();sys.path.insert(0,op.app);sys.argv=[sys.argv[0],*args]
from shapely.geometry import box
import directed_paths as d
import skill_route_stage as stage
import dot_bridge as bridge
import dot_flow_runtime as flowmod
from transaction import binding
from native import records,read
MM=.0254


def row(net,a,b,layer=1,bends=None):
    return {"net":net,"from":[a,"1"],"to":[b,"1"],"layer":layer,"bends":bends or []}


def native_line(tag,i,obj,ticket):
    return (json.dumps(dict(type=tag,id=i,ticket=ticket))+"||"+json.dumps(obj)+"|\n").encode()


def fixture(root):
    source=root/"source";source.mkdir();(source/"pcb").mkdir();(source/"sch").mkdir()
    idx=source/"p.eprj3";idx.write_bytes(b"{}")
    pcb=source/"pcb/p.epcb2";sch=source/"sch/p.esch2"
    coords=[("P1","REF_A",4.,5.,1),("P2","REF_A",12.,5.,2),
        ("S1","SUPPLY_A",4.,3.,1),("S2","SUPPLY_A",12.,3.,1),
        ("G1","RETURN_A",4.,10.,1),("G2","RETURN_A",12.,10.,1),
        ("X1","SIG_A",4.,13.,1),("X2","SIG_A",12.,13.,1)]
    raw=[]
    def add(t,i,b):raw.append(native_line(t,i,b,len(raw)+1))
    add("DOCHEAD","footprint",dict(docType="FOOTPRINT",uuid="fp"))
    add("PAD","p",dict(layerId=1,num="1",centerX=0.,centerY=0.,padAngle=0,defaultPad=dict(padType="RECT",width=.32/MM,height=.32/MM)))
    add("DOCHEAD","board",dict(docType="PCB",uuid="board"))
    for i,(ref,net,x,y,layer) in enumerate(coords):
        c="component"+str(i)
        add("COMPONENT",c,dict(x=x/MM,y=y/MM,angle=0,layerId=layer))
        add("ATTR","a"+str(i),dict(parentId=c,key="Designator",value=ref))
        add("ATTR","f"+str(i),dict(parentId=c,key="Footprint",value="fp"))
        add("PAD_NET",json.dumps(["PAD_NET",c,"1","p"]),dict(padNet=net))
    add("META","protected",dict(keep=True))
    pcb.write_bytes(b"".join(raw));sch.write_bytes(native_line("DOCHEAD","sch",dict(docType="SCH_PAGE",uuid="sch"),1))
    refs=[]
    for ref,net,x,y,l in coords:
        g=box(x-.16,y-.16,x+.16,y+.16)
        refs.append(dict(des=ref,num="1",net=net,layers=[d.LAYERS[l-1]],center=(x,y),poly=list(g.exterior.coords)[:-1],
                         bbox=tuple(v/MM for v in g.bounds),pad_shape=g))
    model=dict(idx=idx,pcb=pcb,files=binding(idx),parts=read(pcb)["parts"],refs=refs,
        bounds=(0.,0.,18./MM,16./MM),nets=["REF_A","RETURN_A","SIG_A","SUPPLY_A"],
        counts=collections.Counter(x["net"] for x in refs),source_verified=True,blocked=[],fallback=[],
        static_mechanical=[],milled_cutouts=[])
    policy=dict(route_engine="specified",critical_nets=["REF_A","SUPPLY_A"],priority=["SUPPLY_A","REF_A"],
                ground_nets=["RETURN_A"],width_mil=6.,clearance_mil=8.,edge_mil=6.,widths={"SUPPLY_A":10.},
                critical_pairs=[{"net":"REF_A","from":["P1","1"],"to":["P2","1"]}])
    paths=[row("REF_A","P1","P2",1,[[8.,5.,2]]),row("SUPPLY_A","S1","S2"),row("RETURN_A","G1","G2"),row("SIG_A","X1","X2")]
    return idx,model,policy,paths


def normalized(m,p):
    return stage.normalize_policy(dict(p,critical_nets=list(m["nets"]),route_paths=[]),m)


def plan_for(m,p,paths,*,meta=None):
    # Invented metadata in unit tests only; real integration uses actual Flow.
    f=d.dot_route_payload(m,normalized(m,p))
    receipt=dict(stage="review",job_id="1"*32,session_id="2"*32,input_sha256="3"*64,
        request_sha256="4"*64,source_binding_sha256="5"*64,scope_sha256="6"*64,
        route_geometry_sha256=f["route_geometry_sha256"],layout_binding_sha256=f["layout_binding_sha256"],
        result_sha256="7"*64,route_paths_sha256=bridge._digest(paths),round=1,position=2)
    if meta:receipt.update(meta)
    return dict(pcb_sha256=f["pcb_sha256"],route_paths=copy.deepcopy(paths),receipt=receipt)


class Adapter(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.idx,self.m,self.p,self.paths=fixture(self.root)
        self.initial=binding(self.idx);self.calls=0
    def make_plan(self,paths=None):return plan_for(self.m,self.p,self.paths if paths is None else paths)
    def route(self,plan=None,ctx=None,policy=None,patch_model=None):
        self.calls+=1;out=self.root/f"stage{self.calls}";out.mkdir()
        c=dict(stage_dir=str(out),routing_policy=copy.deepcopy(self.p if policy is None else policy),
               dot_authorized=True,dot_route_plan=self.make_plan() if plan is None else plan,authorization={"external_ai":True})
        if ctx:c.update(ctx)
        oldenv={k:os.environ.get(k) for k in ("TEMP","TMP","TMPDIR")};oldtemp=tempfile.tempdir
        # Only the invented pad model and stable source identity are synthetic;
        # actual compiler/metrics, native-format append/readback and installed
        # PCB preflight use the independent real source files. No native EDA.
        with patch.object(stage,"board_model",return_value=self.m if patch_model is None else patch_model),patch.object(stage,"solver",side_effect=AssertionError("unexpected Freerouting")),patch("ai_service.load",side_effect=AssertionError("unexpected API")),patch("local_planner.solve",side_effect=AssertionError("unexpected local fallback")):
            try:r=stage.run(self.idx,c)
            finally:
                tempfile.tempdir=oldtemp
                for k,v in oldenv.items():
                    if v is None:os.environ.pop(k,None)
                    else:os.environ[k]=v
        return r,out
    def test_actual_route_stage_and_native_format_readback(self):
        plan=self.make_plan();r,o=self.route(plan)
        self.assertEqual(r["status"],"passed",r)
        ev=r["evidence"];rp=ev["route_plan"];self.assertEqual(rp["origin"],"authorized_dot");self.assertEqual(rp["route_paths"],self.paths);self.assertEqual(rp["dot_receipt"],plan["receipt"])
        self.assertEqual(rp["requested_critical_nets"],self.p["critical_nets"]);self.assertEqual(set(ev["policy"]["critical_nets"]),set(self.m["nets"]))
        self.assertEqual(len(ev["attempts"]),1)
        self.assertTrue(ev["attempts"][0]["protected_original_merged_exact"]);self.assertTrue(ev["attempts"][0]["protected_echo_exact"])
        candidate=Path(r["candidate"]);pcb=candidate.parent/"pcb/p.epcb2";after=list(records(pcb,"PCB"))
        self.assertEqual(sum(t=="LINE" for t,_,_ in after),5);self.assertEqual(sum(t=="VIA" for t,_,_ in after),1)
        self.assertEqual({x[2]["netName"] for x in after if x[0]=="LINE"},set(self.m["nets"]))
        self.assertEqual(read(pcb)["parts"],self.m["parts"])
        self.assertEqual([x for x in after if x[0] not in ("LINE","VIA")],list(records(self.m["pcb"],"PCB")))
        self.assertEqual(binding(self.idx),self.initial)
        self.assertIn("native DRC, CAM and visual review still required",ev["limitations"])
        self.assertNotIn("release_ready",r);self.assertNotIn("approval",rp)
    def test_dot_authorization_missing_invalid_or_conflicts_no_fallback(self):
        plan=self.make_plan()
        for context in (dict(dot_authorized=False),dict(dot_authorized=1),dict(dot_route_plan=None),dict(authorization={}),dict(authorization={"external_ai":1}),dict(route_api_config_sha256="a"*64)):
            with self.subTest(context=context):
                r,o=self.route(plan,context);self.assertEqual(r["status"],"blocked");self.assertFalse((o/"routing_candidates").exists())
        for pol in (dict(self.p,route_engine="local"),dict(self.p,route_engine="hybrid"),dict(self.p,route_engine="freerouting"),dict(self.p,route_paths=self.paths),dict(self.p,route_paths_pcb_sha256=plan["pcb_sha256"])):
            with self.subTest(policy=pol):
                r,o=self.route(plan,policy=pol);self.assertEqual(r["status"],"blocked");self.assertFalse((o/"routing_candidates").exists())
    def test_exact_schema_and_receipt_tamper(self):
        original=self.make_plan()
        changes=[lambda q:q.update(approval=True),lambda q:q["receipt"].update(stage="plan"),
            lambda q:q["receipt"].update(job_id="not-job"),lambda q:q["receipt"].update(position=1),
            lambda q:q["receipt"].update(round=True),lambda q:q["receipt"].update(route_paths_sha256="a"*64),
            lambda q:q["receipt"].update(layout_binding_sha256="b"*64),lambda q:q["receipt"].update(route_geometry_sha256="c"*64),
            lambda q:q.update(pcb_sha256="d"*64),lambda q:q["route_paths"][0].update(command="write source"),
            lambda q:q["route_paths"][0].update(layer=True),lambda q:q["route_paths"][0].update(bends=[[1.,2.,3]])]
        for i,f in enumerate(changes):
            q=copy.deepcopy(original);f(q)
            with self.subTest(case=i):r,o=self.route(q);self.assertEqual(r["status"],"blocked");self.assertFalse((o/"routing_candidates").exists())
    def test_all_physical_endpoints_and_unique_branches(self):
        cases=[self.paths[:-1],self.paths+[self.paths[-1]],self.paths+[row("SIG_A","X2","X1")],
               [row("REF_A","P1","S2")]+self.paths[1:],[row("MISSING","P1","P2")]+self.paths[1:],
               [row("REF_A","P1","unknown")]+self.paths[1:]]
        for i,paths in enumerate(cases):
            with self.subTest(case=i):
                r,o=self.route(self.make_plan(paths));self.assertEqual(r["status"],"blocked");self.assertFalse((o/"routing_candidates").exists())
    def test_geometry_policy_and_real_input_bytes_bound(self):
        plan=self.make_plan()
        for changed in (dict(self.p,clearance_mil=9.),dict(self.p,net_layers={"REF_A":[1]}),dict(self.p,priority=["REF_A","SUPPLY_A"])):
            with self.subTest(changed=changed):
                r,o=self.route(plan,policy=changed);self.assertEqual(r["status"],"blocked");self.assertFalse((o/"routing_candidates").exists())
        changed=copy.deepcopy(self.m);changed["refs"][0]["pad_shape"]=box(3.7,4.7,4.3,5.3)
        r,o=self.route(plan,patch_model=changed);self.assertEqual(r["status"],"blocked")
        # Fresh model binds actual changed source bytes, so stale receipt must
        # still reject rather than trusting a matching PCB number alone.
        sch=self.idx.parent/"sch/p.esch2";sch.write_bytes(sch.read_bytes()+b"\n")
        new=copy.deepcopy(self.m);new["files"]=binding(self.idx)
        r,o=self.route(plan,patch_model=new);self.assertEqual(r["status"],"blocked");self.assertFalse((o/"routing_candidates").exists())
        self.m["pcb"].write_bytes(self.m["pcb"].read_bytes()+b"\n");new["files"]=binding(self.idx)
        r,o=self.route(plan,patch_model=new);self.assertEqual(r["status"],"blocked")
    def test_real_compiler_and_clearance_reject_illegal_geometry(self):
        cases=[(self.p,[row("REF_A","P1","P2",1,[[8.,5.2,2]])]+self.paths[1:]),
               (self.p,[row("REF_A","P1","P2",1,[[4.1,5.,2]])]+self.paths[1:]),
               (dict(self.p,net_layers={"REF_A":[1]}),self.paths),
               (dict(self.p,mechanical_keepouts=[dict(rect_mm=[7.,4.8,9.,5.2],layers=[1,2])]),self.paths),
               (self.p,self.paths[:3]+[row("SIG_A","X1","X2",1,[[4.,3.,1],[12.,3.,1]])])]
        for pol,paths in cases:
            with self.subTest(policy=pol,paths=paths):
                r,o=self.route(plan_for(self.m,pol,paths),policy=pol)
                self.assertEqual(r["status"],"blocked",r);self.assertIsNone(r.get("candidate"))
                self.assertEqual(binding(self.idx),self.initial)
                self.assertEqual(r["evidence"]["route_plan"]["origin"],"authorized_dot")
    def test_duplicate_compiled_actual_primitive(self):
        p=normalized(self.m,self.p);p["route_paths"]=self.paths
        t,v=d.compile_paths(self.m,p);d.dot_compiled_inventory(t,v)
        a=dict(t[0]);a.update(x1=t[0]["x2"],y1=t[0]["y2"],x2=t[0]["x1"],y2=t[0]["y1"])
        with self.assertRaisesRegex(ValueError,"repeats actual"):d.dot_compiled_inventory(t+[a],v)
        with self.assertRaisesRegex(ValueError,"repeats actual"):d.dot_compiled_inventory(t,v+v)
    def test_legacy_explicit_paths_unchanged(self):
        pol=dict(self.p,route_paths=self.paths,route_paths_pcb_sha256=stage.sha(self.m["pcb"]))
        r,o=self.route(ctx=dict(dot_authorized=False,dot_route_plan=None),policy=pol)
        self.assertEqual(r["status"],"passed",r);self.assertEqual(r["evidence"]["route_plan"]["origin"],"explicit_paths")
        self.assertNotIn("dot_receipt",r["evidence"]["route_plan"]);self.assertEqual(binding(self.idx),self.initial)

    def actual_flow(self,case):
        # Genuine local Flow/bridge protocol with fabricated fixture replies
        # supplied under test; no external AI and no actual user task.
        facts=d.dot_route_payload(self.m,normalized(self.m,self.p))
        scope=dict(mode="route",max_revisions=1,fixture="routing-adapter")
        schema={"type":"object","required":["pcb_sha256","route_geometry_sha256","route_paths","revise"],
                "additionalProperties":False,"properties":{"pcb_sha256":d._DOT_SHA,"route_geometry_sha256":d._DOT_SHA,
                 "route_paths":d.DOT_ROUTE_PATHS_SCHEMA,"revise":{"type":"boolean"}}}
        reqs=[]
        with patch.object(flowmod.Flow,"_read_commands",lambda self:None),patch.object(flowmod,"POLL",.001),patch.object(flowmod,"STABLE_TICKS",2):
            flow=flowmod.Flow({"dot_dir":str(self.root/("tasks-"+case)),"dot_wait":True},self.idx,scope,60)
            def emit(kind,data):
                if kind!="PENDING":return
                req=bridge._read(Path(data["request_path"]),bridge.MAX_REQUEST);response=copy.deepcopy(req["response_template"])
                if req["stage"]=="plan":response["result"]={"fixture":True}
                else:
                    reqs.append(req);response["result"]=dict(pcb_sha256=facts["pcb_sha256"],route_geometry_sha256=facts["route_geometry_sha256"],route_paths=self.paths,revise=False)
                    if case=="wrong_job":response["job_id"]="a"*32
                    if case=="wrong_input":response["input_sha256"]="b"*64
                    if case=="wrong_request":response["request_sha256"]="c"*64
                    if case=="wrong_scope":response["workflow"]["scope_sha256"]="d"*64
                    if case=="wrong_stage":response["stage"]="audit"
                    if case=="fake_approval":response["result"]["approval"]=True
                    if case=="cancel":flow.cancelled=True;return
                    if case=="timeout":flow.deadline=time.monotonic()-1;return
                bridge._write_new(Path(data["response_path"]),response,bridge.MAX_RESPONSE)
            with patch.object(flowmod,"emit",emit):
                flow.wait_stage("synthetic plan",{"fixture":True},"plan",{"type":"object","required":["fixture"],"properties":{"fixture":{"type":"boolean"}},"additionalProperties":False})
                result=flow.wait_stage("synthetic concrete route review",facts,"review",schema)
        req=reqs[0];accepted=flow.history[-1];self.assertEqual(accepted["state"],"response_validated")
        return dict(pcb_sha256=result["pcb_sha256"],route_paths=result["route_paths"],receipt=dict(
            stage="review",job_id=req["job_id"],session_id=flow.session_id,input_sha256=req["input_sha256"],request_sha256=req["request_sha256"],
            source_binding_sha256=flow.source_sha,scope_sha256=flow.scope_sha,route_geometry_sha256=result["route_geometry_sha256"],
            layout_binding_sha256=facts["layout_binding_sha256"],result_sha256=bridge._digest(result),route_paths_sha256=bridge._digest(result["route_paths"]),
            round=req["workflow"]["round"],position=req["workflow"]["position"]))
    def test_actual_flow_positive_to_real_route_entry(self):
        plan=self.actual_flow("positive");r,o=self.route(plan);self.assertEqual(r["status"],"passed",r)
        self.assertEqual(r["evidence"]["route_plan"]["dot_receipt"],plan["receipt"])
    def test_actual_bound_flow_rejects_job_scope_hash_stage_approval_timeout_cancel(self):
        for case in ("wrong_job","wrong_input","wrong_request","wrong_scope","wrong_stage","fake_approval","cancel","timeout"):
            with self.subTest(case=case),self.assertRaises(bridge.DotBridgeError):self.actual_flow(case)
        self.assertEqual(binding(self.idx),self.initial)

if __name__=="__main__":unittest.main(verbosity=2)
