"""Independently replay the archived model outputs against Dataset-v1 labels."""
import csv
import importlib.util
import json
from collections import Counter
from pathlib import Path
import suite as s

ROOT=s.HERE.parent
spec=importlib.util.spec_from_file_location('v1grade',ROOT/'Dataset-v1/grade.py')
v1=importlib.util.module_from_spec(spec)
spec.loader.exec_module(v1)


def replay(data):
    tasks={j['id']:j for j in v1.lines('schedule.jsonl')
           if j['group'] in ('G01','V01') and j['attempt'] in range(1,31)}
    inputs=v1.indexed(v1.lines('inputs.jsonl'))
    labels=v1.indexed(v1.lines('answers.jsonl'))
    records={}
    for row in data:
        provider=row['provider']
        key=row['id']
        s.check(provider in ('cloud','local') and key in tasks)
        s.check((provider,key) not in records,'duplicate model record')
        job=tasks[key]
        s.check(job['group']==row['group'] and job['attempt']==int(row['attempt']))
        elapsed=float(row['combined_ms'])
        s.check(s.number(elapsed))
        if elapsed>job['timeout_s']*1000 or row['status']=='timeout':
            verdict='timeout'
        elif row['x'] or row['y']:
            action=dict(action='click',x=float(row['x']),y=float(row['y']))
            verdict='ok' if v1.correct(inputs[key]['turns'][0],labels[key]['expected'][0],action) else 'wrong'
        else:
            s.check(row['status'] in ('error','aborted','refused'),'missing coordinate')
            verdict=row['status']
        records[provider,key]=(verdict,elapsed)
    s.check(len(records)==2*len(tasks)==120,'incomplete historical pairs')
    output={}
    for group in ('G01','V01'):
        ids=[key for key,job in tasks.items() if job['group']==group]
        result=output[group]={'paired':len(ids)}
        for name in ('cloud','local'):
            predictions=[records[name,key] for key in ids]
            result[name]=dict(status=dict(Counter(r for r,t in predictions)),
                              success_ms=s.stats(t for r,t in predictions if r=='ok'))
        result['both_ok']=sum(all(records[name,key][0]=='ok' for name in ('cloud','local')) for key in ids)
    return output


if __name__=='__main__':
    with (ROOT/'BlueGrid-Comparison/model-actions.csv').open() as f:
        print(json.dumps(replay(csv.DictReader(f)),indent=2))
