"""Synthetic generic name/geometry failures. No private source coordinates or samples."""
import argparse,copy,hashlib,sys,unittest
from pathlib import Path
if __name__=="__main__":
    cli=argparse.ArgumentParser(add_help=False);cli.add_argument("--app")
    args,remaining=cli.parse_known_args();sys.argv=[sys.argv[0],*remaining]
    if args.app:sys.path.insert(0,args.app)
if not any((Path(str(entry))/"cam_probe_identity.py").is_file() for entry in sys.path):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from unittest.mock import patch
from shapely.geometry import box
from cam_probe_identity import classify, capture_pair, witness, full_rect_contact

def fixture():
    records=[('P1','1','SENSE','NET_3','root-a'),('U3','2','SENSE','NET_3','root-a'),
             ('C4','1','VB','VB','root-b'),('P1','2','VB','VB','root-b'),('U3','3','','NET_9','root-c')]
    known={};seen={};identity={};atoms={};roots={};labels={};copper={}
    for i,(ref,pin,n,tok,root) in enumerate(records):
        k=ref+'_'+pin;known[k]=n;roots[k]=root;labels[k]=n or 'NC:'+k
        identity.setdefault(ref,dict(footprint='F'+ref,uid='U'+ref,pins={}));identity[ref]['pins'][pin]=n
        atoms[k]=dict(ref=ref,pin=pin,id='pad'+str(i),net=n,shape=dict(type='RECT',width=20,height=30,radius=0),
            instance=dict(layer=1,x=i*80.,y=60.,angle=0),x=0.,y=0.,angle=0,layer=1)
        seen[k]=dict(PIN_NAME=k,NET_NAME=tok,PIN_NO=i+1,PIN_TYPE='SMD',LAYER='T',PAD_SHAPE='R',PAD_SIZEX=20.,PAD_SIZEY=30.,
            PIN_X=i*80.,PIN_Y=60.,PAD_ANGLE=0.,HOLE_SIZE=0,HOLE_LEN=0)
        x=i*80*.0254;y=60*.0254
        if n=='SENSE':copper[k]=box(x-.26,y-.39,x+.26,y+.39)
    return dict(known=known,seen=seen,identity=identity,atoms=atoms,roots=roots,labels=labels,shorts=[],splits={},alias_copper=copper)

