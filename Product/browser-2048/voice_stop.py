"""Offline re-score of the five fixed-plan voice-stop trials, without client accounts."""
import argparse
import json
from pathlib import Path
from statistics import median

from score import STOP_PLAN, Invalid, board, cadence, effective, elapsed, read, require, rounded


def measure(voice, bridge, out):
    by_name = {v['event']: v for v in voice}
    require(len(by_name) == len(voice), 'duplicate voice event')
    names = [v['event'] for v in voice]
    required = ['silenceEnd', 'audioStart', 'firstPacket', 'activity', 'interruptReturned', 'complete']
    require([e for e in names if e not in ('audioEnd', 'recognizedStop', 'otherFinal')] == required
            and names[-1] == 'complete', 'missing or out-of-order speech evidence')
    start, packet, detected, returned = [by_name[k] for k in required[1:5]]
    recognized = by_name.get('recognizedStop')
    dispatch = [row for row in bridge if row['event'] == 'dispatch']
    keys = [row for row in bridge if row['event'] == 'keydown']
    out.update(dispatched=len(dispatch), trusted=sum(k.get('trusted') is True for k in keys),
               dispatches_after_onset=sum(d['at'] >= start['at'] for d in dispatch),
               dispatches_after_activity=sum(d['at'] >= detected['at'] for d in dispatch),
               replies_after_onset=sum(k['at'] >= start['at'] for k in keys),
               replies_after_activity=sum(k['at'] >= detected['at'] for k in keys),
               recognized_stop=recognized is not None)
    require(not out['dispatches_after_activity'], 'dispatch after activity')
    n = len(dispatch)
    require(2 <= n < 6 and out['trusted'] == n, 'missing, untrusted or uninterrupted input')
    expected = ['loaded', 'observation', 'plan'] + ['dispatch','keydown']*n + ['cancelled','observation']
    require([r['event'] for r in bridge] == expected, 'invalid cancellation trace')
    plan, cancelled = bridge[2], bridge[-2]
    require(plan.get('keys') == STOP_PLAN and
            [d.get('key') for d in dispatch] == STOP_PLAN[:n] == [k.get('key') for k in keys],
            'different navigation plan')
    require(bridge[1]['at'] <= by_name['silenceEnd']['at'] <= plan['at']
            and dispatch[1]['at'] < start['at'] and out['dispatches_after_onset'] == n - 2
            and returned['at'] <= cancelled['at'] <= bridge[-1]['at'] <= voice[-1]['at'],
            'invalid onset or cancellation time')
    require(elapsed(bridge[1], by_name['silenceEnd']) >= 980 and elapsed(dispatch[1], start) <= 40
            and 0 < elapsed(start, packet) <= 40 and elapsed(start, detected) >= 40,
            'audio packet timing outside replay tolerance')
    require(not recognized or detected['at'] <= recognized['at'] <= voice[-1]['at'],
            'invalid recognition time')
    if 'audioEnd' in by_name:
        require(packet['at'] < by_name['audioEnd']['at'] < voice[-1]['at'], 'invalid audio end')
    else:
        require(recognized is not None, 'incomplete audio replay')
    cadence(dispatch, keys)
    before = board(bridge[0])
    require(before == board(bridge[1]) and before[1] == 0 and before[0].count(0) == 14
            and max(before[0]) <= 4, 'invalid opening')
    effective(before, board(bridge[-1]), n)
    out.update(second_dispatch_to_onset_ms=elapsed(dispatch[1], start),
               onset_to_first_packet_ms=elapsed(start, packet),
               onset_to_activity_ms=elapsed(start, detected),
               activity_to_interrupt_return_ms=elapsed(detected, returned),
               activity_to_cancelled_ms=elapsed(detected, cancelled),
               onset_to_cancelled_ms=elapsed(start, cancelled),
               onset_to_recognized_stop_ms=elapsed(start, recognized) if recognized else None)


def trial(path):
    out = {'ok': False}
    try:
        require(path.is_dir() and not path.is_symlink(), 'missing trial')
        measure(read(path/'voice.jsonl'), read(path/'bridge.jsonl'), out)
        out['ok'] = True
    except Invalid as error:
        out['error'] = str(error)
    except (OSError, ValueError, RecursionError):
        out['error'] = 'unreadable or malformed trace'
    return out


def report(root):
    names = [f'voice-stop{i:02d}' for i in range(1, 6)]
    trials = {name: trial(root/name) for name in names}
    good = [t for t in trials.values() if t['ok']]
    totals = {'planned': len(names), 'passed': len(good), 'failed': len(names)-len(good)}
    for field in ('onset_to_activity_ms', 'activity_to_cancelled_ms', 'onset_to_cancelled_ms',
                  'onset_to_recognized_stop_ms'):
        values = [t[field] for t in good if t[field] is not None]
        totals[field] = {'n': len(values), 'median': median(values), 'max': max(values)} if values else {'n': 0}
    for field in ('dispatches_after_onset', 'dispatches_after_activity'):
        observed = [t[field] for t in trials.values() if field in t]
        totals[field] = {'n': len(observed), 'sum': sum(observed)}
    return rounded({'summary': totals, 'trials': trials})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error('Expected a directory of voice-stop trials')
    print(json.dumps(report(args.root), indent=2, allow_nan=False))
