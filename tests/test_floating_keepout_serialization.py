"""Synthetic adversarial guard tests. Fixtures are not board/native results."""
import copy,json,sys,unittest,zipfile,tempfile,hashlib
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import floating_keepout_serialization as m
class ExactDelta(unittest.TestCase):
 def setUp(self):
  self.base=[('LINE','wire',{'width':6}),('PAD_NET','pad',{'padNet':'P'})]
  self.op={'saved':True,'rebuilt':1,'before':[],'after':[{'id':'p','layer':1,'net':'P','islands':False}],'created':['p'],'keepoutCreated':['guard']}
  self.new=self.base+[('NET',m.ID,m.BODY),('REGION','guard',{}),('POUR','p',{'netName':'P','layerId':1,'keepIsland':False}),
      ('POURED','["POURED","p"]',{'pourFill':[1]}),('PRIMITIVE','["PRIMITIVE","ALL",0]',{'color':None,'display':True})]
  self.base=copy.deepcopy(self.base);self.new=copy.deepcopy(self.new);self.ids=['guard']
 def runcheck(self): return m._rows_delta(self.base,self.new,[{}],self.ids,self.op)
 def rejects(self):
  with self.assertRaises(ValueError):self.runcheck()
 def test_exact(self):self.assertEqual(self.runcheck(),['["PRIMITIVE","ALL",0]'])
 def test_duplicate_net(self):self.new.extend([self.new[2]]);self.rejects()
 def test_extra_net(self):self.new.append(('NET','["NET","P2"]',dict(m.BODY)));self.rejects()
 def test_absent_net(self):del self.new[2];self.rejects()
 def test_inexact_net(self):self.new[2][2]['retLine']=False;self.rejects()
 def test_unknown_display(self):self.new.append(('PRIMITIVE','["PRIMITIVE","CUSTOM",0]',{'color':None}));self.rejects()
 def test_display_with_physical_geometry(self):self.new[-1][2]['path']=[1,3];self.rejects()
 def test_bool_int_display(self):self.new[-1][2]['display']=1;self.rejects()
 def test_missing_guard(self):del self.new[3];self.rejects()
 def test_added_guard(self):self.new.append(('REGION','extraneous',{}));self.rejects()
 def test_guard_id_changed(self):self.ids=['another'];self.rejects()
 def test_changed_old_track(self):self.new[0][2]['width']=7;self.rejects()
 def test_changed_named_pin(self):self.new[1][2]['padNet']='';self.rejects()
 def test_missing_existing_pad(self):del self.new[1];self.rejects()
 def test_unknown_new_keepin(self):self.new.append(('FILL','x',{'netName':'P'}));self.rejects()
 def test_unknown_graphic(self):self.new.append(('POLY','x',{}));self.rejects()
 def test_zero_rebuild(self):self.op['rebuilt']=0;self.rejects()
 def test_missing_cache(self):del self.new[5];self.rejects()
 def test_different_net_pour(self):self.new[4][2]['netName']='V';self.rejects()
 def test_existing_pour(self):self.base.append(self.new[4]);self.rejects()
class Islands(unittest.TestCase):
 def setUp(self):
  self.key='J_1';self.f={'physical_float_probe':{'pin_name':self.key}}
  q={'contacts':[self.key],'copper_shape_sha256':{'1':'a'*64,'2':'b'*64}}
  self.cam={phase:{'unnamed_land_evidence':{self.key:copy.deepcopy(q)}} for phase in ('before','after')}
 def verify(self):return m.isolated_lands(self.cam,self.f)
 def test_exact_isolation(self):self.assertEqual(self.verify()['contacts'],[self.key])
 def test_repour_added_spur(self):
  self.cam['after']['unnamed_land_evidence'][self.key]['copper_shape_sha256']['1']='b'*64
  with self.assertRaises(ValueError):self.verify()
 def test_hidden_via(self):
  self.cam['before']['unnamed_land_evidence'][self.key]['contacts'].append('via:1')
  with self.assertRaises(ValueError):self.verify()
 def test_missing_layer(self):
  self.cam['after']['unnamed_land_evidence'][self.key]['copper_shape_sha256'].pop('2')
  with self.assertRaises(ValueError):self.verify()
 def test_second_blank(self):
  self.cam['before']['unnamed_land_evidence']['J_2']={}
  with self.assertRaises(ValueError):self.verify()
class Probe(unittest.TestCase):
 def setUp(self):
  self.p={'lengthUnit':'mil','pins':{'fields':['PIN_NO','PIN_NAME','PIN_TYPE','NET_NAME','PIN_X','PIN_Y'],
    'rows':[[1,'J_1','DIP','NET_1',10,10],[2,'J_1','DIP','NET_1',10,10],[3,'J_2','SMD','GND',10,20]]}}
  self.ids={'J':{'pins':{'1':'','2':'GND'}}};self.f={'physical_pad_count':2,'float_endpoint':['J','1']}
 def check(self,second=None):
  import io
  def buf(obj):
   b=io.BytesIO()
   with zipfile.ZipFile(b,'w') as z:z.writestr('FlyingProbeTesting.json',json.dumps(obj))
   b.seek(0);return b
  return m.probes(buf(self.p),buf(second or self.p),self.f,self.ids)
 def test_unique_label_without_remap(self): self.assertFalse(self.check()['alias_assigned'])
 def test_alias_of_ground(self):
  for r in self.p['pins']['rows'][:2]:r[3]='GND'
  with self.assertRaises(ValueError):self.check()
 def test_changed_manufacturing_alias(self):
  q=copy.deepcopy(self.p);q['pins']['rows'][0][3]='NET_2'
  with self.assertRaises(ValueError):self.check(q)
 def test_ambiguous_blank_pad_drill(self):
  self.p['pins']['rows'][1][4]+=1
  with self.assertRaises(ValueError):self.check()
 def test_missing_known_pin(self):
  self.p['pins']['rows'].pop()
  with self.assertRaises(ValueError):self.check()
 def test_named_pin_mismatch(self):
  self.p['pins']['rows'][2][3]='VSS'
  with self.assertRaises(ValueError):self.check()
 def test_duplicate_probe_number(self):
  self.p['pins']['rows'][1][0]=1
  with self.assertRaises(ValueError):self.check()
class GuardShape(unittest.TestCase):
 def setUp(self):
  self.id='guard';self.o=dict(partitionId='',groupId=0,layerId=1,width=.2,name='',regionType='PROHIBIT',
   prohibitType=['TRACK','VIA','COPPER','FILL'],path=[[0,0,'L',1,0,1,1,0,1,0,0]],locked=False,zIndex=-1)
 def runcheck(self):
  with patch.object(m,'read_created_keepouts',return_value=[{'id':self.id}]):
   return m._guards('unused',[('REGION',self.id,self.o)],[],[{'ref':'X','layer':1}],[self.id])
 def test_rectangle(self):self.assertEqual(self.runcheck(),[{'id':self.id}])
 def test_hidden_contour(self):
  self.o['path'].append(self.o['path'][0])
  with self.assertRaises(ValueError):self.runcheck()
 def test_crossing_path(self):
  self.o['path']=[[0,0,'L',1,1,1,0,0,1,0,0]]
  with self.assertRaises(ValueError):self.runcheck()
 def test_inherited_region_net(self):
  self.o['netName']='PGND'
  with self.assertRaises(ValueError):self.runcheck()
if __name__=='__main__':unittest.main()
