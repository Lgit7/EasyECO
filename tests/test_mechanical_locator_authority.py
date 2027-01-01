"""Anonymous synthetic proof for actual non-electrical circular locating-hole identities."""
import json,sys,tempfile,unittest,copy
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'app'))
from mechanical_locator import locators,footprint
from native_authority import parse_export,reconcile,saved_identity
from crosscheck import audit

M="mount-alpha";E="driver-beta";MF="mount-foot";EF="driver-foot";MS="mount-symbol";ES="driver-symbol"
MU="mech-unit";EU="elect-unit";MP="mount-device";EP="driver-device"
def doc(t,d):return ("DOCHEAD","",{"docType":t,"uuid":d})
def l(n,role):return ("LAYER",json.dumps(["LAYER",n],separators=(",",":")),{"layerType":role,"use":True})
def attr(i,par,k,v):return ("ATTR",i,{"parentId":par,"key":k,"value":v})
def circle():
    return dict(groupId=0,layerId=12,locked=True,netName="",width=.1,fillStyle="SOLID",path=[["CIRCLE",3,4,25]],zIndex=2,isBridgingCopper=False,networkList=[],refs=[])
def poly():return dict(groupId=0,layerId=3,locked=False,netName="",width=1,path=["CIRCLE",3,4,35],zIndex=3,polyType="NORMAL")
def mechanical_footprint():
    return [doc("FOOTPRINT",MF),l(12,"MULTI"),l(3,"TOP_SILK"),("FILL","mcirc",circle()),("POLY","silk",poly())]
def electronic_footprint():
    return [doc("FOOTPRINT",EF),("PAD","contact",{"layerId":1,"num":"1","centerX":0,"centerY":0,"padAngle":0,"plated":False,"defaultPad":{"padType":"ELLIPSE","width":9,"height":9}})]
def mechanical_symbol():
    return [doc("SYMBOL",MS),("PART","mount.1",{"title":"mount"}),("POLY","draw",{"partId":"mount.1","points":[{"x":0,"y":0},{"x":1,"y":1}]})]
def electronic_symbol():
    return [doc("SYMBOL",ES),("PART","driver.1",{"title":"driver"}),("PIN","pin",{"partId":"driver.1","x":0,"y":0,"rotation":0}),attr("pn","pin","Pin Number","1")]
def compattrs(cid,r,uid,dev,fp,sym=None):
    values={"Designator":r,"Unique ID":uid,"Device":dev,"Footprint":fp}
    if sym:values["Symbol"]=sym
    return [attr(cid+str(i),cid,k,v) for i,(k,v) in enumerate(values.items())]
def board_rows():
    return [*mechanical_footprint(),*electronic_footprint(),*mechanical_symbol(),*electronic_symbol(),
      doc("PCB","bd"),l(12,"MULTI"),l(3,"TOP_SILK"),
      ("COMPONENT","m",dict(x=100,y=140,angle=90,layerId=1,locked=True,groupId=0)),*compattrs("m",M,MU,MP,MF),
      ("COMPONENT","e",dict(x=200,y=240,angle=0,layerId=1,locked=False,groupId=0)),*compattrs("e",E,EU,EP,EF),
      ("PAD_NET",json.dumps(["PAD_NET","e","1","contact"],separators=(",",":")),{"padNet":"SIGNAL"})]
def sch_rows():
    return [*mechanical_footprint(),*electronic_footprint(),*mechanical_symbol(),*electronic_symbol(),
      doc("SCH_PAGE","pg"),
      ("COMPONENT","ms",dict(x=1,y=2,rotation=0,partId="mount.1")),*compattrs("ms",M,MU,MP,MF,MS),
      ("COMPONENT","es",dict(x=3,y=4,rotation=0,partId="driver.1")),*compattrs("es",E,EU,EP,EF,ES)]
def export():
    def ent(r,u,f,p):
        return dict(props={"Designator":r,"Unique ID":u,"Footprint":f},pinInfoMap={k:{"number":k,"net":v} for k,v in p.items()})
    return {"version":"2.0.0","projectId":"fixture","components":{MU:ent(M,MU,MF,{}),EU:ent(E,EU,EF,{"1":"SIGNAL"})}}
