"""Synthetic rectangle/PTH manufacturing geometry; never board approval."""
import copy
import hashlib
import math
import sys
import tempfile
import unittest
from pathlib import Path
from shapely import from_wkb
from shapely.geometry import Point, box, Polygon, LineString
from shapely.affinity import rotate, translate
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import pth_projection as m
import skill_copper_stage as sc

MM=m.MM
EMPTY={"1":[],"2":[]}


def fixture(rotation=0.,clear=.22):
    name='H_1';net='DATA';w,h,d=1.4,1.8,.65
    ix,iy=4.,-2.
    local=(1.2,.7);a=math.radians(rotation)
    x,y=ix+local[0]*math.cos(a)-local[1]*math.sin(a),iy+local[0]*math.sin(a)+local[1]*math.cos(a)
    land=translate(rotate(box(-w/2,-h/2,w/2,h/2),rotation+17,origin=(0,0)),x,y)
    native={'id':'synth-pad','ref':'H','pin':'1','known':True,'plated':True,'net':net,'layer':12,
      'shape':{'type':'RECT','width':w/MM,'height':h/MM,'radius':0.},
      'hole':{'type':'ROUND','width':d/MM,'height':d/MM,'dx':0.,'dy':0.,'radius':0.,'relative_angle':90.},
      'x':local[0]/MM,'y':local[1]/MM,'angle':17.,
      'instance':{'layer':1,'x':ix/MM,'y':iy/MM,'angle':rotation}}
    probe=dict(PIN_NAME=name,PIN_TYPE='DIP',LAYER='T',NET_NAME=net,PAD_SHAPE='R',
       PIN_X=x/MM,PIN_Y=y/MM,PAD_ANGLE=(rotation+17)%180,PAD_SIZEX=w/MM,PAD_SIZEY=h/MM,
       HOLE_SIZE=d/MM,HOLE_LEN=d/MM)
    ground=box(-12,-12,12,12).difference(land.buffer(clear,quad_segs=64))
    args=[{name:probe},{name:net},{name:[(1,0),(2,0)]},{1:[land],2:[land]},{name:[1,2]},{1:ground,2:ground}]
    return args, {name:native}, {name:(x,y,d)}, land


def compute(f):
    a,p,d,land=f
    return m.regions_for_net('DATA',*a,rectangular_pads=p,round_drills=d)


