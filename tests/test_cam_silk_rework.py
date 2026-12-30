"""Public synthetic file/Gerber cases. No actual native or board invocation."""
import copy,io,json,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from shapely.geometry import box
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import cam_silk_rework as m
from skill_copper_stage import cam_parser
PARSE=cam_parser()[0].parse

PATHS=(((366000,376000),(366000,424000),(380000,424000),(380000,406000)),((420000,424000),(434000,424000),(427000,376000)),((766000,776000),(766000,824000),(780000,824000)),((820000,824000),(834000,824000),(827000,776000)))
FIXED=(((220000,220000),(320000,220000)),)
def coords(s,path):return s+''.join('G01X%dY%dD0%d*\n'%(x,y,2 if i==0 else 1) for i,(x,y) in enumerate(path))
def gerber(paths=PATHS,*,fixed=FIXED,stroke='0.10'):
    s='G04 Layer: TopSilkscreenLayer*\n%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,'+stroke+'*%\n%ADD11C,0.12*%\nG75*\nG04 Text Start*\nG54D10*\n'
    for p in paths:s=coords(s,p)
    s+='G04 Text End*\nG04 Polyline Start*\nG54D11*\n'
    for p in fixed:s=coords(s,p)
    return (s+'G04 Polyline End*\nM02*\n').encode()
def outline_art():return b'G04 Layer: BoardOutlineLayer*\n%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.254*%\nG75*\nG04 Rect Start*\nG54D10*\nG01X0Y0D02*\nG01X1200000Y0D01*\nG01X1200000Y1200000D01*\nG01X0Y1200000D01*\nG01X0Y0D01*\nG04 Rect End*\nM02*\n'
def simple_layer(n):return outline_art().replace(b'BoardOutlineLayer',Path(n).stem.removeprefix('Gerber_').encode())
def board_atom(tag,body,ident='fixed'):
    return json.dumps({'type':tag,'id':ident,'ticket':1})+'||'+json.dumps(body)+'|\n'
def mask_art():return b'G04 Layer: TopSolderMaskLayer*\n%FSLAX45Y45*%\n%MOMM*%\n%ADD10R,0.22X0.70*%\nG54D10*\nG01X366000Y400000D03*\nM02*\n'
def drill_art():return b';TYPE=PLATED\n;Layer: PTH_Through\n;EasyEDA Pro Client v4.1.0, 2026-01-01 00:00:00\nM48\nMETRIC,LZ,0000.00000\nT01C0.30000\n%\nG90\nT01\nX2.00000Y8.00000\nM30\n'
def contents():
    v={n:simple_layer(n) for n in m.REQUIRED if n.startswith('Gerber_')}
    v.update({'Gerber_TopSilkscreenLayer.GTO':gerber(),'Gerber_TopSolderMaskLayer.GTS':mask_art(),'Drill_PTH_Through.DRL':drill_art(),'FlyingProbeTesting.json':b'{}'})
    return v
def zipped(values):
    s=io.BytesIO()
    with zipfile.ZipFile(s,'w') as z:
        for k,v in sorted(values.items()):z.writestr(k,v)
    return s.getvalue()

