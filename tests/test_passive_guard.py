import sys,unittest
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).resolve().parent
sys.path.insert(0,str((root/'app') if (root/'app').is_dir() else root.parent/'app'))
import rail_bank as R
TOPO=dict(status='not_recognized',stages=[],pairs=[],roles={},blockers=[],cautions=[])
def line(net='GND',layer=1,locked=False):
    return dict(netName=net,layerId=layer,width=6,startX=0,startY=0,endX=100,endY=0,locked=locked,groupId=0,partitionId='')
class Tests(unittest.TestCase):
    def test_precise_absence(self):
        self.assertTrue(R.passive_topology_absent(TOPO))
        self.assertTrue(R.passive_topology_absent(None));self.assertTrue(R.passive_topology_absent({}))
        for k,v in [('status','ambiguous'),('stages',[{}]),('pairs',[{}]),('roles',{'U':'x'}),('blockers',[{}]),('cautions',[{}]),('extra',True)]:
            self.assertFalse(R.passive_topology_absent(dict(TOPO,**{k:v})))
    def test_proposal_guard(self):
        rows=[('LINE','top',line()),('LINE','bottom',line(layer=2)),('LINE','locked',line(locked=True)),('LINE','other',line(net='VIN'))]
        policy=dict(copper_plan={'net':'GND','layers':[1,2]},power_topology=TOPO)
        with patch('skill_copper_stage.read',return_value={'parts':{}}),patch.object(R,'passive_return_eligible',return_value=True):
            self.assertEqual(set(R.editable(rows,[],policy,None)),{'top'})
            for delta in (dict(power_topology=dict(TOPO,status='ambiguous')),dict(critical_nets=['GND']),dict(critical_pairs=[{'net':'GND'}]),dict(copper_plan={'net':'GND','layers':[1]})):
                self.assertEqual(R.editable(rows,[],dict(policy,**delta),None),{})
        with patch('skill_copper_stage.read',return_value={'parts':{}}),patch.object(R,'passive_return_eligible',return_value=False):
            self.assertEqual(R.editable(rows,[],policy,None),{})
if __name__=='__main__':unittest.main(verbosity=2)