class RectPhysical(unittest.TestCase):
    def test_actual_geometry_both_layers_rotated_non_square(self):
        for angle in (0.,90.,53.):
            f=fixture(angle);a,p,d,land=f;out=compute(f)
            self.assertEqual([len(out[l]) for l in ('1','2')],[1,1])
            for layer in ('1','2'):
                r=out[layer][0];self.assertEqual(r['native_pad_id'],'synth-pad')
                self.assertAlmostEqual(r['physical_local_pad_area_mm2'],land.area,places=9)
                self.assertAlmostEqual(r['measured_pad_ground_clearance_mm'],.22,places=3)
                self.assertEqual(r['actual_plated_drill_mm'],list(d['H_1']))
                zone=from_wkb(bytes.fromhex(r['geometry_wkb_hex']))
                self.assertLess(zone.hausdorff_distance(land.buffer(.225,quad_segs=32)),.0001)
    def test_probe_r_without_native_or_actual_drill_has_no_credit(self):
        a,p,d,g=fixture()
        self.assertEqual(m.regions_for_net('DATA',*a),EMPTY)
        self.assertEqual(compute((a,{},d,g)),EMPTY)
        self.assertEqual(compute((a,p,{},g)),EMPTY)
    def test_exact_probe_center_shape_rotation_and_dimensions(self):
        for k,v in [('PIN_NAME','X_1'),('PIN_X',123.),('PAD_SIZEX',45.),('PAD_SIZEY',45.),
                    ('PAD_ANGLE',37.),('NET_NAME','OTHER'),('LAYER','B'),('PIN_TYPE','SMD'),
                    ('HOLE_SIZE',12.),('HOLE_LEN',12.),('PAD_SHAPE','OVAL')]:
            f=fixture();f[0][0]['H_1'][k]=v;self.assertEqual(compute(f),EMPTY,k)
    def test_exact_native_centered_plated_rectangle(self):
        for k,v in [('layer',1),('plated',False),('known',False),('net','OTHER'),
                    ('angle',32.),('x',20.),('ref','X'),('pin','2')]:
            f=fixture();f[1]['H_1'][k]=v;self.assertEqual(compute(f),EMPTY,k)
        for section,k,v in [('shape','type','ELLIPSE'),('shape','radius',.4),('shape','width',8.),
                            ('hole','type','SLOT'),('hole','dx',1.),('hole','dy',1.),
                            ('hole','height',10.),('hole','width',0.),('instance','layer',2),
                            ('instance','angle',80.)]:
            f=fixture();f[1]['H_1'][section][k]=v;self.assertEqual(compute(f),EMPTY,(section,k))
    def test_actual_drill_exact_position_and_diameter(self):
        for delta in ((.0002,0,0),(0,.01,0),(0,0,.0002),(0,0,.5)):
            f=fixture();f[2]['H_1']=tuple(x+y for x,y in zip(f[2]['H_1'],delta))
            self.assertEqual(compute(f),EMPTY,delta)
    def test_each_layer_requires_exact_land_and_full_actual_annulus(self):
        for layer in (1,2):
            f=fixture();a,p,d,land=f
            x,y,_=d['H_1']
            a[3][layer]=[Point(x,y).buffer(.6)]
            self.assertEqual(compute(f),EMPTY)
            for bad in (land.intersection(box(x-3,y-3,x+.49,y+3)),
                        # Small internal sliver crossing the actual drill ring,
                        # occupying well under 2% of the nominal pad.
                        land.difference(box(x+.28,y-.005,x+.40,y+.005)),
                        # Truncated corner is not excused by >98% area.
                        land.difference(Point(*list(land.exterior.coords)[0]).buffer(.12)),
                        # Missing outer land with adjacent connected trace.
                        land.intersection(box(x-4,y-4,x+.52,y+4)).union(box(x-.3,y-.12,x+4,y+.12))):
                a[3][layer]=[bad]
                self.assertEqual(compute(f),EMPTY,(layer,bad.area))
    def test_shared_actual_drill_is_ambiguous(self):
        f=fixture()
        f[2]['OTHER_1']=f[2]['H_1']
        self.assertEqual(compute(f),EMPTY)

    def test_wrong_layer_or_foreign_label_never_contributes(self):
        f=fixture();a,p,d,g=f
        a[4]['H_1']=[1];self.assertEqual(compute(f),EMPTY)
        a[4]['H_1']=[1,2];a[2]['H_1']=[(1,0),(1,0)]
        self.assertEqual(compute(f),EMPTY)
        a[2]['H_1']=[(1,0),(2,0)];a[1]['OTHER_1']='OTHER';a[2]['OTHER_1']=[(2,0)]
        self.assertEqual(compute(f),EMPTY)
    def test_foreign_ground_must_be_near_valid_and_disjoint(self):
        self.assertEqual(compute(fixture(clear=.6)),EMPTY)
        f=fixture();a,p,d,land=f;a[-1][2]=land
        out=compute(f);self.assertEqual(out['2'],[]);self.assertEqual(len(out['1']),1)
        a[-1][1]=Polygon();self.assertEqual(compute(f),EMPTY)
    def test_adjacent_copper_does_not_expand_attribution_and_raw_gap_stays(self):
        f=fixture();a,p,d,land=f;x,y,_=d['H_1']
        a[3][2]=[land.union(LineString([(x,y),(x+4,y)]).buffer(.1))]
        # Plane clears the connected trace and an unrelated remote void.
        a[-1][2]=a[-1][2].difference(a[3][2][0].buffer(.22)).difference(box(x+4.5,y-.5,x+5.5,y+.5))
        regions=compute(f);self.assertEqual(len(regions['2']),1)
        z=from_wkb(bytes.fromhex(regions['2'][0]['geometry_wkb_hex']))
        self.assertLess(z.bounds[2],x+1.4)
        path=LineString([(x-2,y),(x+6,y)]);plane=a[-1][2]
        raw=path.difference(plane).length
        row=dict(length_mm=path.length,opposite_ground_projection_mm=path.intersection(plane).length,
            uncovered_mm=raw,pth_regions_by_layer=regions)
        saved={k:row[k] for k in ('length_mm','opposite_ground_projection_mm','uncovered_mm')}
        m.detail(row,path,plane,1)
        self.assertEqual({k:row[k] for k in saved},saved)
        self.assertAlmostEqual(row['near_pth_mm']+row['away_from_pth_mm'],raw)
        self.assertGreater(row['away_from_pth_mm'],3.)
    def test_no_geometry_on_other_layer_no_classification(self):
        f=fixture();a,p,d,g=f;a[-1][2]=Polygon();regions=compute(f)
        x,y,_=d['H_1'];path=LineString([(x-1,y),(x+2,y)])
        row=dict(uncovered_mm=path.length,pth_regions_by_layer=regions)
        m.detail(row,path,a[-1][2],1)
        self.assertAlmostEqual(row['away_from_pth_mm'],path.length)
        self.assertEqual(row['near_pth_mm'],0.)
    def test_malformed_rectangle_does_not_suppress_valid_circular_contact(self):
        f=fixture();a,p,d,g=f
        x,y=0.,3.;disk=Point(x,y).buffer(.5,quad_segs=64)
        a[0]['Q_1']={'PIN_TYPE':'DIP','NET_NAME':'DATA','PAD_SHAPE':'C',
           'PIN_X':x/MM,'PIN_Y':y/MM,'PAD_SIZEX':1/MM,'PAD_SIZEY':1/MM,'HOLE_SIZE':.6/MM,'HOLE_LEN':.6/MM}
        a[1]['Q_1']='DATA';a[2]['Q_1']=[(1,1),(2,1)];a[4]['Q_1']=[1,2]
        for layer in (1,2):
            a[3][layer].append(disk);a[-1][layer]=a[-1][layer].difference(disk.buffer(.2))
        del p['H_1']['shape']['width']
        out=compute(f);self.assertEqual([r['pin'] for r in out['1']],['Q_1'])
        self.assertEqual([r['pin'] for r in out['2']],['Q_1'])


