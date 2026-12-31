"""Generic rounded physical outline and exact CAM contour regression."""
import sys,unittest,math,tempfile,json,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from shapely.geometry import Point,box,LineString,Polygon
from shapely.ops import unary_union
import rounded_outline as R
from skill_copper_stage import geom_commands
from copper_generation_margin import outer_generation_region
from region_preview import path_commands
from skill_layout_stage import board_inside,probe
from skill_route_stage import metrics
from skill_release_stage import rounded_final_outline

def spec():return R.parse(["R",0,1000,1200,1000,0,100])
def gko(radius=100,reverse=False):
    # Exact synthetic native-metric coordinates; no private design data.
    l,b,u,t=0,0,1200,1000;r=radius
    v=[(l+r,b),(u-r,b),(u,b+r),(u,t-r),(u-r,t),(l+r,t),(l,t-r),(l,b+r)]
    c=[None,(u-r,b+r),None,(u-r,t-r),None,(l+r,t-r),None,(l+r,b+r)]
    rows=['%FSLAX45Y45*%','%MOMM*%','%ADD10C,0.254*%','%LPD*%','G75*','G54D10*']
    xy=lambda a:'X'+str(round(a[0]*R.MM*1e5))+'Y'+str(round(a[1]*R.MM*1e5))
    seg=list(zip(v,v[1:]+v[:1],c))
    if reverse:seg=[(b,a,c) for a,b,c in reversed(seg)]
    rows.append('G01'+xy(seg[0][0])+'D02*')
    for a,b,c in seg:
        if c:rows.append(('G02' if reverse else 'G03')+xy(b)+'I'+str(round((c[0]-a[0])*R.MM*1e5))+'J'+str(round((c[1]-a[1])*R.MM*1e5))+'D01*')
        else:rows.append('G01'+xy(b)+'D01*')
    rows.append('M02*')
    return '\n'.join(rows).encode('ascii')

