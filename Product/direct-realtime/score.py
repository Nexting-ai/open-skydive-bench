"""Offline scoring for a single closed-loop run. Times are monotonic milliseconds."""
import argparse
import json
import math
from pathlib import Path
from statistics import median

MINUTE = 60_000
ARROWS = ('left', 'right', 'up', 'down')
STAGES = ('target', 'request', 'decision', 'hit')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def stats(values):
    values = sorted(values)
    n = len(values)
    if not n:
        return dict(n=0, within_170_ms=0, over_170_ms=0, over_1000_ms=0)
    return dict(n=n, min=values[0], median=median(values), p95=values[math.ceil(n*.95)-1],
                max=values[-1], within_170_ms=sum(v <= 170 for v in values),
                over_170_ms=sum(v > 170 for v in values), over_1000_ms=sum(v > 1000 for v in values))


def unique_fields(fields):
    obj = dict(fields)
    require(len(obj) == len(fields), 'duplicate JSON field')
    return obj


def score(path, window_ms=MINUTE):
    out = dict(ok=False, completed_minute=False, provider_minute=False, window_ms=window_ms)
    hits, latencies, decisions, dispatches = [], [], [], []
    previous_key = None
    pending = {}
    previous, ended = 0, False
    line_no = 0
    try:
        require(type(window_ms) is int and 0 < window_ms <= MINUTE, 'invalid window')
        with Path(path).open(encoding='utf-8') as stream:
            for line_no, line in enumerate(stream, 1):
                row = json.loads(line, object_pairs_hook=unique_fields)
                require(isinstance(row, dict) and not ended, 'invalid event or data after end')
                event, at = row.get('event'), row.get('at')
                require(type(at) in (int, float) and previous <= at <= 1e12, 'invalid clock')
                previous = at
                require(not row.get('error') and not row.get('failed') and row.get('ok', True) is True,
                        'reported failure')
                if line_no == 1:
                    require(event == 'start' and at == 0, 'missing start at zero')
                    require(row.get('source') in ('loopback', 'provider'), 'invalid source')
                    require(isinstance(row.get('model'), str) and row['model'].strip(), 'missing model')
                    out.update(source=row['source'], model=row['model'])
                    continue
                if event == 'end':
                    require(hits and at >= hits[0]+window_ms, 'missing first hit or short run')
                    ended = True
                    continue
                require(not hits or at < hits[0]+window_ms, 'event outside window')
                require(event == STAGES[len(pending)], 'missing, unexpected or repeated event')
                i = len(hits)+1
                require(type(row.get('id')) is int and row['id'] == i, 'incorrect target id')
                if event == 'target':
                    expected = row.get('expected')
                    require(expected in ARROWS and expected != previous_key, 'invalid or repeated target')
                    previous_key = expected
                if event in ('decision', 'hit'):
                    require(row.get('key') == expected, 'wrong direction')
                pending[event] = at
                if event == 'decision':
                    decisions.append(at-pending['request'])
                if event == 'hit':
                    require(not hits or at > hits[-1], 'duplicate hit time')
                    dispatches.append(at-pending['decision'])
                    hits.append(at)
                    latencies.append(at-pending['target'])
                    pending.clear()
        require(ended, 'missing end')
    except (ValueError, RecursionError, OSError) as error:
        out.update(error=str(error) if isinstance(error, ValueError) else 'unreadable trace',
                   line=line_no, hits_before_error=len(hits))
        return out

    # Compare adjacent hits, not request/decision timestamps. The sixes are
    # reporting bins only. The driver makes a new decision for every target.
    gaps = [b-a for a, b in zip(hits, hits[1:])]
    boundaries = [dict(after_hit=i, next_hit=i+1, gap_ms=g)
                  for i, g in enumerate(gaps, 1) if i % 6 == 0]
    deadline = hits[0]+window_ms
    unfinished = None
    if pending:
        unfinished = dict(id=len(hits)+1, waiting_for=STAGES[len(pending)],
                          elapsed_ms=deadline-pending['target'])
    out.update(ok=True, completed_minute=window_ms == MINUTE,
               provider_minute=window_ms == MINUTE and out['source'] == 'provider',
               hits=len(hits), targets=len(hits)+bool(pending), unfinished=unfinished,
               first_hit_ms=hits[0], first_target_to_hit_ms=latencies[0],
               target_to_hit_ms=stats(latencies), warm_target_to_hit_ms=stats(latencies[1:]),
               request_to_decision_ms=stats(decisions), decision_to_hit_ms=stats(dispatches),
               hit_interval_ms=stats(gaps),
               within_six_ms=stats([g for i, g in enumerate(gaps, 1) if i % 6]),
               between_six_ms=stats(gaps[5::6]), boundaries=boundaries,
               tail_idle_ms=deadline-hits[-1], observed_ms=previous-hits[0])
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--window-ms', type=int, default=MINUTE, help='use a shorter diagnostic window')
    args = parser.parse_args()
    report = score(args.trace, args.window_ms)
    print(json.dumps(report, indent=2, allow_nan=False))
    raise SystemExit(0 if report['ok'] else 1)