class SilkTests(unittest.TestCase):
    def setUp(self):
        self.raw=gerber();self.mask=box(3.55,3.65,3.77,4.35);self.outline=box(0,0,12,12)
    def test_unassigned_positive_control_and_complete_ink(self):
        v=m.ink_inventory(self.raw,PARSE)
        self.assertEqual(v['strokes'],PATHS);self.assertEqual(str(v['width']),'0.10')
        self.assertLess(v['whole'].symmetric_difference(m.union_all([v['text_section'],v['other_artwork']])).area,1e-10)
        r=m.diagnostic(v,self.mask,self.outline)
        self.assertEqual(r['state'],'hold_unverified_glyph_authority');self.assertEqual(r['moves'],[]);self.assertFalse(r['ownership_verified']);self.assertFalse(r['writer_enabled']);self.assertFalse(r['release_authorized'])
        self.assertGreater(r['text_section_unassigned']['mask_overlap_mm2'],0)
        self.assertEqual(r['text_stroke_paths'],4);self.assertEqual(r['text_stroke_segments'],9)
    def test_same_position_wrong_native_text_rejected(self):
        for ref in ('U1','X9'):
            with self.subTest(ref=ref),self.assertRaises(m.GlyphAuthorityUnavailable):m.own_text(self.raw,[{'ref':ref,'x':4,'y':4}],PARSE)
    def test_no_caller_supplied_authority_claim(self):
        with self.assertRaises(m.GlyphAuthorityUnavailable):m.own_text(self.raw,[],PARSE,authority={'verified':True,'complete_glyph':True,'native_provider':'arbitrary'})
    def test_extra_interior_same_interval_never_ownership(self):
        raw=gerber(PATHS[:1]+(((369000,405000),(375000,412000)),)+PATHS[1:]);a=m.ink_inventory(raw,PARSE)
        self.assertNotEqual(a['strokes'],PATHS);self.assertFalse(m.diagnostic(a,self.mask,self.outline)['ownership_verified'])
        with self.assertRaises(m.GlyphAuthorityUnavailable):m.own_text(raw,[],PARSE)
        with self.assertRaisesRegex(ValueError,'ordered stroke'):m.require_exact_trace_translation(self.raw,raw,[0,0])
    def test_missing_interior_same_interval_never_ownership(self):
        raw=gerber((PATHS[0][:-1],)+PATHS[1:]);a=m.ink_inventory(raw,PARSE)
        self.assertNotEqual(a['strokes'],PATHS);self.assertFalse(m.diagnostic(a,self.mask,self.outline)['ownership_verified'])
        with self.assertRaises(m.GlyphAuthorityUnavailable):m.own_text(raw,[],PARSE)
        with self.assertRaisesRegex(ValueError,'ordered stroke'):m.require_exact_trace_translation(self.raw,raw,[0,0])
    def test_duplicate_same_union_trace_rejected(self):
        raw=gerber((PATHS[0],)+PATHS)
        self.assertAlmostEqual(m.compose(raw,PARSE).symmetric_difference(m.compose(self.raw,PARSE)).area,0.)
        with self.assertRaisesRegex(ValueError,'repeated actual'):m.ink_inventory(raw,PARSE)
        with self.assertRaises(ValueError):m.require_exact_trace_translation(self.raw,raw,[0,0])
    def test_exact_ordered_integer_translation_only(self):
        d=[500,1000];raw=gerber(tuple(tuple((x+d[0],y+d[1]) for x,y in p) for p in PATHS));self.assertTrue(m.require_exact_trace_translation(self.raw,raw,d))
        with self.assertRaisesRegex(ValueError,'integer translation'):m.require_exact_trace_translation(self.raw,raw,[500.,1000])
        with self.assertRaisesRegex(ValueError,'ordered stroke'):m.require_exact_trace_translation(self.raw,gerber(PATHS[::-1]),[0,0])
    def test_no_designator_plan_or_post_acceptance(self):
        for f in (m.plan_moves,m.verify_geometry,m.verify_bound_candidate):
            with self.subTest(f=f.__name__),self.assertRaises(m.GlyphAuthorityUnavailable):f({},authority={'verified':True})
    def test_duplicate_semantic_marker_alias(self):
        for repl in (b'G04  Text Start*\nG04 Text Start*',b'G04 Text Start* G04  Text Start*',b'G04 Text Start*\nG04 textstart*'):
            with self.subTest(repl=repl),self.assertRaises(ValueError):m.ink_inventory(self.raw.replace(b'G04 Text Start*',repl),PARSE)
    def test_clear_text_polarity_rejected(self):
        raw=self.raw.replace(b'G04 Text Start*',b'%LPC*%\nG04 Text Start*').replace(b'G04 Text End*',b'G04 Text End*\n%LPD*%')
        with self.assertRaisesRegex(ValueError,'clear polarity'):m.ink_inventory(raw,PARSE)
    def test_nontext_continuation_of_text_modal_state_rejected(self):
        raw=self.raw.replace(b'G54D11*\nG01X220000Y220000D02*',b'G01X220000Y220000D01*')
        with self.assertRaisesRegex(ValueError,'nontext artwork must restart'):m.ink_inventory(raw,PARSE)
    def test_empty_nontext_after_section(self):
        raw=self.raw[:self.raw.index(b'G04 Polyline Start*')]+b'M02*\n';g=m.ink_inventory(raw,PARSE);self.assertTrue(g['other_artwork'].is_empty)
        self.assertFalse(m.diagnostic(g,self.mask,self.outline)['ownership_verified'])
    def test_semantic_marker_inner_word_whitespace_rejected(self):
        for marker in (b'G04 T ext Start*',b'G04 Te\txt Sta rt*',b'G 0 4 T e x t S t a r t*',b'G04 text st art*'):
            with self.subTest(marker=marker):
                duplicate=self.raw.replace(b'G04 Text Start*',marker+b'\nG04 Text Start*',1)
                with self.assertRaisesRegex(ValueError,'semantic marker'):m.ink_inventory(duplicate,PARSE)
                substitute=self.raw.replace(b'G04 Text Start*',marker,1)
                with self.assertRaisesRegex(ValueError,'semantic marker'):m.ink_inventory(substitute,PARSE)
    def test_semantic_layer_inner_word_whitespace_rejected(self):
        name='Gerber_BottomSilkscreenLayer.GBO';raw=self.raw.replace(b'TopSilkscreenLayer',b'BottomSilkscreenLayer')
        canonical=b'G04 Layer: BottomSilkscreenLayer*'
        for marker in (b'G04 La yer: BottomSilkscreenLayer*',b'G04 L a y e r: Bottom SilkscreenLayer*',b'G 0 4 La yer: BottomSilkscreenLayer*',b'G04 layer: bottomsilkscreenlayer*'):
            with self.subTest(marker=marker):
                duplicate=raw.replace(canonical,canonical+b'\n'+marker,1)
                with self.assertRaisesRegex(ValueError,'layer identity'):m.verify_protected_artwork({name:raw},{name:duplicate},PARSE)
                substitute=raw.replace(canonical,marker,1)
                with self.assertRaisesRegex(ValueError,'layer identity'):m.verify_protected_artwork({name:raw},{name:substitute},PARSE)
    def test_percent_extended_segmentation_not_normal_comment(self):
        # Same token framer as the actual audited Gerber parser: a * inside a
        # percent-delimited macro is not an ordinary Gerber comment.
        text='G04 Layer: TopSilkscreenLayer*\n%AMX*G04 T ext Start*%\nG04 Text Start*\nG04 Text End*'
        self.assertEqual(m._comment_tokens(text),['g04layer:topsilkscreenlayer','g04textstart','g04textend'])
        with self.assertRaisesRegex(ValueError,'unclosed Gerber'):m._comment_tokens(text+'%')
    def test_missing_text_section(self):
        with self.assertRaises(ValueError):m.ink_inventory(self.raw.replace(b'G04 Text End*',b'G04 Other End*'),PARSE)
    def test_unknown_stroke_grammar(self):
        with self.assertRaisesRegex(ValueError,'stroke grammar'):m.ink_inventory(self.raw.replace(b'G01X',b'G02X',1),PARSE)
    def test_zero_length_stroke_rejected(self):
        p=(PATHS[0][0],)+PATHS[0]
        with self.assertRaisesRegex(ValueError,'zero-length'):m.ink_inventory(gerber((p,)+PATHS[1:]),PARSE)
    def test_text_section_overlap_not_overclaimed(self):
        ink=m.ink_inventory(gerber(fixed=(PATHS[0],)),PARSE)
        self.assertGreater(ink['other_artwork'].intersection(ink['text_section']).area,0)
        self.assertFalse(m.diagnostic(ink,self.mask,self.outline)['ownership_verified'])
    def test_protected_layer_identity_mutation(self):
        name='Gerber_BottomSilkscreenLayer.GBO';raw=gerber().replace(b'TopSilkscreenLayer',b'BottomSilkscreenLayer');old={name:raw}
        with self.assertRaisesRegex(ValueError,'layer identity'):m.verify_protected_artwork(old,{name:raw.replace(b'BottomSilkscreenLayer',b'TopSilkscreenLayer')},PARSE)
    def test_duplicate_semantic_layer_alias_same_line(self):
        raw=self.raw.replace(b'G04 Layer: TopSilkscreenLayer*',b'G04 Layer: TopSilkscreenLayer* G04  Layer: TopSilkscreenLayer*')
        with self.assertRaisesRegex(ValueError,'layer identity'):m.ink_inventory(raw,PARSE)
    def test_protected_copper_same_union_duplicate_command(self):
        name='Gerber_BottomSilkscreenLayer.GBO';raw=gerber().replace(b'TopSilkscreenLayer',b'BottomSilkscreenLayer')
        t=coords('',PATHS[0]).encode();new=raw.replace(t,t+t,1)
        self.assertAlmostEqual(m.compose(raw,PARSE).symmetric_difference(m.compose(new,PARSE)).area,0.)
        with self.assertRaisesRegex(ValueError,'artwork commands'):m.verify_protected_artwork({name:raw},{name:new},PARSE)
    def test_invalid_date_normalization_rejected(self):
        name='Drill_PTH_Through.DRL';a=drill_art();b=a.replace(b'2026-01-01 00:00:00',b'2026-99-99 99:99:99')
        with self.assertRaises(ValueError):m.verify_protected_artwork({name:a},{name:b})
    def test_valid_export_timestamp_only(self):
        name='Drill_PTH_Through.DRL';a=drill_art();b=a.replace(b'2026-01-01 00:00:00',b'2026-02-01 00:00:01')
        self.assertTrue(m.verify_protected_artwork({name:a},{name:b}))
        with self.assertRaisesRegex(ValueError,'hole commands'):m.verify_protected_artwork({name:a},{name:b.replace(b'X2.00000',b'X3.00000')})
    def test_duplicated_valid_date_comment_rejected(self):
        a=drill_art();line=[x for x in a.splitlines(keepends=True) if b'EasyEDA' in x][0];b=a.replace(line,line+line)
        with self.assertRaisesRegex(ValueError,'ambiguous exporter'):m._unchanged_export_metadata(b)
    def test_raw_protected_probe_change_rejected(self):
        with self.assertRaisesRegex(ValueError,'probe'):m.verify_protected_artwork({'FlyingProbeTesting.json':b'{}'},{'FlyingProbeTesting.json':b'{ }'})
    def test_native_rect_GKO_actual_proof(self):
        self.assertTrue(m.rectangle_gko(outline_art(),self.outline).equals(self.outline))
        with self.assertRaisesRegex(ValueError,'native/GKO'):m.rectangle_gko(outline_art(),box(0,0,11,12))
    def test_unbound_GKO_hidden_draw(self):
        with self.assertRaisesRegex(ValueError,'unbound GKO'):m.rectangle_gko(outline_art().replace(b'M02*',b'G01X500Y500D01*\nM02*'),self.outline)
    def _native_pair(self,td,*,raw_x='1.5000000000000001',after_x='6.5000000000000001',old_guard='1.0000000000000001',new_guard='1.0000000000000001'):
        a=Path(td)/'a.epcb2';b=Path(td)/'b.epcb2';h=board_atom('DOCHEAD',{'docType':'PCB'});body=dict(key='Designator',value='U1',layerId=3,valueVisible=True,keyVisible=False,x='X_NUMBER',y=2,angle=0)
        anchor=board_atom('ATTR',body,'text-id')
        guard=board_atom('UNKNOWN',{'coordinate':'GUARD_NUMBER'},'guard')
        a.write_text(h+anchor.replace('"X_NUMBER"',raw_x)+guard.replace('"GUARD_NUMBER"',old_guard));b.write_text(h+anchor.replace('"X_NUMBER"',after_x)+guard.replace('"GUARD_NUMBER"',new_guard))
        moves=[dict(id='text-id',ref='U1',old_xy_mil=['1.5000000000000001',2],delta_mil=[5,0])];return a,b,moves
    def test_exact_decimal_positive_guard_not_approval(self):
        with tempfile.TemporaryDirectory()as td:
            a,b,z=self._native_pair(td);q=m.verify_native_container(a,b,z);self.assertTrue(q['only_designator_translation']);self.assertFalse(q['ownership_verified']);self.assertFalse(q['writer_enabled'])
    def test_protected_exact_decimal_tail_loss(self):
        with tempfile.TemporaryDirectory()as td:
            a,b,z=self._native_pair(td,new_guard='1.0')
            with self.assertRaisesRegex(ValueError,'protected native'):m.verify_native_container(a,b,z)
    def test_authorized_exact_anchor_tail_loss(self):
        with tempfile.TemporaryDirectory()as td:
            a,b,z=self._native_pair(td,after_x='6.5');z[0]['old_xy_mil'][0]='1.5'
            with self.assertRaisesRegex(ValueError,'exact native coordinate'):m.verify_native_container(a,b,z)
    def test_binary_float_authorization_rejected(self):
        with tempfile.TemporaryDirectory()as td:
            a,b,z=self._native_pair(td);z[0]['old_xy_mil'][0]=1.5
            with self.assertRaisesRegex(ValueError,'exact native decimal'):m.verify_native_container(a,b,z)
    def test_native_duplicate_key_rejected(self):
        with tempfile.TemporaryDirectory()as td:
            a,b,z=self._native_pair(td);b.write_text(b.read_text().replace('"angle": 0','"angle": 0, "angle": 0'))
            with self.assertRaisesRegex(ValueError,'duplicate JSON key'):m.verify_native_container(a,b,z)
    def test_native_boolean_vs_numeric_mutation(self):
        with tempfile.TemporaryDirectory()as td:
            a,b,z=self._native_pair(td);b.write_text(b.read_text().replace('"angle": 0','"angle": false'))
            with self.assertRaisesRegex(ValueError,'nontranslation'):m.verify_native_container(a,b,z)
    def test_closed_immutable_archive(self):
        values=contents();raw=zipped(values);self.assertEqual(m.archive(raw),values)
        with self.assertRaisesRegex(ValueError,'unmodeled'):m.archive(zipped(dict(values,**{'Gerber_Unknown.G2L':b'X'})))
        with self.assertRaisesRegex(ValueError,'immutable'):m.archive(Path('a.zip'))
    def test_archive_wrong_layer_rejected(self):
        v=contents();v['Gerber_BottomLayer.GBL']=v['Gerber_TopLayer.GTL']
        with self.assertRaisesRegex(ValueError,'layer identity'):m.archive(zipped(v))
    def _prior_fixture(self,root):
        src=root/'source.eprj3';src.write_text('{}');a=root/'03-copper';a.mkdir();stage=root/'04-finish';stage.mkdir()
        prior=a/'candidate.eprj3';prior.write_text('{}');idx=stage/'staged.eprj3';idx.write_text('{}');board=stage/'synthetic.epcb2';board.write_text('synthetic-only');cam=a/'after-copper.zip'
        values=contents();cam.write_bytes(zipped(values));binding={'pcb/synthetic.epcb2':m.sha(board)}
        entry=dict(path=str(cam),sha256=m.sha(cam),files={k:dict(bytes=len(v),sha256=m.digest(v)) for k,v in values.items()})
        ev=dict(candidate_binding=binding,post_gerber=entry,native_operation={'saved':True},post_drc={'state':'passed','failedItems':0,'totalCount':0,'violations':[]},post_ratlines={'total':0,'items':[],'hasMore':False},post_native_netlist='a'*64)
        prev=dict(stage='copper',status='needs_review',candidate=str(prior),output_binding=binding,evidence=ev,artifacts={'after-copper.zip':m.sha(cam)})
        report=a/'stage-result.json';report.write_text(json.dumps(prev));prev['report_sha256']=m.sha(report)
        context=dict(policy={m.OPTION:True},authorization={'operate_copies':True,'native_offline':True,'publish':False},stage_dir=stage,source_index=src,index_binding=binding,source_binding=binding,previous=[prev]);return idx,board,context,binding,report
    def _prior_plan(self,idx,board,ctx,binding,physical=None):
        def capture(index,source,policy,outline,include_nets=False):
            self.assertIsInstance(source,io.BytesIO)
            with zipfile.ZipFile(source)as z:self.assertEqual(z.read('Gerber_TopSilkscreenLayer.GTO'),self.raw)
            return {'shorts':[],'splits':[],'ground_root_count':1,'orphan_area_mm2':{}},{},{},{},{}
        with patch('pcb_review.inspect_project',return_value=(idx,binding,board,[])),patch('transaction.binding',return_value=binding),patch('native_authority.saved_identity',return_value=({'synthetic':{}},{})),patch('skill_copper_stage.region_model',return_value=({'copper_layers':[1,2]},self.outline)),patch('skill_copper_stage.cam_capture',side_effect=physical or capture):
            return m.plan_from_prior(idx,ctx)
    def test_bound_stage_prior_read_only_HOLD(self):
        with tempfile.TemporaryDirectory()as t:
            i,b,c,f,r=self._prior_fixture(Path(t));g=m.sha(b);q=self._prior_plan(i,b,c,f)
            self.assertEqual(q['plan']['state'],'hold_unverified_glyph_authority');self.assertEqual(q['plan']['moves'],[]);self.assertFalse(q['writer_enabled']);self.assertEqual(m.sha(b),g)
            self.assertEqual(q['actual_contact_graph']['actual_snapshot_sha256'],q['actual_capture']['gerber_sha256'])
    def test_physical_CAM_path_swap_restore_uses_immutable_bound_bytes(self):
        with tempfile.TemporaryDirectory()as t:
            i,b,c,f,r=self._prior_fixture(Path(t));path=Path(c['previous'][0]['evidence']['post_gerber']['path']);old=path.read_bytes();v=contents();v['Gerber_TopLayer.GTL']=v['Gerber_TopLayer.GTL'].replace(b'X1200000Y0',b'X1000000Y0',1);different=zipped(v)
            self.assertNotEqual(m.digest(old),m.digest(different))
            actual=[]
            def physical(index,archive,policy,outline,include_nets=False):
                try:
                    path.write_bytes(different);self.assertEqual(path.read_bytes(),different)
                    self.assertIsInstance(archive,io.BytesIO);actual.append(m.digest(archive.getvalue()));self.assertEqual(archive.getvalue(),old)
                    with zipfile.ZipFile(archive)as z:self.assertNotEqual(z.read('Gerber_TopLayer.GTL'),v['Gerber_TopLayer.GTL'])
                finally:path.write_bytes(old)
                return {'shorts':[],'splits':[],'ground_root_count':1,'orphan_area_mm2':{}},{},{},{},{}
            q=self._prior_plan(i,b,c,f,physical);self.assertEqual(actual,[m.digest(old)]);self.assertEqual(q['actual_contact_graph']['actual_snapshot_sha256'],m.digest(old));self.assertEqual(q['plan']['moves'],[])
    def test_changed_stage_report_rejected(self):
        with tempfile.TemporaryDirectory()as t:
            i,b,c,f,r=self._prior_fixture(Path(t));r.write_text('{}')
            with self.assertRaises(ValueError):self._prior_plan(i,b,c,f)
    def test_missing_member_receipt_rejected(self):
        with tempfile.TemporaryDirectory()as t:
            i,b,c,f,r=self._prior_fixture(Path(t));c['previous'][0]['evidence']['post_gerber'].pop('files')
            with self.assertRaisesRegex(ValueError,'member receipt'):self._prior_plan(i,b,c,f)
    def test_wrong_archive_snapshot_rejected(self):
        with tempfile.TemporaryDirectory()as t:
            i,b,c,f,r=self._prior_fixture(Path(t));p=Path(c['previous'][0]['evidence']['post_gerber']['path']);p.write_bytes(p.read_bytes()+b'extra')
            with self.assertRaisesRegex(ValueError,'artifact binding'):self._prior_plan(i,b,c,f)
    def test_pipeline_protected_scope_blocks_any_write_in_optin(self):
        import skill_pipeline as p
        with patch('static_mechanical.assert_preserved'),patch('milled_layout.assert_preserved'),patch.object(p,'records',return_value=[]),patch.object(p,'read',return_value={'parts':{}}),patch.object(p,'binding',side_effect=[{'board':'before'},{'board':'after'}]):
            with self.assertRaisesRegex(ValueError,'read-only'):p.protected_scope('finish','old-board','new-board','old','new',{}, {m.OPTION:True},{})
    def test_pipeline_option_default_and_explicit_read_only(self):
        import skill_finish_stage as stage
        root=Path(__file__).resolve().parents[1]
        with patch.object(stage,'checked',return_value=(Path('a.eprj3'),{'file':'sha'},Path('a.epcb2'),[],root)),patch.object(stage,'sha',return_value='sha'),patch.object(stage,'script',return_value={'exit':0,'result':{}}),patch.object(stage,'inventory',return_value={'candidates':[],'counts':{},'omitted':[]}),patch('skill_study_evidence.teardrop_coverage',return_value={}),patch.object(stage,'binding',return_value={'file':'sha'}),patch.object(stage,'optimize_silk',side_effect=AssertionError('legacy writer invoked')),patch.object(m,'plan_from_prior',return_value={'writer_enabled':False,'plan':{'state':'hold_unverified_glyph_authority','moves':[]}})as fn:
            a=stage.run('a',{'authorization':{},'policy':{m.OPTION:True}});self.assertEqual(a['status'],'needs_review');self.assertFalse(a['diagnostic_safe']);self.assertNotIn('candidate_index',a);fn.assert_called_once()
            b=stage.run('a',{'authorization':{},'policy':{}});self.assertNotIn('actual_cam_silk_only',b.get('evidence',{}));self.assertEqual(fn.call_count,1)
    def test_pipeline_optin_failure_never_falls_back(self):
        import skill_finish_stage as stage
        root=Path(__file__).resolve().parents[1]
        with patch.object(stage,'checked',return_value=(Path('a.eprj3'),{'file':'sha'},Path('a.epcb2'),[],root)),patch.object(stage,'sha',return_value='sha'),patch.object(stage,'script',return_value={'exit':0,'result':{}}),patch.object(stage,'inventory',return_value={'candidates':[],'counts':{},'omitted':[]}),patch('skill_study_evidence.teardrop_coverage',return_value={}),patch.object(stage,'binding',return_value={'file':'sha'}),patch.object(stage,'optimize_silk',side_effect=AssertionError('legacy writer invoked'))as old,patch.object(m,'plan_from_prior',side_effect=ValueError('missing real evidence')):
            a=stage.run('a',{'authorization':{},'policy':{m.OPTION:True}});self.assertEqual(a['status'],'blocked');self.assertIn('missing real evidence',a['issues']);old.assert_not_called()
if __name__=='__main__':unittest.main()
