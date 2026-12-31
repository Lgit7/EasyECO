"""Synthetic/isolated mock tests only. No real native execution or approval."""
import sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from test_full_skill_precision_cam import g
import copper_initial_stability as s
from derived_gerber_fs46 import LAYER_NAMES
import skill_copper_stage as copper

class ExactArtwork(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
    def archive(self,name,*,tick=1000000,changed_layer='Gerber_TopLayer.GTL',changed_drill=False,wrong_probe=False,extra=False,precision=6):
        f=self.root/name
        with zipfile.ZipFile(f,'w') as z:
            for n in sorted(LAYER_NAMES):
                data=g(precision,tick if n==changed_layer else 10**precision,'0.2')
                z.writestr(n,data)
            z.writestr('Drill_PTH_Through.DRL',b'T01C0.501\nX1.0Y1.0' if changed_drill else b'T01C0.5\nX1.0Y1.0')
            z.writestr('FlyingProbeTesting.json',b'changed' if wrong_probe else b'identity')
            z.writestr('Readme.txt',b'identity')
            if extra:z.writestr('Other.GTL',g(precision,tick,'0.2'))
        return f
    def test_identical_meaningful_precise_artwork(self):
        a=self.archive('a.zip');b=self.archive('b.zip')
        self.assertEqual(len(s.same_artwork(a,b,6)),11)
    def test_one_tick_copper_mask_or_drill_probe_never_waived(self):
        a=self.archive('a.zip')
        for k in ({'tick':1000001},{'tick':999999,'changed_layer':'Gerber_BottomLayer.GBL'},
                  {'tick':1000001,'changed_layer':'Gerber_TopSolderMaskLayer.GTS'},
                  {'changed_drill':True},{'wrong_probe':True},{'extra':True},{'precision':5}):
            with self.subTest(k=k),self.assertRaises(ValueError):
                s.same_artwork(a,self.archive('b.zip',**k),6)
    def test_drill_type_unknown_comments_and_version_are_not_metadata_waivers(self):
        def changed_archive(name,comment):
            src=self.archive(name+'src.zip')
            dest=self.root/(name+'.zip')
            with zipfile.ZipFile(src) as z,zipfile.ZipFile(dest,'w') as w:
                for n in z.namelist():
                    data=z.read(n)
                    if n.endswith('.DRL'):data=comment+b'\n'+data
                    w.writestr(n,data)
            return dest
        a=changed_archive('a',b';TYPE=PLATED\n;EasyEDA Pro Client v4.1.148, 2020-01-02 10:20:30')
        b=changed_archive('b',b';TYPE=PLATED\n;EasyEDA Pro Client v4.1.148, 2020-01-02 10:20:31')
        self.assertEqual(len(s.same_artwork(a,b,6)),11)
        for i,comment in enumerate((b';TYPE=NON_PLATED\n;EasyEDA Pro Client v4.1.148, 2020-01-02 10:20:30',
            b';TYPE=PLATED\n;UNKNOWN machining semantics',
            b';TYPE=PLATED\n;EasyEDA Pro Client v4.1.149, 2020-01-02 10:20:30',
            b';TYPE=PLATED\n;EasyEDA Pro Client v4.1.148, 2020-01-02 10:20:30\n;EasyEDA Pro Client v4.1.148, 2020-01-02 10:20:31')):
            with self.subTest(comment=comment),self.assertRaises(ValueError):
                s.same_artwork(a,changed_archive('bad'+str(i),comment),6)

    def test_raw_cache_unknown_or_empty_or_duplicate_parent_holds(self):
        # region_preview intentionally omits orphans for UI display.
        # The strict stability snapshot must independently account for
        # every raw cache object, even when the ordinary model ignores it.
        from shapely.geometry import box
        group=dict(fill=True,id='g',path=[[0,0,'L',1,0,1,1,0,1,0,0]],strokeWidth=0)
        row=('POURED','["POURED","p"]',{'pourFill':[group]})
        fixed=('POUR','p',dict(layerId=1,netName='GND',keepIsland=False))
        model={'objects':[dict(category='pour',id='p',net='GND',layer=1),
                          dict(category='cached',id=row[1],parent_id='p',net='GND',layer=1,
                               groups=[dict(mode='solid',width=0,paths=[['synthetic']])],group_count=1,paths_count=1)],'missing_cache':[]}
        with patch.object(copper,'region_model',return_value=(model,box(0,0,2,2))):
            with patch.object(s,'records',return_value=[fixed,row]):self.assertEqual(s.snapshot('fixture')[1],{'p'})
            invalid=[
                [fixed,row,('POURED','["POURED","unknown"]',{'pourFill':[]})],
                [fixed,row,('POURED','["POURED","unknown"]',{'pourFill':[{'synthetic':True}]})],
                [fixed,row,('POURED','[ "POURED", "p" ]',row[2])],
                [fixed,('POURED',row[1],{'pourFill':[]})],
                [fixed,('POURED',row[1],dict(row[2],unexpected=True))],
                [fixed,('POURED',row[1],{'pourFill':[dict(group,unknown=True)]})],
                [fixed,('POURED',row[1],{'pourFill':[group,group]})],
                [fixed,('POURED',row[1],{'pourFill':[dict(group,strokeWidth=2)]})],
                [fixed,('POURED','unparsed',row[2])]]
            for rows in invalid:
                with self.subTest(rows=rows),patch.object(s,'records',return_value=rows),self.assertRaises(ValueError):
                    s.snapshot('fixture')

    def test_exact_native_rebuild_scope_reject_creation_or_missing_ids(self):
        x=[dict(id='p1',layer=1,net='GND',islands=False),
           dict(id='p2',layer=2,net='GND',islands=False)]
        good=dict(saved=True,rebuilt=2,created=[],keepoutCreated=[],before=x,after=list(reversed(x)))
        s.check_operation(good,{'p1','p2'})
        for change in ({'saved':False},{'rebuilt':0},{'created':['x']},{'keepoutCreated':['new']},
                        {'before':x[:1]},{'after':x[:1]},{'after':[x[0],x[0]]}):
            with self.subTest(change=change),self.assertRaises(ValueError):s.check_operation(dict(good,**change),{'p1','p2'})
    def exercise_one_rebuild(self,changed=False):
        # All native/capture services are MOCKED. Only immutable artifact
        # comparison, bounded control flow and new local alias are exercised.
        from contextlib import ExitStack
        import shutil,hashlib
        root=self.root/('blocked' if changed else 'equivalent');root.mkdir()
        origin=root/'input'/'x.eprj3';first=root/'CopperCandidate'/'x.eprj3'
        for idx in (origin,first):
            idx.parent.mkdir();idx.write_bytes(b'index');(idx.parent/'PCB.epcb2').write_bytes(b'synthetic board')
        binding={'x.eprj3':'fixture','PCB.epcb2':'fixture'}
        initial=self.archive('initial.zip',precision=5);first_cam=root/'after-copper-initial.zip';shutil.copyfile(initial,first_cam)
        base=root/'before-copper.zip';shutil.copyfile(initial,base)
        first_precise=self.archive('precision-a.zip')
        second_precise=self.archive('precision-b.zip',tick=1000001 if changed else 1000000)
        first_meta={'review_archive':str(first_precise)};second_meta={'review_archive':str(second_precise)}
        proof={'gerber_sha256':s.fsha(first_cam)}
        first_folder=root/'official1';second_folder=root/'official2';first_folder.mkdir();second_folder.mkdir()
        second_legacy=second_folder/'native-gerber.zip';shutil.copyfile(first_cam,second_legacy)
        original_report={'results':{'pcb':{}},'raw_flylines':{'total':0}}
        a=dict(index=first,files=binding,board=first.parent/'PCB.epcb2',legacy=first_cam,
               meta=first_meta,receipt=proof,report=original_report,layout_netlist='{}',folder=first_folder)
        target=root/'CopperStabilized'/'x.eprj3'
        b=dict(a,index=target,board=target.parent/'PCB.epcb2',legacy=second_legacy,meta=second_meta,folder=second_folder)
        fixed={('POUR','p1'):dict(layerId=1,netName='GND',keepIsland=False)}
        state=[dict(id='p1',layer=1,net='GND',islands=False)]
        operation=dict(before=state,after=state,created=[],keepoutCreated=[],rebuilt=1,saved=True)
        def copy_project(src,dest,**kwargs):shutil.copytree(src,dest)
        def isolate(source,work,dest):
            copy_project(source.parent,dest);return target,{'synthetic':True}
        def cap(index,stage,policy,capability,row):
            q=a if index==first else b
            row.update(legacy_capture=q['receipt'],precision_cam=q['meta']);return q
        def prove(q,origin,cam,pb,policy,power,keep,row):
            row.update(legacy_graph={'synthetic':True},precise_graph={'synthetic':True})
        record={}
        with ExitStack() as stack:
            stack.enter_context(patch.object(s,'binding',return_value=binding))
            stack.enter_context(patch.object(s,'inspect_project',side_effect=lambda p:(p,binding,p.parent/'PCB.epcb2',[])))
            stack.enter_context(patch.object(s,'snapshot',side_effect=[(fixed,{'p1'},'cache-a'),(fixed,{'p1'},'cache-b')]))
            stack.enter_context(patch.object(s,'read',return_value={'parts':{}}))
            stack.enter_context(patch.object(s,'copy_project',side_effect=copy_project))
            capture=stack.enter_context(patch.object(s,'capture_side',side_effect=cap))
            stack.enter_context(patch.object(s,'prove_against_routed',side_effect=prove))
            stack.enter_context(patch.object(s,'bound47',side_effect=lambda v:v))
            rebuild=stack.enter_context(patch.object(copper,'invoke',return_value=operation))
            stack.enter_context(patch.object(copper,'isolate_native_save',side_effect=isolate))
            args=(first,root,{}, {},origin,base,{'design_files':binding,'gerber_sha256':s.fsha(base)},first_cam,s.fsha(first_cam),[],[],record)
            if changed:
                with self.assertRaisesRegex(ValueError,"manufacturing primitives differ"):s.stabilize(*args)
                self.assertEqual(record['status'],'hold');self.assertFalse((root/'after-copper.zip').exists())
            else:
                result=s.stabilize(*args)
                self.assertEqual(result[0],target);self.assertEqual(record['status'],'complete')
                self.assertTrue(record['physical_cam_equivalent']);self.assertFalse(record['manufacturing_approval'])
                self.assertFalse(record['native_cache_records_equal']) # physical equivalent, not raw cache byte claim
                self.assertEqual((root/'after-copper.zip').read_bytes(),second_legacy.read_bytes())
            self.assertEqual(record['native_rebuild_attempts'],1)
            self.assertEqual(capture.call_count,2);rebuild.assert_called_once_with(root/'CopperStabilizeWork'/'x.eprj3','rebuild')
            self.assertTrue(first.is_file() and target.is_file() and first_cam.is_file() and 'first' in record and 'second' in record)
    def test_one_mock_official_rebuild_equivalent_preserves_first_and_second(self):
        self.exercise_one_rebuild(False)
    def test_one_mock_official_rebuild_changed_stays_hold_no_alias_or_retry(self):
        self.exercise_one_rebuild(True)
    def test_saved_second_side_receipt_rechecks_path_binding_and_precise_raw_identity(self):
        import json
        stage=self.root/'stage';stage.mkdir();idx=stage/'CopperStabilized'/'x.eprj3'
        idx.parent.mkdir();idx.write_bytes(b'fixture');board=idx.parent/'PCB.epcb2';board.write_bytes(b'board')
        files={'fixture':'binding'}
        cap=stage/'native-evidence-fixture';cap.mkdir();legacy=cap/'native-gerber.zip';legacy.write_bytes(b'legacy')
        receipt=dict(design_files=files,pcb_sha256=s.fsha(board),gerber_sha256=s.fsha(legacy))
        (cap/'capture-receipt.json').write_text(json.dumps(receipt))
        folder=cap/'official-fs46';folder.mkdir();raw=folder/'native-gerber-FS46.zip';raw.write_bytes(b'raw46')
        rr=dict(new_index=str(idx),design_files=files,legacy_raw_archive_sha256=receipt['gerber_sha256'])
        rpath=folder/'capture-receipt.json';rpath.write_text(json.dumps(rr))
        report=dict(summary=dict(clean=True),flylines=0,pad_map_errors=[])
        (cap/'native-drc.json').write_text(json.dumps(report))
        meta=dict(raw_archive=str(raw),raw_receipt=str(rpath),physical=dict(same_revision_design_files=files,
                  legacy_gerber_sha256=receipt['gerber_sha256'],strict_graph={'1':{},'2':{}}))
        row=dict(candidate=str(idx),design_files=files,capture_directory=str(cap),legacy_archive=str(legacy),
                 legacy_capture=receipt,precision_cam=meta,native_summary=report['summary'])
        with patch.object(s,'inspect_project',return_value=(idx,files,board,[])),patch.object(s,'binding',return_value=files),\
             patch('skill_finish_exec.capture_binding'),patch('finish_repour_proof.bound_drc'),patch.object(s,'bound47',return_value=meta) as precise:
            self.assertEqual(s.verify_side(row,idx,stage)['files'],files);precise.assert_called_once()
            for changed in (dict(row,design_files={'wrong':'binding'}),dict(row,legacy_archive=str(raw)),
                            dict(row,legacy_capture=dict(receipt,gerber_sha256='wrong')),
                            dict(row,capture_directory=str(folder))):
                with self.subTest(changed=changed),self.assertRaises(ValueError):s.verify_side(changed,idx,stage)
            for change in ({'new_index':str(board)},{'design_files':{'changed':'data'}},{'legacy_raw_archive_sha256':'wrong'}):
                rpath.write_text(json.dumps(dict(rr,**change)))
                with self.assertRaises(ValueError):s.verify_side(row,idx,stage)
            rpath.write_text(json.dumps(rr))
        # No native service ran; mocked bound47 above isolates the exact
        # new side identity gate and cannot establish actual geometry.

    def test_gate_final_inventory_and_alias_must_be_actual_second_not_first(self):
        # Fully synthetic fixture with mocked native receipt/graph readers.
        # Exercise the actual selected-output join, first/second CAD
        # inventories, exact member alias and no reused-capture checks.
        import json,hashlib,copy,shutil
        stage=self.root/'gate';stage.mkdir()
        first=stage/'CopperCandidate'/'x.eprj3';second=stage/'CopperStabilized'/'x.eprj3'
        for ix in (first,second):
            ix.parent.mkdir();ix.write_bytes(b'fixture')
        before=self.archive('five.zip',precision=5);precise=self.archive('six.zip',precision=6)
        def alias(name):
            path=stage/name;shutil.copyfile(before,path)
            with zipfile.ZipFile(path) as z:
                members={n:dict(bytes=len(z.read(n)),sha256=hashlib.sha256(z.read(n)).hexdigest()) for n in z.namelist()}
            return dict(path=str(path),sha256=s.fsha(path),files=members)
        one=alias('after-copper-initial.zip');two=alias('after-copper.zip')
        fs={'first':'only'};ss={'second':'only'}
        f1=stage/'native-evidence-first';f2=stage/'native-evidence-second'
        for f in (f1,f2):f.mkdir();shutil.copyfile(before,f/'native-gerber.zip')
        report={'results':{'pcb':{'fixture':'second'}},'raw_flylines':{'total':0}}
        (f2/'native-netlists.json').write_text(json.dumps({'layout':'{}'}))
        a=dict(index=first,files=fs,board=first,folder=f1,legacy=f1/'native-gerber.zip',
               receipt={'gerber_sha256':one['sha256'],'design_files':fs},meta={'review_archive':str(precise)},report=report)
        b=dict(index=second,files=ss,board=second,folder=f2,legacy=f2/'native-gerber.zip',
               receipt={'gerber_sha256':two['sha256'],'design_files':ss},meta={'review_archive':str(precise)},report=report)
        inv1=dict(post_regions={'cached':1},post_drawn={'cached':1},saved_pours=[{'id':'p'}],actual_copper=[{'id':'p','path_count':1}])
        inv2=dict(inv1,post_drawn={'cached':2},actual_copper=[{'id':'p','path_count':2}])
        graph={'after':dict(shorts=[],splits={},ground_root_count=1,via_count=0,orphan_area_mm2={'1':0,'2':0},
                     delta={str(l):dict(added_mm2=1.,outside_allowed_mm2=0.,added_orphan_mm2=0.,added_unapproved_mm2=0.,removed_protected_mm2=0.) for l in (1,2)})}
        fixed={('POUR','p'):dict(layerId=1,netName='GND',keepIsland=False)}
        state=[dict(id='p',layer=1,net='GND',islands=False)]
        operation=dict(saved=True,rebuilt=1,created=[],keepoutCreated=[],before=state,after=state)
        st=dict(status='complete',native_rebuild_attempts=1,physical_cam_equivalent=True,exact_legacy_and_precise_manufacturing_equivalence=True,
                manufacturing_approval=False,final_candidate_binding=ss,protected_noncache_records_equal=True,
                first={'legacy_same_as_initial_creation':s.same_artwork(before,before,5),'legacy_graph':graph,'precise_graph':graph},
                second={'legacy_graph':graph,'precise_graph':graph},first_creation_legacy=one,first_creation_archive=one['path'],
                first_creation_archive_sha256=one['sha256'],final_legacy_alias=two,legacy_artwork_equivalence=s.same_artwork(before,before,5),
                precise_artwork_equivalence=s.same_artwork(precise,precise,6),native_defined_pours=1,first_cache_sha256='ca',
                second_cache_sha256='cb',native_cache_records_equal=False,second_native_operation=operation,first_creation_graph=graph)
        st.update({'first_creation_'+k:v for k,v in inv1.items()})
        e=dict(inv2,initial_copper_stability=st,candidate_binding=ss,post_gerber=two,cam=graph,
               ground_generation_grid=[{'fixture':True}],native_operation={'created':['p']},
               post_drc=report['results']['pcb'],post_ratlines=report['raw_flylines'],
               post_native_netlist=hashlib.sha256(b'{}').hexdigest())
        def bind(ix):return fs if ix==first else ss
        def side(row,expected,stage):return a if expected==first else b
        def snap(ix):return fixed,{'p'},'ca' if ix==first else 'cb'
        with patch.object(s,'binding',side_effect=bind),patch.object(s,'verify_side',side_effect=side),\
             patch.object(s,'snapshot',side_effect=snap),patch.object(s,'inventory_fields',side_effect=lambda ix:inv1 if ix==first else inv2),\
             patch.object(s,'verify_grid') as grid:
            self.assertTrue(s.verify_evidence(e,second,ss,stage_directory=stage));self.assertEqual(grid.call_count,2)
            variants=[]
            for k in ('post_drawn','actual_copper'):
                q=copy.deepcopy(e);q[k]=inv1[k];variants.append(q)
            q=copy.deepcopy(e);q['initial_copper_stability']['first_creation_actual_copper']=inv2['actual_copper'];variants.append(q)
            q=copy.deepcopy(e);q['post_gerber']=one;variants.append(q)
            q=copy.deepcopy(e);q['post_drc']={'fixture':'first'};variants.append(q)
            q=copy.deepcopy(e);q['initial_copper_stability']['second_cache_sha256']='ca';variants.append(q)
            q=copy.deepcopy(e);q['native_operation']['created']=['unknown'];variants.append(q)
            for changed in variants:
                with self.subTest(changed=list(changed)),self.assertRaises(ValueError):
                    s.verify_evidence(changed,second,ss,stage_directory=stage)
        # These mocked readers are not a new native manufacturing receipt.

    def test_evidence_gate_selected_requires_exact_trusted_receipt_before_finish(self):
        from skill_pipeline import evidence_gate
        from test_precision_cam_scope import choose,context
        p=choose();ctx=context(p)
        files=ctx['index_binding']
        e=dict(candidate_binding=files,actual_copper=[{'id':'g','path_count':1}],saved_pours=[{'id':'g'}],
               cam={'after':{'shorts':[],'splits':{},'ground_root_count':1}},native_operation={'saved':True,'rebuilt':1},
               precision_cam_scope=p,precision_cam_required=ctx['native_cam_evidence_mode'],
               precision_cam_stage_binding=ctx['precision_cam_stage_binding'])
        with patch.object(s,'verify_evidence',return_value=True) as v:
            evidence_gate('copper',e,Path('candidate'),Path('board'),files,files,
                          precision_scope=p,precision_stage_binding=ctx['precision_cam_stage_binding'])
            v.assert_called_once_with(e,Path('candidate'),files)
            for field in ('precision_cam_required','precision_cam_scope','precision_cam_stage_binding'):
                bad=dict(e);bad.pop(field)
                with self.assertRaises(ValueError):
                    evidence_gate('copper',bad,Path('candidate'),Path('board'),files,files,
                                  precision_scope=p,precision_stage_binding=ctx['precision_cam_stage_binding'])
            with self.assertRaises(ValueError):evidence_gate('copper',e,Path('candidate'),Path('board'),files,files)
            with patch.object(s,'verify_evidence',side_effect=ValueError('stale actual second binding')):
                with self.assertRaises(ValueError):
                    evidence_gate('copper',e,Path('candidate'),Path('board'),files,files,
                                  precision_scope=p,precision_stage_binding=ctx['precision_cam_stage_binding'])
        legacy={k:v for k,v in e.items() if not k.startswith('precision_')}
        with patch.object(s,'verify_evidence') as untouched:
            evidence_gate('copper',legacy,Path('candidate'),Path('board'),files,files)
            untouched.assert_not_called()

    def test_legacy_no_extra_native_rebuild(self):
        with patch('precision_cam_scope.enabled',return_value=False),patch.object(copper,'_normal_copper',return_value={'legacy':True}) as old,patch.object(copper,'_run') as new:
            self.assertEqual(copper.run('fixture',{}),{'legacy':True});old.assert_called_once();new.assert_not_called()
    def test_selected_no_legacy_fallback(self):
        with patch('precision_cam_scope.enabled',return_value=True),patch.object(copper,'_normal_copper') as old,patch.object(copper,'_run',return_value={'status':'blocked'}) as new:
            out=copper.run('fixture',{});self.assertEqual(out['status'],'blocked')
            old.assert_not_called();new.assert_called_once()
        with patch('precision_cam_scope.enabled',return_value=True),patch('rail_bank.eligible',return_value=True),patch.object(copper,'_normal_copper') as old,patch.object(copper,'_run') as new:
            out=copper.run('fixture',{'policy':{'route_engine':'local'}})
            self.assertEqual(out['status'],'blocked');old.assert_not_called();new.assert_not_called()
        with patch('precision_cam_scope.enabled',side_effect=ValueError('bad bound selected proof')),patch.object(copper,'_normal_copper') as old:
            out=copper.run('fixture',{});self.assertEqual(out['status'],'blocked');old.assert_not_called()
if __name__=='__main__':unittest.main(verbosity=2)
