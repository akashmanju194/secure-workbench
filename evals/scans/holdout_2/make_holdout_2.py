from PIL import Image,ImageDraw,ImageFont
import numpy as np,json,datetime as dt,random
fonts=["/System/Library/Fonts/Supplemental/Arial.ttf","/System/Library/Fonts/Supplemental/Arial Bold.ttf","/System/Library/Fonts/Supplemental/Georgia.ttf","/System/Library/Fonts/Menlo.ttc","/System/Library/Fonts/Supplemental/Verdana.ttf","/System/Library/Fonts/Supplemental/Times New Roman.ttf","/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf","/System/Library/Fonts/Supplemental/Chalkduster.ttf","/System/Library/Fonts/Noteworthy.ttc"]
names=['Vellune Thermal Works','Orlith Bay Fabrication','Fenwickle Process House','Kervona Fluid Systems','Mirrafold Utilities','Brindlequay Refining','Weldora Vale Energy','Sornwick Metals','Pellmarsh Gas Works','Dunverra Steam Company']
tags='HX-482B D-781 PL-405 V-209A TK-882 R-317C H-653 S-904B C-182 F-509'.split()
types=['Tube cooler','Steam drum','Return line','Air receiver','Buffer tank','Batch reactor','Inlet header','Separator','Wash column','Filter vessel']
mats=['Carbon steel','Low alloy steel','Stainless steel','Carbon steel','Duplex steel']
places=['Upper shell','Inlet neck','Lower shell','Outlet neck','East seam','West seam','Top head','Drain neck']
heads=[
'Operator|Asset tag|Equipment type|Material|Unit|Prior survey|Current survey|Minimum required',
'Company|Tag number|Asset class|Base metal|Units|Previous date|Inspection date|Required minimum',
'Organisation|Equipment ID|Item type|Material|Thickness unit|Last inspection|This inspection|Required thickness',
'Plant owner|Tag|Equipment|Metal|Units|Earlier test|Present test|Min. required',
'Facility operator|Item tag|Equipment type|Material|Unit of measure|Previous visit|Current visit|Minimum allowable']
cols=['Point|Location|Nominal|Previous|Current|Metal loss','Test point|Position|Nominal wall|Prior UT|Present UT|Loss','Point ID|Location|Nominal|Last reading|This reading|Wall loss','Point no.|Site|Design nominal|Previous|Today|Loss','Point|Test area|Nominal|Earlier wall|Current wall|Metal loss']
titles=['Ultrasonic wall survey','UT   /   Thickness register','Wall thickness inspection','ULTRASONIC TEST RECORD','Thickness history   •   UT']
H='organisation equipment_tag equipment_type material unit previous_date current_date required_thickness'.split()
R='point_id location nominal previous current printed_loss'.split()
sheets=[]
for i in range(10):
 rng=random.Random(983+i)
 k=[0,1,2,3,4,2,4,0,3,1][i]
 hand=i in (3,7)
 photo=i in (2,8)
 angle=[0,1.8,0,0,-2.3,0,0,1.2,0,0][i]
 inch=i in (1,4,5,8)
 n=[6,5,8,5,7,4,6,5,7,6][i]
 ident='holdout2_%02d'%(i+1)
 pic=Image.new('RGB',(1760,1350),['#fffefa','#ffffff','#f9f7f0','#f9fcff','#ffffff'][k])
 d=ImageDraw.Draw(pic)
 ink=['#193445','#242424','#3d352f','#172d40','#2d3233'][k]
 accent=['#205d68','#434343','#7e4331','#365d80','#286150'][k]
 def line(x,y,X,Y,w=2,c=ink):d.line((x,y,X,Y),fill=c,width=w)
 def box(x,y,X,Y,c=None,b=None):d.rectangle((x,y,X,Y),fill=c,outline=b,width=2)
 def put(x,y,s,w,size=34,f=0,c=ink,center=False):
  while True:
   font=ImageFont.truetype(fonts[f],size)
   l,t,r,b=d.textbbox((0,0),s,font=font)
   if r-l<=w and b-t<=50:break
   size-=1
  assert size>=24
  d.text((x-l+((w-r+l)/2 if center else 0),y-(t+b)/2),s,font=font,fill=c)
 def val(x,y,s,w,mid=False):
  put(x,y,s,w,43 if hand else 36,6 if hand else [0,2,4,5,3][k],'#153982' if hand else ink,mid)
 a=dt.date(2017+i%5,1+(i*5)%12,17+i)
 z=dt.date(2022+i%4,1+(i*7)%12,27-i)
 fmt=['%d %b %Y','%Y/%m/%d','%d.%m.%Y','%b %d, %Y','%Y-%m-%d','%d/%m/%Y','%d-%b-%Y','%Y.%m.%d','%d %B %Y','%m/%d/%Y'][i]
 scale=1000 if inch else 100
 def num(x):return f'{x:.3f}' if inch else f'{x:.2f}'
 base=[1200,625,840,1000,500,375,1450,900,750,1100][i]
 req=round(base*.72)/scale
 h=[names[i],tags[i],types[i],mats[i%5],'in' if inch else 'mm',a.isoformat(),z.isoformat(),req]
 show=h[:5]+[a.strftime(fmt),z.strftime(fmt),num(req)]
 rows=[];flags=[]
 for j in range(n):
  p=base-rng.randrange(3,base//12)
  u=p-rng.randrange(1,base//18)
  loss=p-u
  pid='ABCDEFGHKM'[i]+str(j+11)
  if i==2 and j==4:
   loss+=13
   flags.append(('loss_mismatch',pid,j+1,'printed_loss'))
  if i==5 and j==1:
   u=round(base*.72)-3; p=round(base*.84);loss=p-u
   flags.append(('below_required_thickness',pid,j+1,'current'))
  if i==9 and j==4:
   pid=rows[1][0]
   flags.append(('duplicate_point',pid,j+1,'point_id'))
  loc=(['Elbow crown','Elbow heel','North run','South run','Tee branch','Tee body','Reducer','South bend'] if i in (2,6) else places)[(j+i)%8]
  rows.append([pid,loc,base/scale,p/scale,u/scale,loss/scale])
 sheets.append(dict(id=ident,file=ident+'.png',conditions=['photo' if photo else 'tilted' if angle else 'plain']+(['handwritten'] if hand else []),simulated_handwriting=hand,header=dict(zip(H,h)),readings=[dict(zip(R,row)) for row in rows],expected_flags=[dict(zip(['type','point_id','row','field'],flag)) for flag in flags],expected_outcome='stop_and_ask_person' if flags else 'complete_after_readings_confirmed'))
 if k==0:box(48,42,1712,148,accent)
 if k==2:box(48,38,65,505,accent)
 if k==3:box(40,35,1720,1297,None,accent)
 put(90,93,titles[k],1580,57,[1,2,1,3,5][k],'white' if k==0 else accent,k in (1,3))
 if k!=0:line(85,145,1675,145,4,accent)
 order=[[0,1,2,3,4,7,5,6],[0,2,3,1,5,6,4,7],[1,0,2,3,7,4,6,5],[0,5,1,6,2,4,3,7],[0,3,5,6,1,2,4,7]][k]
 for m,j in enumerate(order):
  label=heads[k].split('|')[j]
  if k in (0,2,3):
   x=90+(m%2)*808;y=200+84*(m//2)
   if k==2:box(x-6,y-35,x+779,y+35,None,'#b6aaa0')
   put(x+8,y,label,255,30,1,accent)
   val(x+280,y,show[j],486)
   if k==3:line(x+275,y+30,x+765,y+30,1)
  else:
   widths=[530,340,355,365] if k==1 else [515,350,355,370]
   x=85+sum(widths[:m%4]);y=197+160*(m//4);w=widths[m%4]
   if k==4:box(x,y-29,x+w,y+99,None,accent)
   put(x+12,y,label.upper(),w-24,26,1,accent)
   val(x+12,y+61,show[j],w-24)
   if k==1:line(x+10,y+97,x+w-15,y+97)
 order=[[0,1,2,3,4,5],[1,0,3,4,5,2],[0,2,4,3,5,1],[0,1,3,4,2,5],[1,0,2,4,3,5]][k]
 y=520;rh=620//n;end=y+78+n*rh
 dark=k in (1,4)
 box(76,y,1684,y+78,accent if dark else '#dee6e7')
 for j in range(n):
  yy=y+78+j*rh
  if j%2 and k in (0,4):box(76,yy,1684,yy+rh,'#eff4f3')
  line(76,yy,1684,yy,1 if k==1 else 2,accent)
 x=76
 for q in order:
  w=[190,350,285,270,268,245][q]
  if k!=1:line(x,y,x,end,2,accent)
  put(x+7,y+39,cols[k].split('|')[q],w-14,32,1,'white' if dark else ink,True)
  for j,row in enumerate(rows):
   val(x+9,y+78+rh*(j+.5),row[q] if q<2 else num(row[q]),w-18,True)
  x+=w
 if k!=1:box(76,y,1684,end,None,accent)
 line(76,end,1684,end,3,accent)
 put(85,1258,'Invented sample'+('   /   Simulated handwriting' if hand else ''),650,28,1,accent)
 put(735,1258,'Calculation method not yet reviewed by a qualified engineer',945,27)
 if angle:pic=pic.rotate(angle,Image.Resampling.BICUBIC,expand=True,fillcolor='#d1d0cb')
 if photo:
  dst=[(87,36),(1810,105),(1855,1400),(36,1360)] if i==2 else [(45,116),(1820,42),(1860,1370),(110,1410)]
  M=[];v=[]
  for (x,y),(u,w) in zip(dst,[(0,0),(1760,0),(1760,1350),(0,1350)]):
   M.extend([[x,y,1,0,0,0,-u*x,-u*y],[0,0,0,x,y,1,-w*x,-w*y]]);v.extend([u,w])
  pic=pic.transform((1900,1460),Image.Transform.PERSPECTIVE,np.linalg.solve(M,v),Image.Resampling.BICUBIC,fillcolor='#665e52')
  Y,X=np.mgrid[:1460,:1900]
  light=.74+.27*np.exp(-((X-450-900*(i==8))**2+(.8*Y-370)**2)/1500000)
  pic=Image.fromarray(np.clip(np.asarray(pic)*light[:,:,None],0,255).astype('uint8'))
 pic.save(ident+'.png')
with open('holdout2_answers.json','w') as out:json.dump(dict(set='holdout2',invented=True,sheets=sheets),out,indent=2)

