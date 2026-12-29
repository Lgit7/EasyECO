"""Synthetic offset geometry regression; not native evidence or manufacturing approval."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from copy import deepcopy
from offset_round_drill import *
from shapely.geometry import box
p=dict(layer=12,plated=True,x=100,y=200,angle=90,instance=dict(x=1200,y=300,angle=180,layer=1),hole=dict(type='ROUND',dx=-.03,dy=.012,width=50,height=50))
v=expected_round(p)
assert abs(v[0]-(1100+.012)*MM)<1e-10 and abs(v[1]-(100+.03)*MM)<1e-10
assert unique_actual(p,[v])==(0,v)
n=2
def reject(fun):
 global n
 try: fun()
 except ValueError: n+=1;return
 raise AssertionError('unexpected acceptance')
reject(lambda:unique_actual(p,[(1100*MM,100*MM,v[2])]))
reject(lambda:unique_actual(p,[v,v]))
reject(lambda:unique_actual(p,[v],{0}))
reject(lambda:unique_actual(p,[(v[0],v[1],v[2]+.001)]))
for key,val in [('plated',False),('layer',1),('angle',float('nan'))]:
 q=deepcopy(p);q[key]=val;reject(lambda:expected_round(q))
q=deepcopy(p);q['instance']['layer']=2;reject(lambda:expected_round(q))
q=deepcopy(p);q['hole']['type']='SLOT';reject(lambda:expected_round(q))
q=deepcopy(p);q['hole']['height']=48;reject(lambda:expected_round(q))
q=deepcopy(p);q['hole']['dx']=q['hole']['dy']=0;reject(lambda:expected_round(q))
assert complete_annulus(Point(*v[:2]).buffer(v[2]/2+.1),v);n+=1
assert not complete_annulus(Point(*v[:2]).buffer(v[2]/2+.1).difference(box(v[0],v[1]-.01,v[0]+1,v[1]+.01)),v);n+=1
print(str(n)+' cases passed')
