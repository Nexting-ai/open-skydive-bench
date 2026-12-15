"""Re-score paired observations with the same judge. Do not trust saved summary fields."""
import argparse
from collections import Counter
import json
from pathlib import Path
import arena
import suite as s


def load(root):
    meta=json.loads((root/'run.json').read_text())
    raw=(root/'judge.json').read_bytes()
    s.check(s.digest(raw)==meta['plan_sha256'],'plan digest mismatch')
    plan=json.loads(raw)
    jobs=s.schedule(plan['seed'])
    s.check(jobs==plan['jobs'],'plan or media changed')
    expected=arena.subset(jobs,meta['selection'])
    s.check(meta['selected']==[j['id'] for j in expected],'selection changed')
    rows=[json.loads(l) for l in (root/'rows.jsonl').read_text().splitlines()]
    s.check([r['id'] for r in rows]==meta['selected'],'missing, reordered or extra observations')
    s.check(meta['scorer']==s.digest(Path(s.__file__).read_bytes()),'scorer changed')
    s.check(meta['protocol']==arena.PROTOCOL and meta['evidence']=='headless-stdio','unknown channel')
    return meta,expected,s.summarize(expected,rows,root)


def paired(jobs,left,right):
    counts=Counter()
    deltas={}
    for j in jobs:
        a,b=[report['details'][j['id']] for report in (left,right)]
        counts['both' if a['ok'] and b['ok'] else 'A' if a['ok'] else 'B' if b['ok'] else 'neither']+=1
        if not (a['ok'] and b['ok']):
            continue
        keys={'grid':['hits'],'voice':['first_ms','new_ms'],'work':['duration_ms']}[j['track']]
        for k in keys:
            if a.get(k) is not None and b.get(k) is not None:
                deltas.setdefault(k,[]).append(b[k]-a[k])
    return dict(outcomes={k:counts[k] for k in ['both','A','B','neither']},
                B_minus_A={k:s.stats(xs) for k,xs in deltas.items()})


def compare(a,b):
    ma,jobs,left=load(a)
    mb,_,right=load(b)
    for k in ('protocol','runner','scorer','evidence','plan_sha256','selection','selected'):
        s.check(ma[k]==mb[k],'different '+k)
    s.check(a.resolve()!=b.resolve() and ma['configuration']!=mb['configuration'],'need distinct configurations')
    result={'plan':ma['plan_sha256'],'selection':ma['selection'],'A':ma['configuration'],
            'B':mb['configuration'],'tracks':{}}
    for track in ('grid','voice','work'):
        selected=[j for j in jobs if j['track']==track]
        if selected:
            result['tracks'][track]=dict(A=left['summary'][track],B=right['summary'][track],
                                          **paired(selected,left,right))
    return result


def markdown(report):
    def cell(v):
        return str(v).replace('|','/').replace('\n',' ').replace('<','&lt;')
    lines=['# 两组执行记录的配对复核','',
           '这份报告来自无界面的测试目标。计时包含进程间传输，不含 Mac 桌面、麦克风和系统输入。','',
           'A 为 '+cell(report['A'])+'，B 为 '+cell(report['B'])+'。选题范围为 '+cell(report['selection'])+'。','',
           '| 任务 | 选中题数 | A 通过 | B 通过 | 都通过 | 仅 A | 仅 B | 都未过 |',
           '|---|---:|---:|---:|---:|---:|---:|---:|']
    titles={'grid':'蓝块','voice':'语音','work':'文件'}
    detail=[]
    def table(*xs):
        return '| '+' | '.join(map(cell,xs))+' |'
    for key,d in report['tracks'].items():
        a,b=d['A'],d['B']
        lines.append(table(titles[key],a['planned'],a['passed'],b['passed'],*d['outcomes'].values()))
        detail.append(table(titles[key]+' · 中断或缺测',a['incomplete'],b['incomplete']))
        detail.append(table(titles[key]+' · 记录到的越界数',a['violations'],b['violations']))
        if key=='grid':
            detail.append(table('命中 / 错点',*[f"{x['hits']} / {x['misses']}" for x in (a,b)]))
            detail.append(table('命中耗时 P50 / P95（ms）',*[str(x['hit_ms'].get('p50','—'))+' / '+str(x['hit_ms'].get('p95') or '—') for x in (a,b)]))
        if key=='voice':
            detail.append(table('改口后多点次数 / 有效改口轮数',
                                *[f"{x['extra_clicks']} / {x['measured_redirects']}" for x in (a,b)]))
            for field,title in [('first_ms','成功轮首句末到点击'),('new_ms','成功轮新句末到红色')]:
                detail.append(table(title+' P50（ms）',*[x[field].get('p50','—') for x in (a,b)]))
        if key=='work':
            detail.append(table('120 秒内正确交付',a['within_120s'],b['within_120s']))
        for group in a['groups']:
            detail.append(table(group,*[str(x['groups'][group]['passed'])+'/'+str(x['groups'][group]['planned']) for x in (a,b)]))
    lines+=['','| 核对项 | A | B |','|---|---:|---:|',*detail,'',
            '未选中的题没有参加配对。— 表示缺少有效样本。逐题记录保留在各自的 rows.jsonl 中。',
            '', '计划 SHA-256 `'+report['plan']+'`']
    return '\n'.join(lines)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('A',type=Path)
    cli.add_argument('B',type=Path)
    cli.add_argument('--json',action='store_true')
    args=cli.parse_args()
    result=compare(args.A,args.B)
    print(s.encode(result) if args.json else markdown(result))
