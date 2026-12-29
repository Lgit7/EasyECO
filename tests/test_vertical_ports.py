"""Synthetic no-file layout tests. Never imply assembly/manufacturing review."""
import argparse, pathlib,sys,unittest,math,copy
from pathlib import Path
p=argparse.ArgumentParser(add_help=False);p.add_argument('--app',required=True);a,args=p.parse_known_args();sys.path.insert(0,str(Path(a.app).resolve()));sys.argv=[sys.argv[0]]+args
from skill_layout_stage import pack,realised,assess,MM,vertical_connector_angles

def shape(w,h,a):
 if a in (90,270):w,h=h,w
 return dict(box=(-w/2,-h/2,w/2,h/2),padbox=(-w/2+1,-h/2+1,w/2-1,h/2-1),pads=[])

def fixture():
 # 56mm horizontal connector does not fit 52mm board; bound rotation turns it upright.
 f=(0,-68/MM,52/MM,0);o={r:{a:shape(56/MM,6/MM,a) for a in angles} for r,angles in [('H1',[90]),('H2',[270])]};o['U1']={0:shape(10/MM,10/MM,0)}
 parts={r:{'angle':0,'pins':{'1':'SIG'}} for r in o};parts['U1']['pins']={'1':'SIG'}
 ports={r:{'kind':'vertical','rotation_angles_deg':list(o[r]),'rotation_evidence':'synthetic top entry mechanism','vertical_edge':wall,'edge_evidence':'synthetic row access','footprint':'x','evidence':'synthetic'} for r,wall in [('H1','left'),('H2','right')]}
 return dict(parts=parts,o=o,groups={'U1':list(o)},owner={r:'U1' for r in o},ports=ports,known={'SIG'},supply=set(),ground=[],peers={'SIG':list(o)},fixed={},links={},static_mechanical=[],mechanical_axis=None,visual={'footprint_bindings':{r:'x' for r in o}},power_topology=dict(stages=[],pairs=[],roles={},blockers=[]),reference=dict(groups={'U1':list(o)},confirmed_pins=[],blocked=[],verified=[])), f
class TestVerticalPort(unittest.TestCase):
 def test_explicit_rotation_validation(self):
  valid=dict(rotation_angles_deg=[90,270],rotation_evidence='fixture proved',vertical_edge='right',edge_evidence='mating access')
  self.assertEqual(vertical_connector_angles({},0,False,'J1'),[0]);self.assertEqual(vertical_connector_angles(valid,270,True,'J1'),[270]);self.assertEqual(vertical_connector_angles(valid,0,False,'J1'),[90,270])
  for change in [dict(rotation_evidence=''),dict(rotation_angles_deg=[90,90]),dict(rotation_angles_deg=[45]),dict(rotation_angles_deg=[True]),dict(vertical_edge='diagonal'),dict(edge_evidence='')]:
   with self.subTest(change=change):
    with self.assertRaises(ValueError):vertical_connector_angles(dict(valid,**change),0,False,'J1')
  with self.assertRaisesRegex(ValueError,'fixed connector'):vertical_connector_angles(valid,0,True,'J1')
  with self.assertRaisesRegex(ValueError,'explicit allowed rotations'):vertical_connector_angles(dict(vertical_edge='right'),0,False,'J1')
 def test_assess_rejects_shift_off_required_edge(self):
  m,f=fixture();pos=pack(m,f,0,.35/MM,.4/MM);r=pos['H1'];pos['H1']=(r[0]+1/MM,r[1],r[2]);a=assess(m,f,pos,[],dict(edge_mm=.35,assembly_gap_mm=.4));self.assertIn('explicit vertical connector edge H1',a['issues'])
 def test_horizontal_too_wide_fails_not_grows_board(self):
  m,f=fixture();m['ports']['H1'].pop('rotation_angles_deg');m['ports']['H1'].pop('vertical_edge');m['o']['H1']={0:shape(56/MM,6/MM,0)}
  with self.assertRaisesRegex(ValueError,'no legal position'):pack(m,f,0,.35/MM,.4/MM)
 def test_opposite_edges_distinct_styles_and_alignment(self):
  m,f=fixture();ys=[]
  for style in range(3):
   pos=pack(m,f,style,.35/MM,.4/MM);b,_,_=realised(m,'H1',pos['H1']);q,_,_=realised(m,'H2',pos['H2']);self.assertAlmostEqual(b[0]*MM,.35);self.assertAlmostEqual((f[2]-q[2])*MM,.35);self.assertEqual(pos['H1'][2],90);self.assertEqual(pos['H2'][2],270);self.assertAlmostEqual(pos['H1'][1],pos['H2'][1]);ys.append(round(pos['H1'][1],5))
  self.assertEqual(len(set(ys)),3)
 def test_fixed_obstruction_remains_blocked(self):
  m,f=fixture();m['fixed']['U1']=(f[0]+3/MM,-34/MM,0)
  with self.assertRaisesRegex(ValueError,'no legal position'):pack(m,f,0,.35/MM,.4/MM)
if __name__=='__main__':unittest.main()
