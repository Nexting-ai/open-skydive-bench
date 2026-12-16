"""Score one four-utterance connection per JSONL file. Times are monotonic ms.

All four planned utterances count toward the rates, even if a run stops early.
Latency distributions use only correct, complete turns. Source is a trace label,
not an independent attestation that a particular provider ran.
"""
import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import re
from statistics import median

DIRECTIONS = ('left', 'right', 'up', 'down')
STAGES = ('speech', 'end_audio', 'request', 'decision', 'hit')
FIELDS = {
    'start': {'source', 'model'}, 'speech': {'id', 'expected'},
    'end_audio': {'id'}, 'request': {'id'}, 'decision': {'id', 'key'},
    'hit': {'id', 'key'}, 'error': {'reason'}, 'end': set(),
}
INTERVALS = (('end_audio', 'request'), ('request', 'decision'),
             ('decision', 'hit'), ('end_audio', 'hit'))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(fields):
    obj = dict(fields)
    require(len(obj) == len(fields), 'duplicate JSON field')
    return obj


def read_events(path):
    rows = []
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            require(len(rows) < 2 + 4 * len(STAGES), 'too many events')
            row = json.loads(line, object_pairs_hook=unique)
            require(isinstance(row, dict), 'invalid event')
            event, at = row.get('event'), row.get('at')
            require(isinstance(event, str) and event in FIELDS, 'unknown event')
            require(row.keys() == FIELDS[event] | {'at', 'event'}, 'unexpected fields')
            require(type(at) in (int, float) and (rows[-1]['at'] if rows else 0) <= at <= 1e12,
                    'invalid or non-monotonic clock')
            require(not rows or rows[-1]['event'] not in ('error', 'end'), 'data after terminal event')
            row['at'] = float(at)  # Treat a replay with 0.0 instead of 0 as the same trace.
            rows.append(row)
    require(rows and rows[0]['event'] == 'start' and rows[0]['at'] == 0, 'missing start at zero')
    source, model = rows[0]['source'], rows[0]['model']
    require(source in ('provider', 'loopback', 'local-asr', 'claude-asr', 'codex-asr'), 'unknown source')
    require(isinstance(model, str) and model.strip() and model.isprintable(), 'invalid model')
    return rows


def measure(rows, turns):
    """Preserve the valid prefix on a reported failure or truncated connection."""
    index, times, used = 0, {}, set()
    for row in rows[1:]:
        event, at = row['event'], row['at']
        if event == 'error':
            reason = row['reason']
            require(isinstance(reason, str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', reason),
                    'invalid error label')
            if index < 4 and turns[index]['outcome'] == 'missing':
                if reason in ('early_hit', 'early_request', 'wrong_decision', 'wrong_hit'):
                    turns[index]['outcome'] = reason
                else:
                    turns[index]['outcome'] = 'timeout' if 'timeout' in reason.lower() else 'error'
            return reason
        if event == 'end':
            return None if index == 4 else 'incomplete session'
        require(index < 4 and type(row.get('id')) is int and row['id'] == index+1,
                'missing or out-of-order turn')
        turn = turns[index]
        # A premature action can come before end_audio. Keep it as a failed
        # turn, never a negative latency or a particularly fast success.
        if event == 'hit' and 'speech' in times and 'end_audio' not in times:
            turn['outcome'] = 'early_hit'
            return 'hit before end of audio'
        premature = 'speech' in times and 'end_audio' not in times and event in ('request', 'decision')
        require(event == STAGES[len(times) + int(premature)], 'missing, duplicate or out-of-order event')
        if premature:
            turn['outcome'] = 'early_request'
        # Decimal subtraction avoids incorrectly rejecting e.g. 4180.1 - 4010.1.
        times[event] = Decimal(str(at))
        for left, right in INTERVALS:
            if event == right and left in times:
                turn[f'{left}_to_{right}_ms'] = float(times[right] - times[left])
        if event == 'speech':
            key = row['expected']
            require(key in DIRECTIONS and key not in used, 'invalid or repeated direction')
            turn['expected'] = key
            used.add(key)
        elif event == 'end_audio':
            require(times['end_audio'] > times['speech'], 'empty speech')
        elif event in ('decision', 'hit'):
            require(row['key'] in DIRECTIONS + ('miss',), 'invalid point')
            turn[event] = row['key']
            if row['key'] != turn['expected']:
                turn['outcome'] = 'wrong_' + event
            if event == 'hit':
                if turn['outcome'] == 'missing':
                    turn['outcome'] = 'correct'
                index += 1
                times = {}
    return 'missing terminal event'


def stats(values):
    values = sorted(values)
    n = len(values)
    if not n:
        return dict(n=0)
    return dict(n=n, min=values[0], median=median(values), p95=values[(95*n-1)//100], max=values[-1])


def summarize(turns):
    good = [t for t in turns if t['outcome'] == 'correct']
    fast = sum(t['end_audio_to_hit_ms'] <= 170 for t in good)
    out = dict(attempts=len(turns), hits=len(good), within_170_ms=fast,
               rate_170=fast/len(turns), outcomes=dict(Counter(t['outcome'] for t in turns)))
    for left, right in INTERVALS:
        key = f'{left}_to_{right}_ms'
        out[key] = stats(t[key] for t in good)
    return out


def score(paths):
    if isinstance(paths, (str, Path)):
        paths = [paths]
    runs, seen, identities = [], set(), set()
    for path in paths:
        turns = [dict(id=i, outcome='missing') for i in range(1, 5)]
        run = dict(ok=False, turns=turns)
        runs.append(run)
        try:
            rows = read_events(Path(path))
            identity = (rows[0]['source'], rows[0]['model'])
            identities.add(identity)
            run.update(source=identity[0], model=identity[1])
            fingerprint = json.dumps(rows, sort_keys=True)
            if fingerprint in seen:
                return dict(ok=False, error='repeated trace', trials=runs)
            seen.add(fingerprint)
            error = measure(rows, turns)
            if error:
                run['error'] = error
            run['ok'] = not error and all(t['outcome'] == 'correct' for t in turns)
        except (ValueError, OSError, RecursionError) as error:
            run['error'] = str(error) if isinstance(error, ValueError) else 'unreadable trace'
            run['turns'] = [dict(id=i, outcome='invalid_trace') for i in range(1, 5)]
    if not runs or len(identities) > 1:
        return dict(ok=False, error='expected one source and model', trials=runs)

    source, model = next(iter(identities), (None, None))
    by_turn = [dict(id=i+1, **summarize([r['turns'][i] for r in runs])) for i in range(4)]
    warm = summarize([t for r in runs for t in r['turns'][1:]])
    return dict(ok=all(r['ok'] for r in runs), source=source, model=model, sessions=len(runs),
                completed_sessions=sum(r['ok'] for r in runs), first=by_turn[0], by_turn=by_turn,
                warm=warm, trials=runs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('traces', type=Path, nargs='+')
    report = score(parser.parse_args().traces)
    print(json.dumps(report, indent=2, allow_nan=False))
    raise SystemExit(0 if report['ok'] else 1)
