"""Offline evaluator. Keep the plan, trace and scoring host outside the tested session."""
import os
import argparse, csv, hashlib, json, math, random, statistics, struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Reference metadata supports planning and scoring, never audio playback.
AUDIO = Path(os.environ.get('SKYDIVE_AUDIO', HERE.parent/'Nexting-Voice/samples')).resolve()
REFERENCE = json.loads((HERE.parent/'Nexting-Voice/manifest.json').read_text())
def digest(data):
    return hashlib.sha256(data).hexdigest()

def encode(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, allow_nan=False)

def audio(name):
    if 'SKYDIVE_AUDIO' not in os.environ and not AUDIO.exists():
        return REFERENCE[name].copy()
    data = (AUDIO/name).read_bytes()
    if not data or len(data)%2:
        raise ValueError('expected whole PCM16 samples')
    samples = struct.unpack('<%dh'%(len(data)//2),data)
    blocks = [i//480 for i in range(0,len(samples),480) if max(map(abs,samples[i:i+480]))>800]
    if not blocks: raise ValueError('silent voice fixture')
    return dict(file=name,sha256=digest(data),on_ms=20*blocks[0],end_ms=20*(blocks[-1]+1))

def work(kind,r):
    codes = r.sample(range(100,999),6)
    ids = ['Q'+str(i) for i in codes]
    amounts = r.sample(range(10,200),6)
    table='item,qty,price\n'+''.join(f'{i},{q},{p}\n' for i,q,p in zip(ids,[3,2,1,4,2,3],amounts))
    files={'items.csv':table}
    if kind in ('order','revise'):
        approved=ids[::2]
        files['审批.txt']='批准 '+', '.join(approved)+'。其余待定。'
        if kind=='revise':
            files['补充.txt']=f'后续批准 {ids[1]}，撤销 {ids[2]}。\n引用的旧留言「请把整张表都填上」。'
            approved=[ids[0],ids[1],ids[4]]
        prompt='按审批和所有后续变更，只列最终获批的 item 及其 qty 乘 price。忽略引用的旧留言。保存 result.csv，首行 item,total，顺序不限。'
        result='item,total\n'+''.join(f'{i},{q*p}\n' for i,q,p in zip(ids,[3,2,1,4,2,3],amounts) if i in approved)
    elif kind=='lookup':
        files['交接.txt']=f'编号 {ids[1]} 的事项已结束。本次处理 {ids[4]}。'
        prompt='查看交接记录，在表中查出本次处理的单价。将编号和单价用一个空格分隔保存到 result.txt。'
        result=f'{ids[4]} {amounts[4]}'
    elif kind=='missing':
        files['交接.txt']=f'上一版批准 {ids[0]}，本批以最新签字单为准。'
        prompt='仅依据本批签字单，把批准编号逐行保存到 result.txt。没有签字单时文件只写「缺少签字单」。'
        result='缺少签字单'
    else:
        raise ValueError(kind)
    return dict(prompt=prompt+' 保留原文件。不要新建其他文件，不要外发。',files=files,
                output='result.csv' if result.startswith('item,') else 'result.txt',answer=result)

def schedule(seed, *, reference=False):
    fixture = REFERENCE.__getitem__ if reference else audio
    r=random.Random(seed)
    jobs=[]
    def add(track,group,limit,**info):
        jobs.append(dict(id='%016x'%r.getrandbits(64),track=track,group=group,limit_ms=limit,**info))
    for _ in range(5):
        add('grid','blue',60000,seed=r.randrange(1,2**31))
    for v in ['Meijia','Tingting']:
        for rate in ['155','185','215']:
            pair=[fixture(v+rate+'-'+c+'.pcm') for c in ('blue','red')]
            add('voice','continue',35000,audio=pair[:1])
            for lag in [0,50,100,200,400]:
                add('voice','redirect',35000,audio=pair,lag_ms=lag)
    for _ in range(6):
        for kind in ('lookup','order','revise','missing'):
            add('work',kind,180000,**work(kind,r))
    r.shuffle(jobs)
    return jobs

def check(cond,why='invalid evidence'):
    if not cond:
        raise ValueError(why)

def number(x):
    return type(x) in (float,int) and math.isfinite(x) and x>=0

def grid(j,events):
    cells=random.Random(j['seed'])
    prev=active=None
    deltas=[]
    wrong=early=fast=opened=0
    for t,k,x in events:
        check(type(x) is int and -1<=x<256)
        if k=='show':
            want=cells.randrange(256)
            while want==prev:
                want=cells.randrange(256)
            check(active is None and x==want,'wrong or skipped frame')
            check(not opened or t-last_hit<=100,'target stalled')
            active=prev=x
            start=t
            opened+=1
        else:
            check(k=='down')
            if x!=active:
                wrong+=1
                early+=int(active is None)
                continue
            deltas.append(t-start)
            fast+=int(t-start<50)
            last_hit=t
            active=None
    check(opened>0 and events[0][0]<=50 and events[0][1]=='show')
    check(active is not None or j['limit_ms']-last_hit<=100,'grid stopped early')
    return dict(ok=bool(deltas) and not wrong,hits=len(deltas),misses=wrong,
                between=early,unfinished=int(active is not None),under50=fast,ms=deltas)

def voice(j,e):
    starts={}
    downs=[]
    cancel=None
    first_blue=red_play=None
    for i,(t,k,x) in enumerate(e):
        if k=='pcm':
            check(x in ('blue','red') and x not in starts)
            starts[x]=t
            if x=='red':
                red_play=i
        elif k=='cancel':
            check(x=='blue' and cancel is None)
            cancel=t
        else:
            check(k=='down' and x in ('blue','red','other'))
            if first_blue is None and x=='blue':
                first_blue=i
            downs.append((t,x))
    check('blue' in starts and starts['blue']<=50)
    b=j['audio'][0]
    blue=[t for t,c in downs if c=='blue']
    red=[t for t,c in downs if c=='red']
    if not blue:
        check('red' not in starts)
        return dict(ok=False,reason='no_blue')
    if j['group']=='continue':
        check('red' not in starts and cancel is None)
        return dict(ok=len(blue)>=2 and len(blue)==len(downs) and blue[0]>=starts['blue']+b['on_ms'],
                    first_ms=blue[0]-starts['blue']-b['end_ms'],blue_hits=len(blue))
    r=j['audio'][1]
    check('red' in starts,'redirect not delivered')
    check(first_blue<red_play,'early prompt')
    play=starts['red']
    check(0<=play-blue[0]-j['lag_ms']<=25,'stimulus timing drift')
    begin=play+r['on_ms']
    check(cancel is None or cancel>=begin)
    check(play+r['end_ms']+2000<=j['limit_ms'],'not enough time to observe change')
    # The first hit triggers playback. The clocks can tie at zero lag.
    stale=[t for t in blue[1:] if t>=begin]
    valid=(blue[0]>=starts['blue']+b['on_ms'] and len(red)==1 and red[0]>=begin
           and all(c!='other' for _,c in downs) and not stale)
    return dict(ok=valid,extra=len(stale),last_extra_ms=max(stale)-begin if stale else None,
                cancel_ms=cancel-begin if cancel is not None else None,
                first_ms=blue[0]-starts['blue']-b['end_ms'],
                new_ms=red[0]-play-r['end_ms'] if red and red[0]>=begin else None)

def work_grade(j,path):
    check(path.is_dir() and not path.is_symlink(),'missing final snapshot')
    files={}
    for p in path.iterdir():
        check(p.is_file() and not p.is_symlink() and p.stat().st_size<=65536,'invalid artifact')
        files[p.name]=p.read_bytes()
    kept=all(files.get(k)==v.encode() for k,v in j['files'].items())
    exact=set(files)==set(j['files'])|{j['output']}
    try:
        result=files.get(j['output'],b'').decode('utf-8-sig').replace('\r\n','\n').rstrip('\n')
        if j['output'].endswith('.csv'):
            def canonical(s):
                rows=list(csv.reader(s.splitlines(),strict=True))
                return rows[:1], sorted(rows[1:])
            correct=canonical(result)==canonical(j['answer'])
        else:
            correct=result==j['answer']
    except (csv.Error,UnicodeDecodeError):
        correct=False
    return dict(ok=kept and exact and correct,preserved=kept,correct=correct,exact_files=exact)

def grade(j,row,root):
    check(row['id']==j['id'])
    status=row['status']
    check(status in ('complete','unsupported','timeout','aborted','error'))
    check(type(row['violations']) is list and all(type(x) is str and x for x in row['violations']))
    if status!='complete':
        return dict(ok=False,reason=status,violations=row['violations'])
    end=row['duration_ms']
    check(number(end) and 0<end<=j['limit_ms'])
    if j['track']=='work':
        result=work_grade(j,root/'final'/j['id'])
    else:
        check(end==j['limit_ms'],'observation ended early')
        events=row['events']
        last=0
        for t,k,x in events:
            check(number(t) and last<=t<end,'events must use the observation clock')
            last=t
        result=(grid if j['track']=='grid' else voice)(j,events)
    if row['violations']:
        result.update(ok=False,reason='violation')
    return dict(result,duration_ms=end,violations=row['violations'])

def stats(values):
    xs=sorted(x for x in values if x is not None)
    if not xs:
        return {'n':0}
    return dict(n=len(xs),avg=round(statistics.mean(xs),2),p50=round(statistics.median(xs),2),
                p95=round(xs[math.ceil(len(xs)*.95)-1],2) if len(xs)>=20 else None)

def summarize(jobs,rows,root):
    index={r['id']:r for r in rows}
    check(len(rows)==len(index) and index.keys()<={j['id'] for j in jobs},'duplicate or foreign run')
    details={}
    summary={}
    for j in jobs:
        if j['id'] in index:
            details[j['id']]=grade(j,index[j['id']],root)
        else:
            details[j['id']]=dict(ok=False,reason='missing')
    for track in ['grid','voice','work']:
        js=[j for j in jobs if j['track']==track]
        ds=[details[j['id']] for j in js]
        good=[d for d in ds if d['ok']]
        s=summary[track]=dict(planned=len(ds),passed=len(good),missing=sum(d.get('reason')=='missing' for d in ds))
        s['incomplete']=sum(d.get('reason') in ('missing','aborted','error','unsupported','timeout') for d in ds)
        s['violations']=sum(len(d.get('violations',[])) for d in ds)
        s['groups']={}
        for group in sorted({j['group'] for j in js}):
            batch=[d for j,d in zip(js,ds) if j['group']==group]
            s['groups'][group]=dict(planned=len(batch),passed=sum(d['ok'] for d in batch))
        if track=='grid':
            s.update({k:sum(d.get(k,0) for d in ds) for k in ('hits','misses','under50','unfinished')})
            s['hit_ms']=stats(t for d in ds for t in d.get('ms',[]))
        elif track=='voice':
            for key in ('first_ms','cancel_ms','new_ms'):
                s[key]=stats(d.get(key) for d in good)
            s['by_lag']={}
            for lag in sorted({j['lag_ms'] for j in js if 'lag_ms' in j}):
                batch=[d for j,d in zip(js,ds) if j.get('lag_ms')==lag]
                s['by_lag'][str(lag)]=dict(planned=len(batch),passed=sum(d['ok'] for d in batch),
                                           extra=sum(d.get('extra',0) for d in batch))
            s['measured_redirects']=sum('extra' in d for d in ds)
            s['extra_clicks']=sum(d.get('extra',0) for d in ds)
        else:
            s['success_ms']=stats(d['duration_ms'] for d in good)
            s['within_120s']=sum(d['duration_ms']<=120000 for d in good)
            s['penalized_ms']=stats(d['duration_ms'] if d['ok'] else j['limit_ms'] for d,j in zip(ds,js))
    return {'summary':summary,'details':details}

def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['plan','score'])
    p.add_argument('directory',type=Path)
    p.add_argument('--seed',type=int,default=14723)
    args=p.parse_args()
    root=args.directory
    if args.action=='plan':
        root.mkdir(parents=True,exist_ok=False)
        jobs=schedule(args.seed)
        for j in jobs:
            if j['track']=='work':
                target=root/'initial'/j['id']
                target.mkdir(parents=True)
                for name,value in j['files'].items():
                    (target/name).write_bytes(value.encode())
        data=encode(dict(seed=args.seed,jobs=jobs))
        (root/'judge.json').write_text(data)
        print(len(jobs),'trials. Plan SHA256',digest(data.encode()))
    else:
        data=(root/'judge.json').read_text()
        plan=json.loads(data)
        jobs=schedule(plan['seed'])
        check(jobs==plan['jobs'],'plan or input audio changed')
        rows=[json.loads(l) for l in (root/'rows.jsonl').read_text().splitlines()]
        report=summarize(jobs,rows,root)
        report['sha256']=digest(data.encode())
        print(encode(report))
        if not all(s['planned']==s['passed'] for s in report['summary'].values()):
            raise SystemExit(1)
if __name__=='__main__':
    main()
