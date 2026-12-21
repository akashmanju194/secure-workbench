import json,hashlib
from decimal import Decimal
from datetime import date
from pathlib import Path
from PIL import Image
raw=Path('holdout2_answers.json').read_bytes()
data=json.loads(raw.decode('utf8'),parse_float=Decimal)
assert data['set']=='holdout2' and data['invented'] is True and len(data['sheets'])==10
issues=[]; units=[]
for index,s in enumerate(data['sheets'],1):
 assert s['id']==f'holdout2_{index:02}' and s['file']==s['id']+'.png'
 with Image.open(s['file']) as im:
  assert 1400<=im.width<=2000 and im.n_frames==1
  im.verify()
 assert s['conditions'] and type(s['simulated_handwriting']) is bool
 h=s['header']
 assert set(h)==set('organisation equipment_tag equipment_type material unit previous_date current_date required_thickness'.split())
 assert all(h.values()) and h['unit'] in ('mm','in')
 units.append(h['unit'])
 assert date(1950,12,31)<date.fromisoformat(h['previous_date'])<date.fromisoformat(h['current_date'])<date.today()
 assert 4<=len(s['readings'])<=8
 seen=set(); flags=[]; positive=False
 for i,r in enumerate(s['readings'],1):
  assert set(r)==set('point_id location nominal previous current printed_loss'.split())
  key=r['point_id']
  assert key and r['location']
  n,p,c,l=[r[f] for f in ('nominal','previous','current','printed_loss')]
  assert all(type(x) in (Decimal,int) for x in (n,p,c,l,h['required_thickness']))
  assert n>=p>0 and c>0 and h['required_thickness']>0
  positive |= p>c and l>0
  for test,t,f in [(key in seen,'duplicate_point','point_id'),(c>p,'thickness_grew','current'),(p-c!=l,'loss_mismatch','printed_loss'),(4*c<3*p,'sudden_drop','current'),(c<h['required_thickness'],'below_required_thickness','current'),(4*n<3*c,'nominal_far_below_current','nominal')]:
   if test: flags.append(dict(type=t,field=f,row=i,point_id=key))
  seen.add(key)
 assert positive and flags==s['expected_flags']
 assert s['expected_outcome']==('stop_and_ask_person' if flags else 'complete_after_readings_confirmed')
 if flags:
  assert len(flags)==1
  issues.append(flags[0]['type'])
assert len(issues)==len(set(issues))==3 and min(units.count(u) for u in ('mm','in'))>=2
print(hashlib.sha256(raw).hexdigest())
