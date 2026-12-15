"""Export only relative timings and validated event codes for the latency report."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

from live_cases import CASES, HERE
from model_grid import cells, symbol_cells


def write(rows, header):
    writer = csv.writer(sys.stdout, lineterminator='\n')
    writer.writerow(header)
    writer.writerows(rows)


def voice(folder, samples):
    manifest = json.loads((HERE.parent/'Nexting-Voice/manifest.json').read_text())
    rows = []
    for mode, endpoint in [('stock',340), ('fast',120)]:
        for case in CASES:
            lines = (folder/mode/(case+'.log')).read_text().splitlines()
            if 'PASS' not in lines:
                raise ValueError(f'Incomplete pair: {mode} {case}')
            def events(key):
                return [float(line.split()[1]) for line in lines if line.startswith(key+' ')]
            start, = events('start')
            revision, = events('revision')
            blue, = events('blue')
            red, = events('red')
            activity, brake = events('activity')
            first, second = events('stable')
            if events('miss') or not start < activity < first < blue <= revision < brake < second < red:
                raise ValueError('Unexpected actions')
            def duration(color):
                key = case+'-'+color+'.pcm'
                pcm = (samples/key).read_bytes()
                if hashlib.sha256(pcm).hexdigest() != manifest[key]['sha256']:
                    raise ValueError(key)
                return len(pcm)/48000
            end = start+duration('blue')
            correction_end = revision+duration('red')
            row = (first-end,blue-first,blue-end,brake-revision,red-correction_end)
            rows.append([case,endpoint]+[round(n*1000,2) for n in row])
        print(mode, [statistics.median(col) for col in list(zip(*rows[-6:]))[2:]], file=sys.stderr)
    write(rows,['sample','endpoint_ms','stable_ms','execution_ms','blue_ms','voice_activity_ms','red_ms'])


def grid(log):
    lines = log.read_text().splitlines()
    if lines[-1] != 'PASS':
        raise ValueError('Incomplete grid')
    rows = []
    prev = 0
    for line in lines:
        if not line.startswith('target '):
            continue
        _, cell, start, end, burst = line.split()
        start, end = float(start), float(end)
        if start != prev or not start < end <= 60000 or not 0 <= int(cell) < 256:
            raise ValueError('Inconsistent grid trace')
        rows.append([int(cell),round(start,3),round(end,3),round(end-start,3),int(burst)])
        prev = end
    with (HERE.parent/'BlueGrid-Comparison/nexting-60s.csv').open() as f:
        reference = [int(r['cell_0_based']) for r in csv.DictReader(f)]
    if [r[0] for r in rows[3:]] != reference[:len(rows)-3] or len(rows) < 4:
        raise ValueError('Wrong sequence')
    print(len(rows),statistics.mean(r[3] for r in rows),statistics.median(r[3] for r in rows),file=sys.stderr)
    write(rows,['cell_0_based','generated_ms','hit_ms','elapsed_ms','burst_start'])


def redirect(run):
    if not (run/'redirect').is_file() or list(map(int, (run/'sequence').read_text().split())) != symbol_cells():
        raise ValueError('Wrong redirect fixture')
    events = [r.split() for r in (run/'events').read_text().splitlines()]
    prompt, = [float(t) for k,t in events if k == 'prompt']
    first, second = [float(t) for k,t in events if k == 'attached']
    sent, = [float(t) for k,t in events if k == 'steer']
    done, = [float(t) for k,t in events if k == 'done']
    accepted = sum(k == 'steerAccepted' for k,t in events)
    if not prompt <= first < second <= sent <= done or accepted > 1:
        raise ValueError('Bad update order')
    trace = [(k,float(t)) for k,t in (r.split() for r in (run/'actions').read_text().splitlines())]
    hits = [t for k,t in trace if k == 'plus' and sent <= t <= done]
    calls = [t for k,t in trace if k == 'opensky_act']
    passed = accepted and len(hits) == len(calls) == 1 and sent <= calls[0] <= hits[0] and all(
        k in ('display','opensky_act','plus','opensky_stop') for k,t in trace)
    write([[int(passed),accepted,len(calls),round((sent-prompt)*1000,2),
            round((hits[0]-sent)*1000,2) if passed else '']],
          ['passed','steer_accepted','click_requests','update_ms','update_to_hit_ms'])


def plan(run, policy=False):
    marker = 'policy' if policy else 'plan'
    order = cells() if policy else symbol_cells()
    if not (run/marker).is_file() or list(map(int, (run/'sequence').read_text().split())) != order:
        raise ValueError('Wrong plan fixture')
    events = [r.split() for r in (run/'events').read_text().splitlines()]
    prompt, = [float(t) for k,t in events if k == 'prompt']
    attachment, = [float(t) for k,t in events if k == 'attached']
    done, = [float(t) for k,t in events if k == 'done']
    trace = [(k,float(t)) for k,t in (r.split() for r in (run/'actions').read_text().splitlines())]
    display, = [t for k,t in trace if k == 'display']
    calls = [t for k,t in trace if k == 'opensky_act']
    if not prompt <= display <= attachment <= done or len(calls) != 1 or not attachment <= calls[0] <= done:
        raise ValueError('Need exactly one plan after the first frame')
    rows = []
    previous = calls[0]
    allowed = {'correct','miss','rejected'}
    if policy:
        allowed.add('verified')
    for event,t in trace:
        if event in ('display','opensky_act','opensky_stop'):
            continue
        if event not in allowed or not previous <= t <= done:
            raise ValueError('Unexpected event in plan')
        rows.append([event,round(1000*(t-prompt),2),round(1000*(t-calls[0]),2),round(1000*(t-previous),2)])
        previous = t
    passed = [r[0] for r in rows] == ['correct'] * 3 + (['verified'] if policy else [])
    print('pass',passed,'request ms',round(1000*(calls[0]-prompt),2),file=sys.stderr)
    write(rows,['event','since_prompt_ms','since_plan_ms','step_ms'])


def model(run):
    if (run/'redirect').exists():
        raise ValueError('Use redirect events, not the 60 second grid score')
    if (run/'plan').exists() or (run/'policy').exists():
        raise ValueError('Use the plan scorer')
    symbols = (run/'symbols').exists()
    sequence = symbol_cells() if symbols else cells()
    target = 'plus' if symbols else 'blue'
    if list(map(int,(run/'sequence').read_text().split())) != sequence:
        raise ValueError('Grid sequence mismatch')
    events = dict(line.split() for line in (run/'events').read_text().splitlines() if len(line.split()) == 2)
    if not {'prompt', 'done'} <= events.keys():
        raise ValueError('Incomplete client trace')
    prompt, done = float(events['prompt']), float(events['done'])
    if not math.isfinite(prompt) or not math.isfinite(done) or done <= prompt:
        raise ValueError('Invalid prompt interval')
    rows = []
    epoch = previous = last_event = None
    index = 0
    for line in (run/'actions').read_text().splitlines():
        action, value = line.split()
        t = float(value)
        if not math.isfinite(t) or (last_event is not None and t < last_event):
            raise ValueError('Clock mismatch')
        last_event = t
        if action in ('blue', 'plus', 'red') and action != target:
            raise ValueError('Wrong target type')
        if action == 'display':
            if epoch is not None:
                raise ValueError('Duplicate start')
            epoch = previous = t
        if epoch is None:
            if action in (target, 'miss'):
                raise ValueError('Click before first image')
            continue
        if t-epoch > 60 or t > done:
            continue
        if action in (target,'miss','rejected'):
            rows.append([action,sequence[index],round(1000*(t-epoch),2),round(1000*(t-previous),2)])
            if action == target:
                previous = t
                index += 1
    if epoch is None or not prompt <= epoch <= done:
        raise ValueError('Missing or mistimed image')
    hits = [r for r in rows if r[0] == target]
    clicks = [r for r in rows if r[0] != 'rejected']
    print('prompt to first image',round(1000*(epoch-prompt),2),
          'hits',index,'clicks',len(clicks),'rejected',len(rows)-len(clicks),
          'first hit ms', hits[0][2] if hits else None,
          'mean ms', round(1000*(previous-epoch)/index,2) if index else None,
          'median ms', statistics.median(r[3] for r in hits) if hits else None,
          'deadline', 'deadline' in events,file=sys.stderr)
    write(rows,['event','cell_0_based','since_first_image_ms','since_target_ms'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('grid','voice','model','plan','policy','redirect'))
    parser.add_argument('source',type=Path)
    parser.add_argument('--samples',type=Path)
    args = parser.parse_args()
    if args.mode == 'voice':
        if args.samples is None:
            parser.error('Need --samples for voice')
        voice(args.source,args.samples)
    elif args.mode == 'redirect':
        redirect(args.source)
    elif args.mode in ('plan','policy'):
        plan(args.source, policy=args.mode == 'policy')
    elif args.mode == 'grid':
        grid(args.source)
    else:
        model(args.source)