class ExactCaptureReceipt(unittest.TestCase):
    def test_archive_and_saved_design_must_match_previous_receipt(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            d=Path(tmp);idx=d/'Synthetic.eprj3';idx.write_text('{}')
            board=d/'Synthetic.epcb2';board.write_text('synthetic')
            arc=d/'cam.zip';arc.write_bytes(b'synthetic archive fixture')
            receipt={'design_files':sc.binding(idx),'gerber_sha256':hashlib.sha256(arc.read_bytes()).hexdigest()}
            snapshot=sc._bound_projection_archive(idx,arc,receipt)
            self.assertEqual(snapshot.getvalue(),arc.read_bytes())
            for bad in ({},dict(receipt,design_files={'wrong':'sha'}),
                        dict(receipt,gerber_sha256='0'*64)):
                with self.assertRaises(ValueError):sc.cam_capture(idx,arc,{},None,projection_binding=bad)
            arc.write_bytes(b'other bytes')
            with self.assertRaisesRegex(ValueError,'CAM binding'):
                sc.cam_capture(idx,arc,{},None,projection_binding=receipt)
            self.assertEqual(snapshot.getvalue(),b'synthetic archive fixture')
            arc.write_bytes(snapshot.getvalue());board.write_text('tampered')
            with self.assertRaisesRegex(ValueError,'design binding'):
                sc.cam_capture(idx,arc,{},None,projection_binding=receipt)


if __name__=='__main__':
    unittest.main(verbosity=2)
