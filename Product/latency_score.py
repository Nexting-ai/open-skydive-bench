"""Export only relative timings and validated event codes for the latency report."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import statistics
import sys

from live_cases import CASES, HERE
from model_grid import cells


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


def model(run):
    sequence = cells()
    if list(map(int,(run/'sequence').read_text().split())) != sequence:
        raise ValueError('Grid sequence mismatch')
    events = dict(line.split() for line in (run/'events').read_text().splitlines() if len(line.split()) == 2)
    if 'done' not in events:
        raise ValueError('Incomplete client trace')
    rows = []
    epoch = previous = None
    index = 0
    for line in (run/'actions').read_text().splitlines():
        action, value = line.split()
        t = float(value)
        if action == 'display':
            if epoch is not None:
                raise ValueError('Duplicate start')
            epoch = previous = t
        if epoch is None or t-epoch > 60:
            continue
        if t < previous:
            raise ValueError('Clock mismatch')
        if action in ('blue','miss','rejected'):
            rows.append([action,sequence[index],round(1000*(t-epoch),2),round(1000*(t-previous),2)])
            if action == 'blue':
                previous = t
                index += 1
    if epoch is None:
        raise ValueError('No image')
    print('prompt to first image',round(1000*(epoch-float(events['prompt'])),2),
          'hits',index,'deadline', 'deadline' in events,file=sys.stderr)
    write(rows,['event','cell_0_based','since_first_image_ms','since_target_ms'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('grid','voice','model'))
    parser.add_argument('source',type=Path)
    parser.add_argument('--samples',type=Path)
    args = parser.parse_args()
    if args.mode == 'voice':
        if args.samples is None:
            parser.error('Need --samples for voice')
        voice(args.source,args.samples)
    elif args.mode == 'grid':
        grid(args.source)
    else:
        model(args.source)
