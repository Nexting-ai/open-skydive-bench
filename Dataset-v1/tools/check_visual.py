"""Offline cross-checks using pixels and external historical receipts. No model or desktop."""
from pathlib import Path
import sys, json
from PIL import Image
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from grade import ROOT,lines,indexed,grade

x=indexed(lines('inputs.jsonl'))
s=lines('schedule.jsonl')
pred=[]
cells=[]
for r in s:
    for turn in x[r['id']]['turns']:
        with Image.open(ROOT/turn['screen']) as im:
            im.load()
            assert im.format=='PNG'
            if r['case']!='G01':continue
            rgb=np.asarray(im)
            ys,xs=np.where((rgb[:,:,2]>215)&(rgb[:,:,0]<80)&(rgb[:,:,1]>75))
            assert len(xs)==30*30
            px,py=np.median(xs),np.median(ys)
            cells.append(int(py//32)*16+int(px//32))
            if not r['warmup']:
                pred.append({'id':r['id'],'actions':[{'action':'click','x':px/im.width,'y':py/im.height}]})
if len(sys.argv)>1:
    old=[json.loads(l)['hit']['cell'] for l in Path(sys.argv[1]).read_text().splitlines()]
    assert cells==old
    print('Previous grid log matches all',len(old),'positions')
assert all(l!=r for l,r in zip(cells,cells[1:]))
g=grade(json.loads(json.dumps(pred)),['G01'])
assert g['groups']['G01']['outcomes']=={'ok':200}
print('Image-based blue grid reference',g)
