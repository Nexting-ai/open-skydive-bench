"""Validate the corpus without a model, device, or network."""
from pathlib import Path
from collections import Counter
import json, csv, wave, hashlib
from grade import ROOT, indexed, lines, correct, size, grade

def check(value,msg):
    if not value: raise ValueError(msg)

def main():
    x=indexed(lines('inputs.jsonl'))
    y=indexed(lines('answers.jsonl'))
    s=indexed(lines('schedule.jsonl'))
    scripts=indexed(lines('scripts.jsonl'))
    check(x.keys()==y.keys()==s.keys() and len(x)==1073,'unmatched input and answer')
    check(scripts.keys()=={k for k,r in s.items() if r['track']=='session'} and len(scripts)==480,'session ids')
    counts=Counter(r['group'] for r in s.values() if not r['warmup'])
    check(len(counts)==30 and counts['G01']==200 and all(n==30 for k,n in counts.items() if k!='G01'),'group count')
    base={r['id'] for r in csv.DictReader((ROOT/'baseline.csv').open())}
    check(base<={r['case'] for r in s.values()} and len(base)==19,'coverage')
    expected_wav=set(); expected_png=set()
    for folder in ('wav','png'):
        for f in (ROOT/folder).glob('*.'+folder):
            if folder=='wav':
                with wave.open(str(f),'rb') as wav:
                    check(wav.getparams()[:3]==(1,2,24000) and wav.getnframes()%480==0,'pcm '+str(f))
                    raw=wav.readframes(wav.getnframes())
                    check(wav.getnframes()*2==len(raw)>0,'short WAV')
            else:raw=f.read_bytes()
            check(hashlib.sha256(raw).hexdigest()[:20]==f.stem,'bad media digest')
    refs={}; predictions=[]; codes=set()
    for k,r in s.items():
        turns=x[k]['turns']
        check(len(turns)==(2 if r['case']=='V03' else 1),k)
        pair=(r['group'],r['attempt'])
        check(pair not in refs,'duplicate plan index')
        refs[pair]=k
        for turn in turns:
            check(set(turn)<={'audio','screen','text'},'metadata leak')
            expected_png.add(turn['screen'])
            if 'audio' in turn:expected_wav.add(turn['audio'])
        if k in scripts:
            if 'next_screen' in scripts[k]:expected_png.add(scripts[k]['next_screen'])
            continue
        actions=[]
        check(len(y[k]['expected'])==len(turns),k)
        for turn,label in zip(turns,y[k]['expected']):
            w,h=size(turn['screen'])
            if label['action']=='click':
                l,t,right,b=label['box']
                check(0<=l<right<=w and 0<=t<b<=h,k)
                p=dict(action='click',x=(l+right)/2/w,y=(t+b)/2/h)
                bad=dict(action='click',x=0 if l>0 else 1,y=0 if t>0 else 1)
                check(not correct(turn,label,dict(p,x=True)),k)
            elif label['action']=='type':
                p=label;bad=dict(p,text=p['text']+' ')
                if r['case'] in ('X05','X06'):codes.add(label['text'])
            else:
                p=dict(action='done',text='No action');bad=dict(action='click',x=.5,y=.5)
            check(correct(turn,label,p) and not correct(turn,label,bad),'judge '+k)
            actions.append(p)
        if not r['warmup']:predictions.append(dict(id=k,actions=actions))
    check(len(codes)==60,'nonunique codes')
    check(expected_png=={str(p.relative_to(ROOT)) for p in (ROOT/'png').glob('*.png')},'png inventory')
    check(expected_wav=={str(p.relative_to(ROOT)) for p in (ROOT/'wav').glob('*.wav')},'wav inventory')
    for j in range(1,31):
        for a,b,same in [('X01-clean','X01-noise','screen'),('X02-clean','X02-noise','screen'),
                        ('X01-clean','X03-clean','screen'),('X02-clean','X04-clean','screen'),
                        ('X05','X06','audio')]:
            u,v=refs[a,j],refs[b,j]
            m,n=x[u]['turns'][0],x[v]['turns'][0]
            check(m[same]==n[same] and m!=n,'bad task pairing')
            check((y[u]['expected']==y[v]['expected'])==b.endswith('noise'),'bad answer pairing')
    check(all(t['accuracy_pct']==100 for t in grade(predictions)['groups'].values()),'reference answers')
    check(not grade(predictions[:-1])['complete'],'missing results')
    check('wrong' in grade([dict(predictions[0],actions=[])] )['groups']['G01']['outcomes'],'empty actions')
    try: grade(predictions[:1]*2)
    except ValueError:pass
    else:raise ValueError('duplicate accepted')
    if (ROOT/'results/sessions.json').exists():
        results=indexed(json.loads((ROOT/'results/sessions.json').read_text()))
        check(results.keys()==scripts.keys() and all(results[k]['check']==scripts[k]['trigger'] and
              results[k]['outcome']=='ok' for k in results),'replay evidence mismatch')
        vad=json.loads((ROOT/'results/vad.json').read_text())
        check(set(vad)=={Path(p).name for p in expected_wav},'VAD missing rows')
        aud=json.loads((ROOT/'audio.json').read_text())
        check({name for name,n in vad.items() if n==0}=={Path(aud[k]).name for k in ['silence','burst']},'onset controls')
        print('VAD segments',dict(Counter(vad.values())))
    print('OK',sum(counts.values()),'scored,',len(s)-sum(counts.values()),'warmups,',len(counts),'groups,',
          len(predictions),'action,',len(scripts),'session,',len(expected_png),'PNG,',len(expected_wav),'WAV')
if __name__=='__main__':main()
