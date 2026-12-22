"""Recompute per-hit and per-sequence statistics without launching clients."""
import argparse
from collections import Counter
import csv
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import strategy_trials

CLIENTS = ('claude', 'codex')
COLUMNS = ['trial', 'status', 'turn', 'target', 'route', 'prefetch_from_end_ms',
           'frame_wait_ms', 'overlap_before_final_ms', 'frame_remaining_at_final_ms',
           'audio_end_to_transcript_ms', 'pipe_to_tool_ms', 'audio_end_to_hit_ms',
           'within_170', 'input_end_to_completion_ms']


def plan(count):
    if type(count) is not int or count < 1:
        raise ValueError('Expected a positive number of planned runs per client')
    return [f'{client}-run{n:02d}' for client in CLIENTS for n in range(1, count + 1)]


def measure(data, durations):
    if (data['arm'] != 'prepared' or data['frame_ms'] != 60
            or data['between_ms'] != 800 or data['paced'] is not True):
        raise ValueError('Expected fixed 800 ms pacing and a 60 ms gate')
    rows = strategy_trials.score(data)
    if not all(re.fullmatch('[A-F0-9]{8}', item) for item in data['handles']['1']):
        raise ValueError('Expected fresh observation handles')
    # Shared judge verifies actual clicks, model decisions, directions, and
    # receipt order. Read unrounded clocks separately for the target cutoff.
    events = [line.split() for line in data['events'].splitlines() if line.strip()]
    issued = [float(r[1]) for r in events if r[0] == 'issued']

    def stamp(key):
        tick, = [float(r[1]) for r in events if r[0] == key]
        return tick

    for row in rows:
        n = row['turn']
        end, final = stamp(f'end{n}'), stamp(f'stable{n}')
        prior = stamp(('end0', 'done1', 'end2', 'end3')[n - 1])
        # One packet of scheduler jitter. A delayed advance must not turn
        # paced speech into one conversation per completed action.
        if not abs(end - prior - durations[n]) <= .020:
            raise ValueError('Unexpected audio cadence')
        opening, frame, grant = (stamp(f'{key}{n}') for key in ('opening', 'frame', 'granted'))
        prefetch = any(r[0] == f'prefetch{n}' for r in events)
        start = stamp(f'prefetch{n}') if prefetch else opening
        previous_done = stamp(f'done{n-1}') if n > 1 else stamp('end0')
        if (not previous_done <= start <= opening <= grant or not final <= opening
                or not start + .060 - 1e-6 <= frame <= grant or (prefetch and n == 1)):
            raise ValueError('Unsafe or incomplete frame gate')
        row['prefetch_from_end_ms'] = round((start - end)*1000, 3) if prefetch else None
        row['frame_wait_ms'] = round((frame - start)*1000, 3)
        row['overlap_before_final_ms'] = round(max(min(frame, final) - start, 0)*1000, 3)
        row['frame_remaining_at_final_ms'] = round(max(frame - final, 0)*1000, 3)
        if n > 1:
            milliseconds = (issued[n-2] - end)*1000
            row['audio_end_to_hit_ms'] = round(milliseconds, 6)
            row['within_170'] = int(milliseconds <= 170)
    return rows


def evaluate(archive):
    names = plan(archive['runs_per_client'])
    if set(names) != set(archive['trials']):
        raise ValueError('Missing or extra trial')
    seen = set()
    for name in names:
        record = archive['trials'][name]
        if 'setup_error' in record:
            yield dict(trial=name, status=record['setup_error'])
            continue
        data = record['data']
        if data['client'] != name.split('-')[0]:
            raise ValueError('Trial/client mismatch')
        try:
            rows = measure(data, archive['durations_s'])
            if record['checked'] != '111100':
                raise ValueError('Unexpected final board')
        except (IndexError, KeyError, TypeError, ValueError):
            if 'rejected ' in data['actions']:
                status = 'rejected_tool'
            elif 'ineligible ' in data['events']:
                status = 'ineligible_speech'
            elif 'FAIL' in data['events']:
                status = 'aborted'
            else:
                status = 'invalid_evidence'
            yield dict(trial=name, status=status)
            continue
        ids = set(data['handles']['1'])
        if seen.intersection(ids):
            raise ValueError('Repeated observation handles across independent trials')
        seen.update(ids)
        for row in rows:
            yield dict(trial=name, status='complete', **row)


def stats(rows, planned):
    times = sorted(r['audio_end_to_hit_ms'] for r in rows)
    result = dict(planned=planned, verified=len(times),
                  within_170=sum(r['within_170'] for r in rows),
                  prefetched=sum(r['prefetch_from_end_ms'] is not None for r in rows),
                  overlapped=sum(r['overlap_before_final_ms'] > 0 for r in rows))
    if times:
        result.update(median_ms=round(median(times), 3),
                      p95_ms=round(times[math.ceil(.95*len(times))-1], 3),
                      max_ms=round(times[-1], 3))
    return result


def summary(rows, runs):
    out = {}
    for client in CLIENTS:
        own = [r for r in rows if r['trial'].startswith(client + '-')]
        follow = [r for r in own if r.get('turn', 0) >= 2]
        fast = Counter(r['trial'] for r in follow if r['within_170'])
        out[client] = dict(
            planned_sequences=runs, verified_sequences=len(follow)//3,
            all_three_within_170=sum(n == 3 for n in fast.values()),
            failures=dict(Counter(r['status'] for r in own if r['status'] != 'complete')),
            followups=stats(follow, 3*runs),
            by_turn={str(n): stats([r for r in follow if r['turn'] == n], runs) for n in (2, 3, 4)})
    return out


def write_csv(rows, out):
    writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('observations', type=Path)
    parser.add_argument('--csv', action='store_true')
    args = parser.parse_args()
    archive = json.loads(args.observations.read_text())
    rows = list(evaluate(archive))
    if args.csv:
        write_csv(rows, sys.stdout)
    else:
        print(json.dumps(summary(rows, archive['runs_per_client']), indent=2))
