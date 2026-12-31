import unittest,zipfile,io,tempfile
from pathlib import Path
from derived_gerber_fs46 import checked_transform,derive_bytes,verify,sha,canonical
from finish_gerber_bounds import read_ops
from skill_copper_stage import drill_points
from unittest.mock import patch
def layer(name,ops,extra=()):
    return ('%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.2*%\nG75*\nG04 '+name+' Start*\n'+'\n'.join([*extra,*ops])+'\nG04 '+name+' End*\nM02*\n').encode()
poly=['G36*','G01X0Y0D02*','G01X1000000Y0D01*','G01X1000000Y0D01*','G01X1000000Y1000000D01*','G01X0Y1000000D01*','G01X0Y0D01*','G37*']
names=['Gerber_TopLayer.GTL','Gerber_BottomLayer.GBL','Gerber_TopSilkscreenLayer.GTO','Gerber_BottomSilkscreenLayer.GBO','Gerber_TopSolderMaskLayer.GTS','Gerber_BottomSolderMaskLayer.GBS','Gerber_BoardOutlineLayer.GKO','Gerber_DrillDrawingLayer.GDD','Drill_PTH_Through.DRL','FlyingProbeTesting.json','ReadMe.txt']
def makezip(more=(),data=None):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as z:
        for n in names+list(more):
            part=layer('Copper',poly) if n.endswith(('.GTL','.GBL')) else layer('Image',poly) if n.endswith('GDD') else layer('Track',['G54D10*','G01X1Y1D02*','G01X2Y2D01*']) if '.G' in n else b'unchanged auxiliary data'
            z.writestr(n,(data or {}).get(n,part))
    return out.getvalue()
class Cases(unittest.TestCase):
 def test_exact_reversible(self):
    raw=layer('Copper',poly);out,r=checked_transform(raw,'a.GTL')
    self.assertEqual(len(r['removed']),1);rem=r['removed'][0];self.assertEqual(rem['xy_ticks'],[1000000,0]);self.assertEqual(rem['state']['mode'],1)
    self.assertEqual(out.count(b'G01X1000000Y0D01*'),1);self.assertEqual(r['raw_member_sha256'],sha(raw));self.assertEqual(r['derived_member_sha256'],sha(out));self.assertEqual(len(read_ops(out)),1)
 def test_no_mode_transition_erasure(self):
    a=poly.copy();a.insert(2,'G01X0Y0D01*')
    with self.assertRaises(ValueError):checked_transform(layer('Copper',a),'a.GTL')
 def test_no_outer_erasure(self):
    raw=layer('Track',['G54D10*','G01X1Y1D02*','G01X1Y1D01*','G01X1Y1D03*','G03X1Y1I1J0D01*'])
    out,r=checked_transform(raw,'a.GTL');self.assertEqual(out,raw);self.assertFalse(r['removed'])
 def test_no_real_sweep_deleted(self):
    a=poly.copy();a[3]='G01X1000001Y0D01*'
    raw=layer('Copper',a);out,r=checked_transform(raw,'a.GTL');self.assertEqual(out,raw);self.assertFalse(r['removed'])
 def test_no_linear_region_arc(self):
    a=poly.copy();a[3]='G03X1000000Y0I500000J0D01*'
    with self.assertRaises(ValueError):checked_transform(layer('Copper',a),'a.GTL')
 def test_bad_transform_or_format(self):
    raw=layer('Copper',poly)
    for v in (raw.replace(b'%FSLAX46Y46*%',b'%FSLAX45Y45*%'),raw.replace(b'%MOMM*%',b'%MOIN*%'),raw.replace(b'G36*',b'G36*\n%LPC*%'),raw.replace(b'G75*',b'G75*\n%LS2*%'),raw[:-7]):
        with self.assertRaises(ValueError):checked_transform(v,'a.GTL')
 def test_nonlexical_aperture_no_rounding(self):
    raw=layer('Copper',poly).replace(b'C,0.2*',b'C,0.20000000000000000001*')
    with self.assertRaises(ValueError):checked_transform(raw,'a.GTL')
    with self.assertRaises(ValueError):read_ops(raw)
 def test_cleared_region_state_retained(self):
    raw=layer('Copper',poly,extra=['%LPC*%']);out,r=checked_transform(raw,'a.GTL')
    self.assertIn(b'%LPC*%',out);self.assertEqual(r['removed'][0]['state']['polarity'],'C')
    # Not accepted by positive-only precision verifier.
    with self.assertRaises(ValueError):read_ops(out)
 def test_no_unknown_layer_cleanup(self):
    raw=layer('Copper',poly)
    with self.assertRaises(ValueError):checked_transform(raw,'a.GTS')
 def test_zip_and_auxiliary(self):
    raw=makezip();d,p=derive_bytes(raw,names)
    with zipfile.ZipFile(io.BytesIO(raw)) as a,zipfile.ZipFile(io.BytesIO(d)) as b:
        self.assertEqual(a.namelist(),b.namelist());self.assertEqual([n for n in names if a.read(n)!=b.read(n)],[names[0],names[1],names[7]])
        self.assertTrue(all(a.read(n)==b.read(n) for n in names[8:]))
 def test_duplicate_or_unknown_zip(self):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        with self.assertRaises(ValueError):derive_bytes(makezip([names[0]]),names+[names[0]])
    with self.assertRaises(ValueError):derive_bytes(makezip(['../bad.txt']),names+['../bad.txt'])
    with self.assertRaises(ValueError):derive_bytes(makezip(),names[:-1])
 def test_derived_bad_receipt_digest(self):
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);p=d/'derivation-receipt.json';p.write_bytes(b'x')
        with self.assertRaises(ValueError):verify(None,None,None,'x',d,'wrong')
 def test_derived_modified_content(self):
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);r=d/'derivation-receipt.json';out=d/'derived-gerber-FS46.zip';raw=b'exact';p={'derived_archive_sha256':sha(raw)};r.write_bytes(canonical(p));out.write_bytes(raw)
        with patch('derived_gerber_fs46.build',return_value=(raw,p)):
            self.assertEqual(verify(None,None,None,'x',d,sha(r.read_bytes()))[0],out)
            out.write_bytes(b'different')
            with self.assertRaises(ValueError):verify(None,None,None,'x',d,sha(r.read_bytes()))
 def test_precision(self):
    raw=layer('Track',['G54D10*','G01X1Y1D02*','G01X2Y2D01*']);op=read_ops(raw)[0]
    self.assertEqual(op[1],(1e-6,1e-6));self.assertEqual(op[2],(2e-6,2e-6))
 def test_drill(self):
    raw=b';TYPE=PLATED\nM48\nMETRIC,LZ,0000.000000\nT01C0.999998\n%\nG05\nG90\nT01\nX3.556Y-10.922\nM30\n'
    self.assertEqual(drill_points(raw),[(3.556,-10.922,.999998)])
    for bad in (raw.replace(b'X3.556',b'X3.5561234'),raw.replace(b'G90',b'G91'),raw.replace(b'T01C0.999998',b'T01C0.999998\nT01C0.9'),raw.replace(b'M30',b'X3.556Y-10.922\nM30'),raw.replace(b'T01\nX',b'T02\nX'),raw.replace(b'M30',b'METRIC,LZ,0000.00000\nM30')):
        with self.assertRaises(ValueError):drill_points(bad)
if __name__=='__main__':unittest.main()
