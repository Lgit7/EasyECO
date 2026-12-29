"""Synthetic locked washer/NPTH proof; not native board or release evidence."""
import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from shapely.geometry import Point,box
from shapely.ops import unary_union
from mechanical_copper import drill_parse,require_existing_keepouts,verify_and_remove,verified_visual_fixed

def fixture():
    mm=.0254;center=4/mm;diameter=2/mm;left=2/mm;height=4/mm
    pad=dict(locked=True,layerId=12,plated=False,netName='',num='',hole={'holeType':'ROUND','width':diameter,'height':diameter},
        defaultPad={'padType':'ELLIPSE','width':diameter,'height':diameter},centerX=center,centerY=center,specialPad=[],padOffsetX=0,padOffsetY=0,
        topSolderExpansion=0,bottomSolderExpansion=0,topPasteExpansion=-diameter,bottomPasteExpansion=-diameter)
    r=dict(locked=True,regionType='PROHIBIT',prohibitType=['COPPER'],layerId=1,path=[['R',left,6/mm,height,height,0,0]])
    rows=[('PAD','hole',pad),('REGION','r1',r),('REGION','r2',dict(r,layerId=2))]
    return rows,box(0,0,20,20)

class Archive:
    def __init__(self,raw=None):
        self.raw=raw or b';TYPE=NON_PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C2.00000\n%\nG05\nG90\nT01\nX4.0Y4.0\nM30\n'
    def namelist(self):return ['Drill_NPTH_Through.DRL']
    def read(self,name):
        if name!='Drill_NPTH_Through.DRL':raise KeyError(name)
        return self.raw

class MechanicalCopper(unittest.TestCase):
    def setUp(self):
        self.rows,self.outline=fixture()
        self.flash=Point(4,4).buffer(1,quad_segs=32)
        self.signal=box(10,10,12,12)
        self.copper={l:unary_union([self.flash,self.signal]) for l in (1,2)}
        self.archive=Archive()
    def run_cam(self,rows=None,archive=None,copper=None):
        return verify_and_remove(rows or self.rows,self.outline,archive or self.archive,copper or self.copper)
    def test_exact_pair(self):
        p=require_existing_keepouts(self.rows,self.outline,[{'id':'r1'},{'id':'r2'}])
        self.assertEqual(len(p),1)
    def visual_fixture(self):
        d=self.rows[0][2]['hole']['width'];x=self.rows[0][2]['centerX'];y=self.rows[0][2]['centerY']
        return dict(id='hole',ref='',pin='',net='',plated=False,layer=12,x=x,y=y,hole={'type':'ROUND','width':d,'height':d,'dx':0,'dy':0},shape={'type':'ELLIPSE','width':d,'height':d})
    def test_visual_standalone_exact(self):
        self.assertEqual(set(verified_visual_fixed(self.rows,self.outline,[self.visual_fixture()])),{'hole'})
    def test_visual_standalone_mismatch_rejected(self):
        for k,v in [('id','other'),('net','GND'),('plated',True),('layer',1),('x',3),('instance',{'layer':1})]:
            with self.assertRaises(ValueError):verified_visual_fixed(self.rows,self.outline,[dict(self.visual_fixture(),**{k:v})])
        for pads in ([],[self.visual_fixture(),self.visual_fixture()]):
            with self.assertRaises(ValueError):verified_visual_fixed(self.rows,self.outline,pads)
    def test_unknown_or_unpaired_keepout_rejected(self):
        for r in [[{'id':'r1'}],[{'id':'r1'},{'id':'r2'},{'id':'other'}]]:
            with self.assertRaises(ValueError):require_existing_keepouts(self.rows,self.outline,r)
        for change in ('locked','prohibitType'):
            rows=copy.deepcopy(self.rows);rows[1][2][change]=False if change=='locked' else ['TRACK']
            with self.assertRaises(ValueError):require_existing_keepouts(rows,self.outline,[{'id':'r1'},{'id':'r2'}])
    def test_extra_native_standalone_rejected(self):
        rows=copy.deepcopy(self.rows);rows.append(('PAD','other',dict(rows[0][2],centerX=300)))
        with self.assertRaises(ValueError):self.run_cam(rows)
    def test_positive_actual_void_removed_only(self):
        out,ev=self.run_cam()
        for layer in (1,2):
            self.assertTrue(out[layer].equals(self.signal))
            self.assertAlmostEqual(ev['holes'][0]['area'][str(layer)]['raw_flash_inside_drill_mm2'],self.flash.area)
        self.assertEqual(ev['holes'][0]['drill_mm'],[4.,4.,2.])
    def test_no_raw_flash_is_valid(self):
        out,ev=self.run_cam(copper={1:self.signal,2:self.signal})
        self.assertTrue(out[1].equals(self.signal));self.assertEqual(ev['holes'][0]['area']['1']['raw_flash_inside_drill_mm2'],0.)
    def test_keepout_extra_copper_rejected(self):
        outlying=box(5.1,3.8,5.9,4.2)
        for layer in (1,2):
            c=dict(self.copper);c[layer]=c[layer].union(outlying)
            with self.assertRaises(ValueError):self.run_cam(copper=c)
    def test_annular_flash_rejected(self):
        c=dict(self.copper);c[2]=c[2].union(Point(4,4).buffer(1.01))
        with self.assertRaises(ValueError):self.run_cam(copper=c)
    def test_stitch_bridge_rejected(self):
        c=dict(self.copper);c[1]=c[1].union(box(4.5,3.9,10.5,4.1))
        with self.assertRaises(ValueError):self.run_cam(copper=c)
    def test_drill_identity_and_inventory(self):
        for a,b in [(b'X4.0Y4.0',b'X4.1Y4.0'),(b'2.00000',b'1.90000'),(b'X4.0Y4.0',b'X4.0Y4.0\nX8.0Y8.0')]:
            with self.assertRaises(ValueError):self.run_cam(archive=Archive(self.archive.raw.replace(a,b)))
    def test_duplicate_or_additional_npth_member_rejected(self):
        for files in ([],[self.archive.namelist()[0]]*2,self.archive.namelist()+['Drill_NPTH_Other.DRL']):
            z=Archive();z.namelist=lambda:files
            with self.assertRaises(ValueError):self.run_cam(archive=z)
    def test_fail_closed_parser(self):
        for a,b in [(b'NON_PLATED',b'PLATED'),(b'G90',b'G91'),(b'M30',b''),(b'X4.0Y4.0',b'X4.0Y4.0G85X5.0Y5.0'),(b'T01C2.00000',b'T01C2.00000\nT01C3.00000'),(b'X4.0Y4.0',b'X4.0Y4.0\nX4.0Y4.0')]:
            with self.assertRaises(ValueError):drill_parse(self.archive.raw.replace(a,b))
    def test_nonqualified_no_geometry_changes(self):
        copper=dict(self.copper);o,e=self.run_cam(rows=[('POLY','mock',{})],copper=copper)
        self.assertEqual(e,{});self.assertIs(o,copper)

if __name__=='__main__':unittest.main(verbosity=2)
