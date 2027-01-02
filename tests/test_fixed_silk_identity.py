import unittest
from shapely.geometry import box
from fixed_silk_identity import fixed_signature,_never_selected

def sample(diam='0.4', use='G54D11*', extra='', prefix=''):
    return ('G04 Layer: TopSilkscreenLayer*\n%FSLAX45Y45*%\n%MOMM*%\n'
        '%ADD10C,0.1524*%\n%ADD11C,0.254*%\n%ADD17C,'+diam+'*%\nG75*\n'
        +prefix+'G04 Text Start*\nG54D10*\nG01X0Y0D02*\nG01X10000Y20000D01*\n'
        'G04 Text End*\nG54D11*\nG01X0Y0D02*\n'+use+'\n'+extra+
        'G01X10000Y0D01*\nM02*\n').encode('ascii')
def sig(raw, geometry=None):
    return fixed_signature(raw,box(0,0,1,1) if geometry is None else geometry)

class FixedIdentity(unittest.TestCase):
    def test_unused_circle_diameter_only(self):
        a=sample(); b=sample('0.67')
        self.assertEqual(_never_selected(a),{'17'})
        self.assertEqual(sig(a),sig(b))
    def test_modal_used_circle_changes(self):
        for select in ('G54D17*','D17*'):
            self.assertNotIn('17',_never_selected(sample(use=select)))
            self.assertNotEqual(sig(sample(use=select)),sig(sample('0.67',use=select)))
    def test_used_even_if_reselected_or_no_ink(self):
        a=sample(use='D17*\nD11*')
        self.assertNotIn('17',_never_selected(a)); self.assertNotEqual(sig(a),sig(a.replace(b'0.4*%',b'0.67*%')))
    def test_selected_in_removed_text(self):
        a=sample().replace(b'G04 Text Start*\nG54D10', b'G04 Text Start*\nG54D17')
        self.assertNotIn('17',_never_selected(a)); self.assertNotEqual(sig(a),sig(a.replace(b'0.4*%',b'0.67*%')))
    def test_ambiguous_dialects_keep_strict_bytes(self):
        for extra in ('%AB D17*%\n','G54 D17*\n','G36*\nG36*\n','X10Y20D01*\n',
                      'G01X1Y1D01*D17*\n','%SRX2Y2I1J1*%\n','G04 #@! TA.AperFunction,Other*\n'):
            a=sample(extra=extra)
            self.assertFalse(_never_selected(a))
            self.assertNotEqual(sig(a),sig(a.replace(b'0.4*%',b'0.67*%')))
    def test_duplicate_undefined_late_and_post_eof(self):
        a=sample()
        for b in (a.replace(b'G75*',b'%ADD17C,0.1*%\nG75*'),
                  a.replace(b'G54D11*',b'G54D99*'),a.replace(b'M02*',b'%ADD20C,1*%\nM02*'),
                  a+b'D17*\n',a.replace(b'G75*',b'G75*\nG01X0Y0D01*')):
            self.assertFalse(_never_selected(b))
    def test_used_circle_region_and_flash(self):
        a=sample(use='D17*',extra='G36*\nG01X0Y0D02*\nG01X0Y10000D01*\nG37*\nG01X0Y0D03*\n')
        self.assertEqual(_never_selected(a),set())
        self.assertNotEqual(sig(a),sig(a.replace(b'0.4*%',b'0.67*%')))
    def test_fixed_ink_move_and_same_area_swap_fail(self):
        a=sample()
        self.assertNotEqual(sig(a),sig(a.replace(b'G01X10000Y0D01*',b'G01X20000Y0D01*')))
        self.assertNotEqual(sig(a),sig(a,box(1,0,2,1)))
    def test_definitions_are_not_stripped(self):
        a=sample()
        self.assertNotEqual(sig(a),sig(a.replace(b'%ADD17C,0.4*%\n',b'')))
        self.assertNotEqual(sig(a),sig(a.replace(b'%ADD17C,0.4',b'%ADD18C,0.4')))
    def test_repeat_engine_ties_both_finish_helpers(self):
        import hashlib,importlib.util
        from types import SimpleNamespace
        from unittest.mock import patch
        import skill_pipeline as pipeline
        def spec(name): return SimpleNamespace(origin=name+'.py')
        def sha(path): return hashlib.sha256(path.name.encode()).hexdigest()
        for helper in ('finish_reserved_silk','fixed_silk_identity'):
            with patch.object(importlib.util,'find_spec',side_effect=spec):
                with patch.object(pipeline,'file_sha',side_effect=sha):
                    base=pipeline.copper_repeat_engine_sha256()
                with patch.object(pipeline,'file_sha',side_effect=lambda p: 'a'*64 if p.name==helper+'.py' else sha(p)):
                    changed=pipeline.copper_repeat_engine_sha256()
            self.assertIsNotNone(base);self.assertIsNotNone(changed);self.assertNotEqual(base,changed)
            with patch.object(importlib.util,'find_spec',side_effect=lambda n: None if n==helper else spec(n)),patch.object(pipeline,'file_sha',side_effect=sha):
                self.assertIsNone(pipeline.copper_repeat_engine_sha256())
