"""Synthetic strict circular milling contour evidence, no native release."""
import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from shapely.geometry import box
from milled_cutout import *

def fixture():
    return [('FILL','circle',dict(layerId=12,locked=True,netName='',fillStyle='SOLID',isBridgingCopper=False,networkList=[],refs=[],width=.1,path=[['CIRCLE',10/MM,10/MM,3/MM]]))]
def gko():
    return b'%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.254*%\n%ADD11C,0.0254*%\nG75*\nG04 Rect Start*\nG54D10*\nG01X0Y0D02*\nG01X0Y2000000D01*\nG01X2000000Y2000000D01*\nG01X2000000Y0D01*\nG01X0Y0D01*\nG04 Rect End*\nG04 Circle Start*\nG54D11*\nG01X700000Y1000000D02*\nG03X1300000Y1000000I300000J0D01*\nG03X700000Y1000000I-300000J0D01*\nG04 Circle End*\nM02*\n'
class MilledCutout(unittest.TestCase):
    def setUp(self):
        self.rows=fixture();self.cuts=native_cutouts(self.rows);self.outer=box(0,0,20,20);self.copper={1:box(1,1,3,3),2:box(14,14,16,16)}
    def test_exact_native_and_gko(self):
        out=physical_outline(self.outer,self.cuts)
        self.assertEqual(len(out.interiors),1);self.assertLess(out.area,400-math.pi*9)
        p=verify_gko(self.cuts,gko(),self.copper,self.outer.bounds)
        self.assertEqual(len(p),1);self.assertEqual(p[0]['gko']['center_mm'],[10,10]);self.assertAlmostEqual(p[0]['gko']['radius_mm'],3)
        self.assertEqual(p[0]['actual_copper_inside_mm2'],{'1':0.,'2':0.})
    def test_unqualified_native_objects_rejected(self):
        for k,v in [('locked',False),('netName','GND'),('fillStyle','HATCH'),('isBridgingCopper',True),('networkList',['GND']),('refs',['U1']),('width',2),('path',[['R',1,1,2,2,0]])]:
            r=fixture();r[0][2][k]=v
            with self.assertRaises(ValueError):native_cutouts(r)
    def test_exact_hole_free_native_partition(self):
        r=box(6,6,14,14)
        require_clearance_exclusions(self.cuts,[r],.35)
        g=self.outer.difference(r)
        from shapely.ops import unary_union
        p=split_hole_polygon(g,[r])
        self.assertEqual(len(p),2);self.assertTrue(unary_union(p).equals(g))
        self.assertEqual(sum(q.intersection(r).area for q in p),0.)
    def test_missing_or_insufficient_cutout_clearance_rejected(self):
        for r in ([],[box(7,7,13,13)],[box(6,6,9,14)]):
            with self.assertRaises(ValueError):require_clearance_exclusions(self.cuts,r,.35)
        with self.assertRaises(ValueError):split_hole_polygon(self.outer.difference(box(6,6,14,14)),[box(5,5,14,14)])
    def test_no_native_cutout_no_new_claim(self):
        self.assertEqual(native_cutouts([]),[]);self.assertIs(physical_outline(self.outer,[]),self.outer);self.assertEqual(verify_gko([],b'',self.copper,self.outer.bounds),[])
    def test_cutout_outside_or_overlapping_rejected(self):
        for c in [dict(self.cuts[0],center_mm=[1,1]),dict(self.cuts[0],id='another',center_mm=[12,10])]:
            with self.assertRaises(ValueError):physical_outline(self.outer,[*self.cuts,c])
    def test_offset_radius_and_unclosed_arc_rejected(self):
        for a,b in [(b'X700000Y1000000',b'X700001Y1000000'),(b'I-300000J0',b'I-200000J0'),(b'X1300000Y1000000',b'X1300000Y1000001'),(b'G03X700000',b'G02X700000')]:
            with self.assertRaises(ValueError):verify_gko(self.cuts,gko().replace(a,b),self.copper,self.outer.bounds)
    def test_native_gko_wrong_center(self):
        with self.assertRaises(ValueError):verify_gko([dict(self.cuts[0],center_mm=[10,11])],gko(),self.copper,self.outer.bounds)
    def test_units_or_unknown_drilllike_flash_rejected(self):
        for a,b in [(b'%MOMM*%',b'%MOIN*%'),(b'M02*',b''),(b'0.0254*%',b'0.254*%'),(b'G04 Circle End*',b'G04 Circle End*\nG01X1000000Y1000000D03*')]:
            with self.assertRaises(ValueError):verify_gko(self.cuts,gko().replace(a,b),self.copper,self.outer.bounds)
    def test_unbound_concatenated_or_wrong_outer_contour_rejected(self):
        for a,b in [(b'G75*',b'G75*G01X100Y100D03*'),(b'G75*',b'G75*\nM02*'),(b'G75*',b'G75*\nG75*'),(b'G75*',b'G04 fake*G01X100Y100D03*'),(b'X2000000Y0D01*',b'X1999999Y0D01*'),(b'X0Y0D01*',b'X0Y1D01*')]:
            with self.assertRaises(ValueError):verify_gko(self.cuts,gko().replace(a,b),self.copper,self.outer.bounds)
        with self.assertRaises(ValueError):verify_gko(self.cuts,gko(),self.copper,[0,0,21,20])
    def test_exact_drill_member_inventory(self):
        class Archive:
            def __init__(self,members):self.members=members
            def namelist(self):return self.members
            def read(self,name):return [(1.,2.,.3)]
        primary='Drill_PTH_Through.DRL';via='Drill_PTH_Through_Via.DRL';npth='Drill_NPTH_Through.DRL'
        verify_drill_members(Archive([primary,via]),[(1.,2.,.3)],lambda x:x,False)
        for members in ([primary,primary],[primary,via,via],[primary,'unexpected.DRL'],[primary,npth],[via]):
            with self.assertRaises(ValueError):verify_drill_members(Archive(members),[(1.,2.,.3)],lambda x:x,False)
        with self.assertRaises(ValueError):verify_drill_members(Archive([primary,via]),[(2.,2.,.3)],lambda x:x,False)
    def test_actual_milled_legend_both_faces(self):
        class Archive:
            def __init__(self,files):self.files=files
            def namelist(self):return list(self.files)
            def read(self,name):return self.files[name]
        top='Gerber_TopSilkscreenLayer.GTO';bottom='Gerber_BottomSilkscreenLayer.GBO'
        files={top:[(True,box(1,1,2,2))],bottom:[]}
        proof=verify_archive_legend(self.cuts,Archive(files),lambda x:x)
        self.assertEqual(proof[0]['actual_legend_inside_mm2'],{'1':0.,'2':0.})
        self.assertIsNone(proof[0]['nearest_ink_mm']['2'])
        for side in (top,bottom):
            bad=dict(files);bad[side]=[(True,box(9,9,10,10))]
            with self.assertRaises(ValueError):verify_archive_legend(self.cuts,Archive(bad),lambda x:x)
        for bad in ({top:files[top]},dict(files,**{'extra.GTO':files[top]})):
            with self.assertRaises(ValueError):verify_archive_legend(self.cuts,Archive(bad),lambda x:x)
    def test_actual_milling_overlap_rejected(self):
        c=dict(self.copper);c[1]=c[1].union(box(9,9,10,10))
        with self.assertRaises(ValueError):verify_gko(self.cuts,gko(),c,self.outer.bounds)
    def test_drill_intersection_rejected_not_retyped(self):
        verify_drills(self.cuts,[(1,1,.3)],[])
        for h in [(10,10,6),(13.1,10,.3),(10,10,.2)]:
            with self.assertRaises(ValueError):verify_drills(self.cuts,[h],[])
        with self.assertRaises(ValueError):verify_drills(self.cuts,[],[((8,10),(15,10),.3)])
    def test_duplicate_circle_rejected(self):
        circle=gko().split(b'G04 Circle Start*')[1].split(b'M02*')[0]
        z=gko().replace(b'M02*',b'G04 Circle Start*'+circle+b'M02*')
        with self.assertRaises(ValueError):verify_gko(self.cuts,z,self.copper,self.outer.bounds)
if __name__=='__main__':unittest.main(verbosity=2)