class NameDiagnostic(unittest.TestCase):
    def test_complete_correspondence_never_grants_release(self):
        a=fixture();original=copy.deepcopy(a['seen']);r=classify(**a)
        self.assertEqual(r['raw_name_gate'],'blocked');self.assertFalse(r['release_authorized'])
        self.assertEqual(r['logical_pin_count'],5);self.assertEqual(r['named_net_count'],2);self.assertEqual(len(r['aliases']),1)
        x=r['aliases'][0];self.assertEqual((x['native_net'],x['raw_export_net']),('SENSE','NET_3'))
        self.assertEqual({p['probe_pin_raw'] for p in x['endpoints']},{'P1_1','U3_2'});self.assertEqual(a['seen'],original)
    def negative(self,fn):
        a=fixture();fn(a)
        with self.assertRaises(ValueError):classify(**a)
    def test_unreported_split_and_foreign_contact(self):
        self.negative(lambda a:a['roots'].__setitem__('U3_2','extra'))
        self.negative(lambda a:a['roots'].__setitem__('C4_1','root-a'))
        self.negative(lambda a:a['roots'].__setitem__('U3_3','root-a'))
    def test_global_shorts_splits_in_non_alias_block(self):
        self.negative(lambda a:a['shorts'].append(['VB','OTHER']))
        self.negative(lambda a:a['splits'].update({'VB':2}))
        self.negative(lambda a:a['roots'].__setitem__('P1_2','different-root'))
    def test_raw_to_native_must_be_bijective(self):
        self.negative(lambda a:a['seen']['P1_1'].update(NET_NAME='NET_4'))
        self.negative(lambda a:a['seen']['C4_1'].update(NET_NAME='NET_3'))
        self.negative(lambda a:a['seen']['U3_3'].update(NET_NAME='NET_3'))
        self.negative(lambda a:a['seen']['P1_1'].update(NET_NAME=''))
    def test_unauthorized_rename_or_alias_collision(self):
        for token in ['VCC','VB','NET_03','NET_3x','NET_4 ']:
            def change(a):
                for k in ('P1_1','U3_2'):a['seen'][k]['NET_NAME']=token
            self.negative(change)
    def test_complete_physical_and_logical_coverage(self):
        self.negative(lambda a:a['atoms'].pop('U3_2'));self.negative(lambda a:a['known'].pop('C4_1'))
        self.negative(lambda a:a['identity']['P1']['pins'].update({'99':'VB'}))
        self.negative(lambda a:a['atoms']['U3_2'].update(net='VB'))
        self.negative(lambda a:a['atoms']['P1_1'].update(id=''))
    def test_via_near_same_net_not_equivalent_to_split_or_foreign(self):
        a=fixture();a['roots']['via:1']='root-a';a['labels']['via:1']='SENSE';self.assertEqual(classify(**a)['aliases'][0]['actual_via_contacts_in_root'],['via:1'])
        a['labels']['via:1']='VB'
        with self.assertRaises(ValueError):classify(**a)
    def test_mirrored_partial_hole_nearby_or_rounded_geometry(self):
        self.negative(lambda a:a['atoms']['P1_1']['instance'].update(layer=2))
        self.negative(lambda a:a['seen']['P1_1'].update(HOLE_SIZE=10))
        self.negative(lambda a:a['seen']['P1_1'].update(PAD_SIZEX=3))
        self.negative(lambda a:a['seen']['P1_1'].update(PAD_ANGLE=90))
        self.negative(lambda a:a['seen']['P1_1'].update(PIN_X=10))
        self.negative(lambda a:a['atoms']['P1_1']['shape'].update(radius=2))
        self.negative(lambda a:a['alias_copper'].__setitem__('P1_1',box(-.005,1.5,.005,1.55)))
    def test_pin_and_via_names_cannot_replace_real_footprint_coverage(self):
        a=fixture();del a['known']['U3_2'];del a['seen']['U3_2'];del a['identity']['U3']['pins']['2'];del a['atoms']['U3_2'];del a['roots']['U3_2'];del a['labels']['U3_2']
        with self.assertRaises(ValueError):classify(**a)
    def test_no_mismatch_is_not_diagnostic_authority(self):
        a=fixture();a['seen']['P1_1']['NET_NAME']='SENSE';a['seen']['U3_2']['NET_NAME']='SENSE'
        with self.assertRaises(ValueError):classify(**a)
    def test_route_width_full_native_root_and_unused_name_reservation(self):
        from cam_probe_identity import verify_tracks
        a=[dict(native_net='SENSE',raw_export_net='NET_3')]
        l=('LINE','wire-a',dict(netName='SENSE',layerId=1,width=4.,startX=0.,startY=0.,endX=30.,endY=0.))
        geo={('SENSE',1):box(-.01,-.06,.8,.06)};q=verify_tracks([l],a,geo,{1:0.,2:0.})
        self.assertEqual(q,{'1':0.,'2':0.});self.assertEqual(a[0]['root_bound_native_segments'],1)
        with self.assertRaisesRegex(ValueError,'reserved'):verify_tracks([l,('NET','["NET","NET_3"]',{'netType':None})],a,geo,{})
        with self.assertRaisesRegex(ValueError,'fully on'):verify_tracks([l],a,{('SENSE',1):box(-.01,-.002,.8,.002)},{})
        hidden=('LINE','wire-b',dict(netName='SENSE',layerId=1,width=4.,startX=90.,startY=20.,endX=110.,endY=20.))
        with self.assertRaisesRegex(ValueError,'fully on'):verify_tracks([l,hidden],a,geo,{})
        with self.assertRaisesRegex(ValueError,'unsupported'):verify_tracks([l,('ARC','arc-a',{'netName':'SENSE'})],a,geo,{})
        with self.assertRaisesRegex(ValueError,'no actual'):verify_tracks([],a,geo,{})

    def test_engine_fingerprint_ties_cam_probe_identity_helper(self):
        import hashlib
        from types import SimpleNamespace
        from unittest.mock import patch
        import skill_pipeline
        for key in ('cam_probe_identity','via_neck_bound'):
            ctx=dict(version=0,missing=False)
            def spec(name):return None if name==key and ctx['missing'] else SimpleNamespace(origin='/synthetic/'+name+'.py')
            def hash_file(path):return hashlib.sha256((path.name+(str(ctx['version']) if path.name==key+'.py' else '')).encode()).hexdigest()
            with patch('importlib.util.find_spec',side_effect=spec),patch.object(skill_pipeline,'file_sha',side_effect=hash_file):
                a=skill_pipeline.copper_repeat_engine_sha256();self.assertIsInstance(a,str)
                ctx['version']=1;b=skill_pipeline.copper_repeat_engine_sha256();self.assertIsInstance(b,str);self.assertNotEqual(a,b)
                ctx['missing']=True;self.assertIsNone(skill_pipeline.copper_repeat_engine_sha256())


    def test_stale_source_binding(self):
        with patch('transaction.binding',return_value={'sch/s':'abc','pcb/x':'def'}):
            with self.assertRaises(ValueError):witness('src','base',{'kind':'fresh native JLCEDA connectivity only','passed':True,'design_files':{}})
    def test_cam_pair_without_evidence_does_not_authorize(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as d:
            p=Path(d)/'bad.zip';p.write_bytes(b'not gerber')
            cap={'path':str(p),'sha256':'0'*64}
            with patch('cam_probe_identity.witness',return_value=({},{})):
                with self.assertRaisesRegex(ValueError,'archive binding'):capture_pair('a','b',cap,cap,{},'base',{})
    @staticmethod
    def make_zip(path,names):
        from zipfile import ZipFile
        with ZipFile(path,'w') as z:
            for n in names:z.writestr(n,n.encode())
        return dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    files={n:dict(bytes=len(n.encode()),sha256=hashlib.sha256(n.encode()).hexdigest()) for n in names})
    def test_pair_checks_both_inventories_before_first_capture(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import Mock
        with TemporaryDirectory() as dd:
            d=Path(dd);one=self.make_zip(d/'a.zip',['top.GTL'])
            for names in (['top.GTL','Top.gtl'],['nested/x'],['sub'+chr(92)+'x'],['..']):
                two=self.make_zip(d/'b.zip',names)
                with patch('cam_probe_identity.witness',new_callable=Mock) as w:
                    with self.assertRaisesRegex(ValueError,'nesting|duplicate'):capture_pair('a','b',one,two,{},'raw',{})
                    w.assert_not_called()
    def test_single_immutable_archive_snapshot_and_expected_member_hash(self):
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile
        from pathlib import Path
        from cam_probe_identity import bound_archive
        with TemporaryDirectory() as dd:
            p=Path(dd)/'raw.zip';one=self.make_zip(p,['top.GTL']);f=bound_archive(one)
            self.make_zip(p,['bottom.GBL'])
            with ZipFile(f) as z:self.assertEqual(z.read('top.GTL'),b'top.GTL')
            with self.assertRaisesRegex(ValueError,'archive binding'):bound_archive(one)
            one=self.make_zip(p,['top.GTL']);one['files']['top.GTL']['bytes']+=1
            with self.assertRaisesRegex(ValueError,'member binding'):bound_archive(one)
    def test_component_and_pin_table_schema(self):
        from cam_probe_identity import check_table
        check_table({'fields':['X','Y'],'rows':[[1,2],[0,1]]})
        for fs,rows in [(['X','X'],[[1,2]]),(['X','x'],[[1,2]]),(['X','Y'],[[1]]),(['X'],[[1,2]]),(['X'],['a']),([' X'],[[1]])]:
            with self.assertRaises(ValueError):check_table({'fields':fs,'rows':rows})
if __name__=='__main__':unittest.main()
