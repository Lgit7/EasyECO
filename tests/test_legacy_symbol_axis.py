"""Mixed coordinate fixture with a real local-style up component and legacy symbol row.
Synthetic IDs only, no private projects or official library copied.
"""
import sys,pathlib,argparse,tempfile,json,unittest
p=argparse.ArgumentParser(add_help=False);p.add_argument('--app',required=True);a,args=p.parse_known_args();sys.path.insert(0,str(pathlib.Path(a.app).resolve()));sys.argv=[sys.argv[0]]+args
from crosscheck import endpoint,sheet

class TestLegacySymbolAxis(unittest.TestCase):
 def test_mixed_rotate(self):
  for angle,out in [(0,(11,17)),(90,(13,21)),(180,(9,23)),(270,(7,19))]:
   c=dict(x=10,y=20,rotation=angle,yAxisDirection='up');self.assertEqual(endpoint(c,dict(x=1,y=3),read_mirror=True),out);self.assertEqual(endpoint(c,dict(x=1,y=3,yAxisDirection='down'),read_mirror=True),out)
 def test_explicit_up_unchanged(self):
  c=dict(x=10,y=20,rotation=90,yAxisDirection='up');self.assertEqual(endpoint(c,dict(x=1,y=3,yAxisDirection='up'),read_mirror=True),(7,21))
 def test_old_both_unmarked_preserved(self):
  self.assertEqual(endpoint(dict(x=10,y=20,rotation=90),dict(x=1,y=3)),(7,21))
 def test_mixed_mirror_read_only(self):
  c=dict(x=10,y=20,rotation=90,isMirror=True,yAxisDirection='up');p=dict(x=1,y=3)
  self.assertIsNone(endpoint(c,p));self.assertEqual(endpoint(c,p,read_mirror=True),(7,21))
  self.assertEqual(endpoint(c,dict(x=1,y=3,yAxisDirection='up'),read_mirror=True),(13,21))
 def test_symbol_preview_preserves_raw_axis_marker(self):
  from schematic_plan import symbol_lines
  with tempfile.TemporaryDirectory() as tmp:
   f=pathlib.Path(tmp)/'symbol.esch2'; b=[('DOCHEAD','s',dict(docType='SYMBOL',uuid='sym')),('PIN','p1',dict(partId='A',x=1,y=3,length=10,rotation=90)),('PIN','p2',dict(partId='A',x=2,y=4,length=10,rotation=0,yAxisDirection='up'))]
   f.write_text('\n'.join(json.dumps(dict(type=t,id=i))+'||'+json.dumps(o)+'|' for t,i,o in b)+'\n','utf8'); q=symbol_lines(f)['sym','A']; self.assertEqual(q[0][1:],(None,'PIN'));self.assertEqual(q[1][1:],('up','PIN'));self.assertEqual(q[0][0][0],(1,3));self.assertEqual(q[1][0][0],(2,4))
 def test_unknown_and_unsafe_axis_rejected(self):
  self.assertIsNone(endpoint(dict(x=10,y=20,rotation=0,yAxisDirection='up'),dict(x=1,y=3,yAxisDirection='weird')));self.assertIsNone(endpoint(dict(x=10,y=20,rotation=0,yAxisDirection='down'),dict(x=1,y=3,yAxisDirection='up')))
 def test_named_wire_and_nc_mapping(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=pathlib.Path(tmp)/'mixed.esch2';rows=[]
   def add(t,i,b):rows.append(json.dumps(dict(type=t,id=i))+'||'+json.dumps(b)+'|')
   add('DOCHEAD','sym',dict(docType='SYMBOL',uuid='sym'))
   add('PIN','p1',dict(partId='A',x=-10,y=-10));add('ATTR','n1',dict(parentId='p1',key='Pin Number',value='1'))
   add('PIN','p2',dict(partId='A',x=-10,y=10));add('ATTR','n2',dict(parentId='p2',key='Pin Number',value='2'))
   add('DOCHEAD','page',dict(docType='SCH_PAGE'))
   add('COMPONENT','c',dict(partId='A',x=100,y=100,rotation=0,yAxisDirection='up'))
   for n,k,v in [('a','Designator','U1'),('b','Symbol','sym'),('d','Footprint','fp')]:add('ATTR',n,dict(parentId='c',key=k,value=v))
   add('WIRE','w',{});add('LINE','l',dict(lineGroup='w',startX=90,startY=110,endX=80,endY=110,yAxisDirection='up'));add('ATTR','net',dict(parentId='w',key='NET',value='SIG'))
   add('ATTR','nc',dict(parentId='c-p2',key='NO_CONNECT',value='yes',x=90,y=90,yAxisDirection='up'))
   path.write_text('\n'.join(rows)+'\n','utf8');result=dict(sheet(path));self.assertEqual(result['U1']['pins'],{'1':'SIG','2':''});self.assertEqual(result['U1']['no_connect'],['2'])
   path.write_text(path.read_text().replace('"startY": 110','"startY": 90').replace('"endY": 110','"endY": 90'),'utf8');self.assertRaisesRegex(ValueError,'wired no-connect',lambda:dict(sheet(path)))
if __name__=='__main__':unittest.main()
