"""Protect all native atoms including embedded library records."""
import sys,json,unittest,tempfile,copy
from pathlib import Path as P
import argparse
if __name__=='__main__':
    cli=argparse.ArgumentParser(add_help=False);cli.add_argument('--app')
    args,remaining=cli.parse_known_args();sys.argv=[sys.argv[0],*remaining]
    if args.app:sys.path.insert(0,args.app)
if not any((P(str(x))/'via_neck_stage.py').is_file() for x in sys.path):sys.path.insert(0,str(P(__file__).resolve().parents[1]/'app'))
from via_neck_stage import compare_full_container
class FullNative(unittest.TestCase):
 def setUp(self):
  def row(t,i,v):return ({'type':t,'id':i,'ticket':1},v)
  def head(dc,uuid):return row('DOCHEAD','',dict(docType=dc,uuid=uuid,client='a'*16,updateTime=100,version='100',authoring='fixed'))
  self.a=[head('FOOTPRINT','f'),row('PAD','a',{'padShape':'ROUND'}),head('DEVICE','d'),row('META','d',{'name':'stable'}),head('PCB','b'),
          row('NET','g',{'netName':'GND'}),row('PAD_NET','p',{'netName':'GND'}),row('TEXT','t',{'text':'hello'}),row('STRING','s',{'text':'old'}),
          row('UNKNOWN_NATIVE_PRIMITIVE','u',{'value':7}),row('VIA','v',{'netName':'GND','viaDiameter':24,'holeDiameter':12}),
          row('POUR','pour',{'netName':'GND','layerId':1}),row('POURED','["POURED","pour"]',{'pourFill':[1]}),row('ATTR','k',{'value':'unchanged'})]
  self.b=copy.deepcopy(self.a);self.b[4][1].update(client='b'*16,updateTime=101,version='101');self.b[10][1]['viaDiameter']=26;self.b[12][1]['pourFill']=[2]
 def go(self):
  with tempfile.TemporaryDirectory()as t:
   f=P(t)/'old';g=P(t)/'new'
   for path,data in ((f,self.a),(g,self.b)):
    path.write_text(''.join(json.dumps(h)+'||'+json.dumps(v)+'|\n' for h,v in data),encoding='utf8')
   return compare_full_container(f,g,{'v':[24,26]})
 def test_only_approved_delta(self):
  p=self.go();self.assertEqual(p['changed_via_ids'],['v']);self.assertEqual(p['changed_poured_cache_ids'],['pour']);self.assertEqual(p['session_head_change_count'],1)
 def test_footprint(self):self.b[1][1]['padShape']='OTHER';self.assertRaises(ValueError,self.go)
 def test_embedded_device(self):self.b[3][1]['name']='replaced';self.assertRaises(ValueError,self.go)
 def test_pad_net(self):self.b[6][1]['netName']='OTHER';self.assertRaises(ValueError,self.go)
 def test_text_string_attributes(self):
  for i in (7,8,13):
   old=copy.deepcopy(self.b[i]);self.b[i][1]['unexpected']='different';self.assertRaises(ValueError,self.go);self.b[i]=old
 def test_unknown_primitive(self):self.b[9][1]['value']=8;self.assertRaises(ValueError,self.go)
 def test_unknown_add(self):self.b.append(({'type':'NEW','ticket':1,'id':'ab'},{'value':'x'}));self.assertRaises(ValueError,self.go)
 def test_hidden_header(self):self.b[7][0]['ticket']=2;self.assertRaises(ValueError,self.go)
 def test_changed_drill(self):self.b[10][1]['holeDiameter']=14;self.assertRaises(ValueError,self.go)
 def test_unrelated_head_field(self):self.b[4][1]['authoring']='replaced';self.assertRaises(ValueError,self.go)
 def test_fake_session_version(self):self.b[4][1]['version']='102';self.assertRaises(ValueError,self.go)
 def test_revision_backwards(self):self.b[4][1].update(updateTime=90,version='90');self.assertRaises(ValueError,self.go)
 def test_embedded_dochead(self):self.b[0][1].update(client='b'*16,updateTime=101,version='101');self.assertRaises(ValueError,self.go)
 def test_no_final_copper(self):self.b[12][1]['pourFill']=[];self.assertRaises(ValueError,self.go)
 def test_pour_definition(self):self.b[11][1]['netName']='OTHER';self.assertRaises(ValueError,self.go)
 def test_cache_unknown_owner(self):
  self.a[12][0]['id']=self.b[12][0]['id']='["POURED","missing"]';self.assertRaises(ValueError,self.go)
 def test_bool_int_not_same_unknown(self):
  self.a[9][1]['value']=True;self.b[9][1]['value']=1;self.assertRaises(ValueError,self.go)
 def test_numeric_type_not_same(self):
  self.b[9][1]['value']=7.0;self.assertRaises(ValueError,self.go)
 def test_unchanged_nonfinite(self):
  self.a[9][1]['value']=float('nan');self.b[9][1]['value']=float('nan');self.assertRaises(ValueError,self.go)
 def test_non_ground_cache(self):
  self.a[11][1]['netName']='VCC';self.b[11][1]['netName']='VCC';self.assertRaises(ValueError,self.go)
 def test_non_integer_layer_cache(self):
  self.a[11][1]['layerId']=True;self.b[11][1]['layerId']=True;self.assertRaises(ValueError,self.go)
if __name__=='__main__':unittest.main()
