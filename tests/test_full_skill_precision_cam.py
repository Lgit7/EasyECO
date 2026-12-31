
import unittest,inspect,tempfile,zipfile,io,json
from pathlib import Path
from unittest.mock import patch
import full_skill_precision_cam as m
from derived_gerber_fs46 import exact_members,LAYER_NAMES
from skill_copper_stage import drill_points
import skill_release_stage as rel
def g(prec,coord,diam):
 return ('%%FSLAX4%dY4%d*%%\n%%MOMM*%%\n%%ADD10C,%s*%%\nG75*\nG04 Track Start*\nG54D10*\nG01X0Y0D02*\nG01X%dY0D01*\nG04 Track End*\nM02*\n'%(prec,prec,diam,coord)).encode()
def arc(prec,coord,diam):
    return g(prec,coord,diam).replace(("G01X%dY0D01*"%coord).encode(),("G03X%dY0I%dJ0D01*"%(coord,coord//2)).encode())
class T(unittest.TestCase):
 def test_modes(self):
    self.assertFalse(m.enabled({}))
    with self.assertRaises(ValueError):m.enabled({'native_cam_evidence_mode':m.MODE})
    with self.assertRaises(ValueError):m.enabled({'native_cam_evidence_mode':'unsupported'})
 def test_exact_names(self):
    names=list(LAYER_NAMES|{'Drill_PTH_Through.DRL','FlyingProbeTesting.json','Readme.txt'})
    self.assertTrue(exact_members(names))
    for n in ('Another.GTL','Other.txt','../Text.txt','x\\Text.txt','Another.GDD'):
        self.assertFalse(exact_members(names+[n]))
    self.assertFalse(exact_members([n if n!='Gerber_TopLayer.GTL' else 'Other.GTL' for n in names]))
    self.assertFalse(exact_members([n if n!='Readme.txt' else 'x\\Readme.txt' for n in names]))
 def test_canonical_drills(self):
    a=b';TYPE=PLATED\nM48\nMETRIC,LZ,0000.000000\nT01C0.500000\n%\nG05\nG90\nT01\nX1.0Y1.0\nM30\n'
    self.assertEqual(drill_points(a),[(1.,1.,.5)])
    with self.assertRaises(ValueError):drill_points(a.replace(b'%\n',b'T1C0.700000\n%\n').replace(b'T01\nX',b'T1\nX'))
 def test_strict_words(self):
    a=g(5,100000,'.2'.replace('.','0.'));b=g(6,1000001,'0.200001');r,s=m.words(a,5),m.words(b,6)
    self.assertEqual(len(r),len(s))
    self.assertTrue(any(p[0]=='draw' and p[2]!=q[2] for p,q in zip(r,s)))
    self.assertEqual(m.ROUND_BAND,m.Decimal('.0000055'))
    with self.assertRaises(ValueError):m.words(a.replace(b'G75*',b'G75*\n%LNX*%'),5)
 def test_pairs_required(self):
    with self.assertRaises(ValueError):m.pair_inputs({}, {})
    self.assertIsNone(inspect.signature(rel.native_export).parameters['precision_policy'].default)
    self.assertIn("getGerberFile('EasyECO-stage-evidence')",rel.GERBER_CODE)
    self.assertNotIn('gerber46',rel.GERBER_CODE)
 def test_whole_zip_correspondence(self):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);names=sorted(LAYER_NAMES)+['Drill_PTH_Through.DRL','FlyingProbeTesting.json','Readme.txt']
        def zwrite(f,prec,x,different=False,extra=False):
          with zipfile.ZipFile(f,'w') as z:
           for n in names:
            if n in LAYER_NAMES:z.writestr(n,g(prec,x,'0.2'))
            elif n.endswith('.DRL'):z.writestr(n,(';TYPE=PLATED\nM48\nMETRIC,LZ,0000.'+'0'*prec+'\nT01C0.5\n%\nG05\nG90\nT01\nX1.0Y1.0\nM30\n').encode())
            else:z.writestr(n,b'changed' if different else b'identity')
           if extra:z.writestr('Other.GTL',g(prec,x,'0.2'))
        a,b,c,d,e=[root/f'{i}.zip' for i in range(5)]
        zwrite(a,5,100000);zwrite(b,6,1000005);zwrite(c,6,1000006);zwrite(d,6,1000005,True);zwrite(e,6,1000005,extra=True)
        self.assertEqual(len(m.corresponding(a,b)),11)
        for f in (c,d,e):
          with self.assertRaises(ValueError):m.corresponding(a,f)
 def test_fresh_release_hold_not_legacy_accept(self):
    with tempfile.TemporaryDirectory() as tmp:
        t=Path(tmp);stage=t/'stage';stage.mkdir();proj=t/'project';proj.mkdir();idx=proj/'x.eprj3';idx.write_bytes(b'index');board=proj/'PCB.epcb2';board.write_bytes(b'pcb')
        raw=stage/'native-gerber.zip';raw.write_bytes(b'archive');(stage/'native-component-pad-map.json').write_text('[]')
        files={'x.eprj3':'x'};report={'summary':{'clean':True},'flylines':0,'pad_map_errors':[],'results':{'sch':[]},'precision_cam':{'status':'hold','hold_reason':'edge violation'}}
        receipt={'gerber_members':sorted(LAYER_NAMES)+['Drill_PTH_Through.DRL'],'gerber_sha256':'sha'}
        ctx={'stage_dir':stage,'authorization':{'native':True,'native_offline':True,'operate_copies':True},'policy':{}}
        legend={'top':{'overlap_mm2':0},'bottom':{'overlap_mm2':0}}
        with patch.object(rel,'checked',return_value=(idx,files,board,[],t)),patch.object(rel,'native_export',return_value=(raw,report,receipt,stage)) as export,patch.object(rel,'sha',return_value='sha'),patch.object(rel,'binding',return_value=files),patch.object(rel,'script',return_value={'exit':0}),patch.object(rel,'both_side_legend',return_value=legend),patch.object(rel,'milled_legend',return_value=[]),patch.object(rel,'cam_face_preview',return_value={}),patch.object(rel,'cam_connectivity',return_value={'issues':{}}):
            old=rel.run(idx,ctx);self.assertEqual(old['status'],'needs_review');self.assertNotIn('precision_policy',export.call_args.kwargs)
            with patch.object(m,'enabled',return_value=True):
                new=rel.run(idx,dict(ctx,native_cam_evidence_mode=m.MODE));self.assertTrue('precision_policy' in export.call_args.kwargs);self.assertEqual(new['status'],'blocked');self.assertTrue(any('edge violation' in q for q in new['issues']))
if __name__=='__main__':unittest.main()
