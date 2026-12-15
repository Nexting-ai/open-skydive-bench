"""Offline action accuracy. The event/timing scorecard remains separate."""
import argparse, json, math, struct
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def lines(name):
    return [json.loads(line) for line in (ROOT/name).read_text().splitlines()]


def indexed(rows):
    result = {}
    for row in rows:
        key = row["id"]
        if not isinstance(key, str) or key in result:
            raise ValueError("invalid or duplicate id: "+str(key))
        result[key] = row
    return result


def size(path):
    with (ROOT/path).open('rb') as f:
        return struct.unpack('>II',f.read(24)[16:])


def correct(turn, label, pred):
    if not isinstance(pred,dict) or pred.get('action') != label['action']:
        return False
    if label['action'] == 'click':
        if set(pred) != {'action','x','y'}:
            return False
        xy = pred['x'],pred['y']
        if not all(type(v) in [int,float] and 0 <= v <= 1 and math.isfinite(v) for v in xy):
            return False
        x,y = [min(int(v*n),n-1) for v,n in zip(xy,size(turn['screen']))]
        l,t,r,b = label['box']
        return l <= x < r and t <= y < b
    if label['action'] == 'done':
        text = pred.get('text')
        return set(pred) == {'action','text'} and isinstance(text,str) and bool(text.strip()) and len(text)<=400
    return pred == label


def grade(rows,groups=None):
    schedule = [r for r in lines('schedule.jsonl') if r['track']=='action' and not r['warmup']]
    available={r['group'] for r in schedule}
    if groups and not set(groups)<=available:
        raise ValueError('unknown group, use '+','.join(sorted(available)))
    trials={r['id']:r for r in schedule if not groups or r['group'] in groups}
    examples=indexed(lines('inputs.jsonl'))
    targets=indexed(lines('answers.jsonl'))
    predictions=indexed(rows)
    if predictions.keys()-trials.keys():
        raise ValueError('unplanned ID (warmup, wrong track or wrong group)')
    scores=defaultdict(Counter)
    passed=defaultdict(set)
    for key,trial in trials.items():
        group=trial['group']
        pred=predictions.get(key)
        if pred is None:
            status='missing'
        elif 'failure' in pred:
            status=pred['failure']
            if 'actions' in pred or status not in ['timeout','aborted','refused','error']:
                raise ValueError('ambiguous outcome '+key)
        else:
            answers=targets[key]['expected']
            actions=pred['actions']
            ok=(isinstance(actions,list) and len(actions)==len(answers)
                and all(correct(t,a,p) for t,a,p in zip(examples[key]['turns'],answers,actions)))
            status='ok' if ok else 'wrong'
            if ok:passed[group].add(trial['attempt'])
        scores[group][status]+=1
    def summarize(c):
        return dict(planned=sum(c.values()),outcomes=dict(c),accuracy_pct=round(100*c['ok']/sum(c.values()),2))
    pairs={}
    for a,b in [('X01-clean','X01-noise'),('X02-clean','X02-noise'),('X02-clean','X04-clean'),
                ('X01-clean','X03-clean'),('X05','X06')]:
        if a in scores and b in scores:
            pairs[a+' & '+b]=dict(both_correct=len(passed[a]&passed[b]),planned_pairs=sum(scores[a].values()))
    return {'groups':{k:summarize(v) for k,v in scores.items()},'paired':pairs,
            'complete':all(not c['missing'] for c in scores.values())}


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('predictions',type=Path)
    cli.add_argument('--group',action='append')
    args=cli.parse_args()
    try:
        report=grade(map(json.loads,args.predictions.read_text().splitlines()),args.group)
    except (OSError,KeyError,TypeError,ValueError) as exc:
        cli.error(str(exc))
    print(json.dumps(report,indent=2,ensure_ascii=False))
    if not report['complete']:raise SystemExit(1)