class Rounded(unittest.TestCase):
 def test_existing_region_reader_must_not_drop_roundness(self):
    g=geom_commands([["R",0,1000,1200,1000,100]],board_outline=True)
    self.assertFalse(g.covers(Point(.05,.05)))
    self.assertTrue(g.covers(Point(12,12)))
    exact=(1200*1000-(4-math.pi)*100**2)*.0254**2
    self.assertLessEqual(g.area,exact+1e-9)
    self.assertLess(exact-g.area,.02)
    with self.assertRaises(ValueError):geom_commands([["R",0,1000,1200,1000,100]]) # no curved keepout underapprox
 def test_rectangular_generation_unchanged(self):
    g=geom_commands([["R",17,1000,1200,1000,0]])
    self.assertTrue(g.equals(box(17*.0254,0,1217*.0254,1000*.0254)))
    self.assertTrue(outer_generation_region(g,{}).equals(g.buffer(-.5,join_style=2)))
    self.assertTrue(board_inside({},(10,10,20,20),(0,0,1200,1000),10))
 def test_invalid_shapes_reject(self):
    for p in (["R",0,1000,1200,1000,90,100],["R",0,1000,1200,1000,0,500],["R",0,1000,1200,1000,0,-1],["R",0,1000,1200,1000,0,100,0],["R",0,1000,True,1000,0,10],["CIRCLE",1,2,3]):
        with self.subTest(p=p),self.assertRaises(ValueError):R.parse(p)
    row=("POLY","a",{"polyType":"BOARD_OUTLINE","layerId":11,"path":["R",0,1000,1200,1000,0,100]})
    with self.assertRaises(ValueError):R.one([row,row])
    with self.assertRaises(ValueError):R.one([(row[0],row[1],dict(row[2],layerId=1))])
 def test_layout_body_and_pad_corners(self):
    m={"rounded_outline":spec()};f=(0,0,1200,1000)
    for b in [(5,5,20,20),(1180,5,1195,20),(5,980,20,995),(1180,980,1195,995)]:
        self.assertTrue(board_inside({},b,f,3))
        self.assertFalse(board_inside(m,b,f,3))
    self.assertTrue(board_inside(m,(190,10,220,30),f,5))
    self.assertFalse(board_inside(m,(190,4,220,30),f,5))
    self.assertFalse(board_inside(m,(190,10,220,30),(0,0,1250,1000),5))
 def test_layout_probe_rejects_rounded_missing_space(self):
    q=lambda ref,xy:dict(ref=ref,pin="1",net="N",xy=xy,box=(xy[0]-1,xy[1]-1,xy[0]+1,xy[1]+1),layers=(1,2))
    pads=[q("A",(20,20)),q("B",(50,50))]
    pair=[dict(net="N",**{"from":["A","1"],"to":["B","1"]})]
    self.assertEqual(probe(pads,(0,0,1200,1000),pair,2,2,[])[0]["status"],"geometry_trial")
    self.assertNotEqual(probe(pads,(0,0,1200,1000),pair,2,2,[],rounded_outline=spec())[0]["status"],"geometry_trial")
 def test_trace_via_full_radius_and_edge(self):
    self.assertFalse(R.whole_shape_inside(spec(),LineString([(.2,.2),(.7,.7)]),.05))
    self.assertTrue(R.whole_shape_inside(spec(),LineString([(4,.5),(10,.5)]),.49))
    self.assertFalse(R.whole_shape_inside(spec(),LineString([(4,.5),(10,.5)]),.51))
    self.assertFalse(R.whole_shape_inside(spec(),Point(.6,.6),.2))
    self.assertTrue(R.whole_shape_inside(spec(),Point(2.54,2.54),1.0))
    self.assertFalse(R.whole_shape_inside(spec(),Point(2.54,2.54),2.6))
 def test_actual_route_metrics_reject_corner_track_via_only_new_shape(self):
    p=dict(clearance_mil=6,edge_mil=4,net_layers={},rectangles=[],critical_pairs=[],critical_nets=[],widths={},width_mil=4)
    m=dict(refs=[],bounds=(0,0,1200,1000),parts={},counts={},rounded_outline=spec())
    track=dict(net='N',layer='TopLayer',x1=.25,y1=.25,x2=.5,y2=.5,w=.12)
    via=dict(net='N',x=.4,y=.4,pad=.3,hole=.15)
    for ts,vs,kind in (([track],[],'track'),([],[via],'via')):
        self.assertEqual(metrics(m,p,ts,vs,[])['edge_violations'],[dict(net='N',kind=kind)])
        old=dict(m);old.pop('rounded_outline')
        self.assertEqual(metrics(old,p,ts,vs,[])['edge_violations'],[])
 def test_final_actual_cam_archive_binding_and_defects(self):
    from layout_skill import SCRIPTS
    body={"polyType":"BOARD_OUTLINE","layerId":11,"path":["R",0,1000,1200,1000,0,100]}
    head='{"type":"DOCHEAD"}||{"docType":"PCB"}|\n'
    line='{"type":"POLY","id":"e1"}||'+json.dumps(body,separators=(",",":"))+'|\n'
    flash=b'%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.2*%\n%LPD*%\nG54D10*\nX500000Y500000D03*\nM02*'
    drill=b';TYPE=PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C0.50000\n%\nG05\nG90\nT01\nX5.00000Y5.00000\nM30'
    with tempfile.TemporaryDirectory() as d:
        a=Path(d)/"a.epcb2";a.write_text(head+line,encoding='utf8')
        content={'Gerber_BoardOutlineLayer.GKO':gko(),'Drill_PTH_Through.DRL':drill}
        for ext in ('GTL','GBL','GTS','GBS','GTO','GBO'):content['synthetic.'+ext]=flash
        def check(name,edits):
            path=Path(d)/name
            rows=dict(content);rows.update(edits)
            with zipfile.ZipFile(path,'x') as z:
                for n,v in rows.items():
                    if v is not None:z.writestr(n,v)
            return rounded_final_outline(a,path,SCRIPTS.parent)
        proof=check('good.zip',{})
        self.assertEqual(proof['actual_round_drill_count'],1)
        self.assertEqual(len(proof['actual_surface_geometry']),6)
        self.assertEqual(len(proof['final_archive_sha256']),64)
        with self.assertRaises(ValueError):check('bad-gko.zip',{'Gerber_BoardOutlineLayer.GKO':gko(99)})
        with self.assertRaises(ValueError):check('missing.zip',{'synthetic.GBO':None})
        with self.assertRaises(ValueError):check('bad-ink.zip',{'synthetic.GTO':flash.replace(b'X500000Y500000',b'X10000Y10000')})
        with self.assertRaises(ValueError):check('bad-drill.zip',{'Drill_PTH_Through.DRL':drill.replace(b'X5.00000Y5.00000',b'X0.10000Y0.10000')})
 def test_router_search_corner_masks_not_false_space(self):
    spec0=spec();margin=.2;mask=unary_union([box(*q["rect_mm"]) for q in R.corner_keepouts(spec0,margin)])
    # Sample strictly beyond exact inset: overapprox search mask must cover.
    for x in range(8,100,2):
        for y in range(8,100,2):
            if not R.point_inside(spec0,x,y,margin/R.MM):
                self.assertTrue(mask.covers(Point(x*R.MM,y*R.MM)),(x,y))
    self.assertFalse(mask.covers(Point(5,5)))
 def test_ground_generation_is_actual_grid_inside_guard(self):
    s=spec();g=R.polygon(s,R.MM);guard=outer_generation_region(g,{},rounded_outline=s)
    self.assertFalse(guard.covers(Point(.1,.1)))
    self.assertTrue(guard.covers(Point(6,.6)))
    path=R.shape_to_native_grid(guard);actual=geom_commands(path_commands(path))
    self.assertTrue(guard.covers(actual))
    self.assertTrue(all(abs(x*1e4-round(x*1e4))<1e-7 for x in path if isinstance(x,(int,float))))
    self.assertFalse(actual.covers(Point(.5,.5)))
    with self.assertRaises(ValueError):outer_generation_region(box(*g.bounds),{},rounded_outline=s)
    with self.assertRaises(ValueError):outer_generation_region(g,{})
 def test_native_exact_raw_outline_protection(self):
    body={"polyType":"BOARD_OUTLINE","layerId":11,"path":["R",0,1000,1200,1000,0,100]}
    head='{"type":"DOCHEAD"}||{"docType":"PCB"}|\n'
    line='{"type":"POLY","id":"e1"}||'+json.dumps(body,separators=(",",":"))+'|\n'
    with tempfile.TemporaryDirectory() as d:
        a=Path(d)/"a.epcb2";b=Path(d)/"b.epcb2"
        a.write_text(head+line,encoding='utf8');b.write_text(head+line,encoding='utf8')
        self.assertEqual(R.assert_preserved(a,b)["native_id"],"e1")
        b.write_text(head+line.replace('"layerId":11','"layerId": 11'),encoding='utf8')
        with self.assertRaises(ValueError):R.assert_preserved(a,b)
        b.write_text(head+line.replace(',0,100]',',0,0]'),encoding='utf8')
        with self.assertRaises(ValueError):R.assert_preserved(a,b)
 def test_actual_gko_closed_curvature(self):
    for backward in (False,True):
        receipt=R.verify_gko(spec(),gko(reverse=backward))
        self.assertEqual((receipt["line_count"],receipt["quarter_arc_count"]),(4,4))
        self.assertAlmostEqual(receipt["radius_mm"],2.54)
        self.assertEqual(receipt["outer_bounds_mm"],[0.,0.,30.48,25.4])
    self.assertRaises(ValueError,R.verify_gko,spec(),gko(99))
    self.assertRaises(ValueError,R.verify_gko,spec(),gko().replace(b'G03',b'G02',1))
    self.assertRaises(ValueError,R.verify_gko,spec(),gko().replace(b'J254000',b'J250000',1))
    self.assertRaises(ValueError,R.verify_gko,spec(),gko().replace(b'M02*',b'G01X100000Y100000D02*\nM02*'))
    self.assertRaises(ValueError,R.verify_gko,spec(),b'%FSLAX45Y45*%\n%MOMM*%\nM02*')
 def test_cam_positive_and_actual_drill_guard(self):
    self.assertEqual(R.verify_dark_shapes(spec(),[(True,Point(5,5).buffer(.4))])["dark_objects"],1)
    self.assertRaises(ValueError,R.verify_dark_shapes,spec(),[(True,box(.01,.01,.3,.3)),(False,box(0,0,1,1))])
    R.verify_holes(spec(),[(2.54,2.54,3.2)],[((5,5),(7,6),1)])
    self.assertRaises(ValueError,R.verify_holes,spec(),[(.6,.6,1)])
    self.assertRaises(ValueError,R.verify_holes,spec(),[],[((.6,.6),(5,5),1)])
 def test_fixed_marker_requires_actual_non_electrical_silk_only(self):
    part={"pins":{"1":""}}
    p=dict(num="1",centerX=0,centerY=0,padOffsetX=0,padOffsetY=0,plated=True,layerId=12,netName="",specialPad=[],hole=dict(holeType="ROUND",width=100,height=100),defaultPad=dict(padType="ELLIPSE",width=100,height=100))
    g=[dict(category="silk",mode="stroke",layer=3,width=4,paths=[[["CIRCLE",0,0,80]]]),dict(category="silk",mode="stroke",layer=3,width=4,paths=[[["M",0,40],["L",0,-40]]])]
    self.assertEqual(R.fixed_marker_radius(part,{"pad":p},g,[]),82)
    self.assertIsNone(R.fixed_marker_radius({"pins":{"1":"GND"}},{"pad":p},g,[]))
    self.assertIsNone(R.fixed_marker_radius(part,{"pad":dict(p,defaultPad=dict(padType="ELLIPSE",width=110,height=110))},g,[]))
    self.assertIsNone(R.fixed_marker_radius(part,{"pad":p},g+[dict(category="body")],[]))
    self.assertIsNone(R.fixed_marker_radius(part,{"pad":p},g,[{}]))
if __name__=="__main__":unittest.main()