def save(path,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("w",encoding="utf8",newline="\n") as stream:
        for t,i,o in rows:stream.write(json.dumps({"type":t,"id":i},separators=(",",":"))+"||"+json.dumps(o,separators=(",",":"))+"|\n")
class MechanicalLocatorAuthority(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.idx=self.root/"fixture.eprj3";self.idx.write_text("{}",encoding="utf8")
        self.bp=self.root/"pcb"/"PCB.epcb2";self.sp=self.root/"sch"/"Schematic"/"P.esch2"
    def write(self,b=None,s=None):
        save(self.bp,board_rows() if b is None else b);save(self.sp,sch_rows() if s is None else s)
    def changed(self,rows,tag,i,**kw):
        for t,j,o in rows:
            if t==tag and j==i:o.update(kw);return rows
        self.fail("missing changed record")
    def test_exact_pinless_physical_identity_and_native_pair(self):
        self.write();q=locators(self.idx);m=q[M]
        self.assertEqual(set(q),{M});self.assertEqual(m["center_mil"],[96.0,143.0]);self.assertEqual(m["diameter_mil"],50)
        self.assertTrue(m["locked"]);self.assertEqual(m["atom_id"],"mcirc")
        self.assertEqual(locators(self.bp),q)
        v=export();self.assertEqual(parse_export(v,index=self.idx)[1][M]["pins"],{})
        with self.assertRaises(ValueError):parse_export(v)
        local=audit(self.idx,pcb_scope=True)
        self.assertNotIn((M,"no symbol pins"),[(i["ref"],i["issue"]) for i in local["issues"]])
        proof=reconcile(self.idx,v,v,pcb_scope=True)
        self.assertEqual(proof["matched_pins"],1);self.assertEqual(proof["pcb_parts"],2)
        self.assertEqual(proof["mechanical_locator_sources"],q)
    def test_unknown_zero_pin_or_fake_placeholder_blocks(self):
        for choice in ("absent","placeholder","plated_pad","copper_fill","noncircle","unlocked","bridge","duplicate"):
            b=board_rows()
            if choice=="absent":b=[r for r in b if r[1]!="mcirc"]
            elif choice=="placeholder":b=[("ELE_PLACEHOLDER","mcirc",{"dataType":"FILL","max":1}) if r[1]=="mcirc" else r for r in b]
            elif choice=="plated_pad":b=[("PAD","mcirc",{"layerId":12,"plated":True}) if r[1]=="mcirc" else r for r in b]
            elif choice=="copper_fill":self.changed(b,"FILL","mcirc",layerId=1)
            elif choice=="noncircle":self.changed(b,"FILL","mcirc",path=[["R",0,0,10,20,0,0]])
            elif choice=="unlocked":self.changed(b,"FILL","mcirc",locked=False)
            elif choice=="bridge":self.changed(b,"FILL","mcirc",isBridgingCopper=True)
            elif choice=="duplicate":b.insert(4,("FILL","second",circle()))
            self.write(b)
            with self.subTest(choice=choice), self.assertRaises(ValueError):locators(self.idx)
    def test_saved_source_footprint_and_symbol_exact(self):
        cases=[
          self.changed(sch_rows(),"FILL","mcirc",path=[["CIRCLE",3,4,26]]),
          self.changed(sch_rows(),"ATTR","ms1",value="forged-uid"),
          [*sch_rows()]]
        cases[-1].insert(9,("PIN","ghost",{"partId":"mount.1","x":0,"y":0,"rotation":0}))
        for s in cases:
            self.write(s=s)
            with self.assertRaises((ValueError,KeyError)):locators(self.idx)
    def test_raw_missing_ghost_or_mismatched_mechanical_map(self):
        self.write()
        for mode in ("missing","wrong_foot","uid","electrical_empty","mechanical_named"):
            n=export()
            if mode=="missing":n["components"].pop(MU)
            elif mode=="wrong_foot":n["components"][MU]["props"]["Footprint"]="other-foot"
            elif mode=="uid":
                q=n["components"].pop(MU);q["props"]["Unique ID"]="other-unit";n["components"]["other-unit"]=q
            elif mode=="electrical_empty":n["components"][EU]["pinInfoMap"]={}
            elif mode=="mechanical_named":n["components"][MU]["pinInfoMap"]={"1":{"number":"1","net":"SIGNAL"}}
            with self.subTest(mode=mode),self.assertRaises(ValueError):reconcile(self.idx,export(),n)
    def test_source_locked_state_explicit_and_geometry_bound(self):
        self.write();old=locators(self.idx)
        self.write(self.changed(board_rows(),"COMPONENT","m",x=101,locked=False))
        new=locators(self.idx)
        self.assertFalse(new[M]["locked"]);self.assertNotEqual(old,new)
    def test_component_primitive_and_swap_conflicts_fail_closed(self):
        for bad in (
            {"pinSwapInfo":{"q":{"pinClass":"electric","differentialPairClass":"pair"}}},
            {"pinSwapInfo":[]},{"pinSwapInfo":None},{"pinSwapInfo":False},
            {"footprintPrimitives":False},{"footprintPrimitives":0},{"footprintPrimitives":None},
            {"attrs":[]},{"attrs":None},{"attrs":False},{"attrs":""}):
            self.write(self.changed(board_rows(),"COMPONENT","m",**bad))
            with self.subTest(bad=bad),self.assertRaises(ValueError):locators(self.idx)
        for good in ({},{"pinSwapInfo":{}},{"footprintPrimitives":True},
                     {"attrs":{},"pinSwapInfo":{},"footprintPrimitives":True}):
            self.write(self.changed(board_rows(),"COMPONENT","m",**good))
            with self.subTest(good=good):self.assertEqual(set(locators(self.idx)),{M})
    def test_nested_component_identity_matches_all_explicit_claims(self):
        for key,wrong in (("Footprint","other-foot"),("Device","other-dev"),
                          ("Unique ID","other-uid"),("Symbol","other-symbol"),
                          ("Designator","other-ref"),("Footprint",""),
                          ("Device",[]),("Unique ID",None)):
            self.write(self.changed(board_rows(),"COMPONENT","m",attrs={key:wrong}))
            with self.subTest(key=key,wrong=wrong),self.assertRaises(ValueError):locators(self.idx)
        self.write(self.changed(board_rows(),"COMPONENT","m",attrs={
                  "Footprint":MF,"Device":MP,"Unique ID":MU,"Symbol":MS,"Designator":M}))
        self.assertEqual(locators(self.idx)[M]["uid"],MU)
    def test_duplicate_identity_source_rejected(self):
        self.write(self.changed(board_rows(),"ATTR","e1",value=MU))
        with self.assertRaises(ValueError):locators(self.idx)
if __name__=="__main__":unittest.main()
