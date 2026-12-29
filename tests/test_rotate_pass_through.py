import argparse,pathlib,sys,unittest
p=argparse.ArgumentParser(add_help=False);p.add_argument('--app',required=True);a,args=p.parse_known_args();sys.path.insert(0,str(pathlib.Path(a.app).resolve()));sys.argv=[sys.argv[0]]+args
from skill_pipeline import layout_rules
class TestRotatePassThrough(unittest.TestCase):
 def test_explicit_true_false(self):
  for flag in (False,True):self.assertIs(layout_rules({'rotate_components':flag})['rotate_components'],flag)
 def test_unset_no_default(self):self.assertNotIn('rotate_components',layout_rules({'board_mm':[10,10]}))
 def test_no_coercion(self):
  for val in (1,0,None,[],{},'true','false'):
   with self.subTest(val=val):
    with self.assertRaisesRegex(ValueError,'explicit boolean'):layout_rules({'rotate_components':val})
 def test_whitelist_unchanged(self):
  self.assertEqual(layout_rules({'board_mm':[10,10],'connectors':{},'rotate_components':True,'publish':True,'authorization':True,'arbitrary':'x'}),{'board_mm':[10,10],'connectors':{},'rotate_components':True})
if __name__=='__main__':unittest.main()
