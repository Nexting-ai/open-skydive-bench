"""Re-score BrowserProbe traces offline. Usage: python3 score.py ROOT > summary.json"""
import argparse
import json
import math
from pathlib import Path
from statistics import median

GROUPS = {f'{client}-{mode}': n for client in ('claude', 'codex')
          for mode, n in [('batch', 3), ('single', 1)]}
GROUPS['stop'] = 1
STOP_PLAN = ['left', 'down', 'right', 'up', 'right', 'down']
ARROWS = ('left', 'right', 'up', 'down')
VOICE = ['connect', 'ready', 'audioEnd', 'final', 'complete']


class Invalid(Exception):
    pass


def require(condition, error):
    if not condition:
        raise Invalid(error)


def number(x):
    return type(x) in (float, int) and 0 <= x <= 1e15 and math.isfinite(x)


def read(path):
    require(path.is_file() and not path.is_symlink(), f'missing {path.name}')
    with path.open(encoding='utf-8') as f:
        rows = [json.loads(line) for line in f if line.strip()]
    last = 0
    for row in rows:
        require(isinstance(row, dict) and isinstance(row.get('event'), str), 'invalid event')
        require(number(row.get('at')) and row['at'] >= last, 'invalid host clock')
        last = row['at']
    return rows


def board(row):
    grid, score = row.get('board'), row.get('score')
    require(isinstance(grid, list) and len(grid) == 4 and all(
        isinstance(line, list) and len(line) == 4 for line in grid), 'invalid board')
    cells = [x for line in grid for x in line]
    require(all(type(x) is int and x in (0, 2, 4, 8, 16, 32, 64) for x in cells), 'invalid tile')
    require(type(score) is int and score >= 0 and score % 4 == 0, 'invalid score')
    return cells, score


def effective(before, after, keys):
    """Infer the spawn count from settled grids. This does not verify directions."""
    old, s0 = before
    new, s1 = after
    # Merging two equal tiles preserves mass and raises this potential by
    # exactly the score gain. A new 2 contributes zero, a new 4 contributes 4.
    def potential(cells):
        return sum(x * (x.bit_length() - 2) for x in cells if x)

    gain = s1 - s0
    fours, rem4 = divmod(potential(new) - potential(old) - gain, 4)
    twos, rem2 = divmod(sum(new) - sum(old) - 4 * fours, 2)
    moves = fours + twos
    merges = new.count(0) - old.count(0) + moves
    require(not rem4 and not rem2 and min(fours, twos, merges) >= 0 and moves <= keys
            and (moves > 0) == (old != new) and (gain == 0) == (merges == 0)
            and gain >= 4 * merges, 'inconsistent board or score')
    # A final spawn survives the last merge, and tiles cannot be split.
    require(not moves or (fours and 4 in new) or (twos and 2 in new), 'missing final spawn')
    carry = 0
    for value in (2, 4, 8, 16, 32, 64):
        spawns = {2: twos, 4: fours}.get(value, 0)
        carry, remainder = divmod(old.count(value) + spawns + carry - new.count(value), 2)
        require(carry >= 0 and not remainder, 'impossible tile counts')
    require(carry == 0, 'missing merged tile')
    return moves


def elapsed(a, b):
    return (b['at'] - a['at']) * 1000


def cadence(dispatch, keys):
    intervals, effects = [], []
    for i, (start, reply) in enumerate(zip(dispatch, keys)):
        stamp, effect = reply.get('browser_key_ms'), reply.get('browser_effect_ms')
        arm, pixel, duration = (reply.get(k) for k in ('dispatch_ms', 'effect_ms', 'elapsed_ms'))
        require(all(number(x) for x in (stamp, arm, duration))
                and arm <= duration + 1 and duration <= elapsed(start, reply) + 1, 'invalid key timing')
        require('browser_effect_ms' in reply and 'effect_ms' in reply, 'missing pixel timing')
        if reply.get('changed') is False:
            require(effect is None and pixel is None, 'unexpected pixel timing')
            effects.append(None)
        else:
            require(reply.get('changed') is True and number(effect) and number(pixel)
                    and effect >= stamp and arm <= pixel <= duration + 1
                    and abs((effect - stamp) - (pixel - arm)) <= 1, 'invalid pixel timing')
            effects.append(effect - stamp)
        if i:
            interval = stamp - keys[i-1]['browser_key_ms']
            # Host timestamps bracket each request. Compare durations, never
            # subtract the page's performance.now() from a host timestamp.
            require(interval > 0 and elapsed(keys[i-1], start) - 3 <= interval
                    <= elapsed(dispatch[i-1], reply) + 3, 'invalid browser clock')
            intervals.append(interval)
    return intervals, effects


def analyze(rows, voice, mode, out):
    def events(name):
        return [row for row in rows if row['event'] == name]

    stop = mode == 'stop'
    plans, dispatch, keys = events('plan'), events('dispatch'), events('keydown')
    out.update(trusted=sum(k.get('trusted') is True for k in keys),
               dispatched=len(dispatch), explicit_stop=bool(events('opensky_stop')))
    if events('takeover'):
        cut = rows.index(events('takeover')[0])
        out['old_keys_after_takeover'] = sum(r['event'] == 'dispatch' for r in rows[cut+1:])
    require(not events('rejected'), 'rejected')
    require(rows, 'empty bridge')
    if stop:
        require(not voice, 'unexpected voice trial')
    else:
        require([v['event'] for v in voice] == VOICE, 'incomplete voice trial')
        connect, ready, end, final, complete = voice
        text = final.get('text')
        require(isinstance(text, str) and ('六' in text or '6' in text), 'missing six-key instruction')
        require(final['at'] <= rows[0]['at'] and rows[-1]['at'] <= complete['at'], 'invalid voice clock')
        out.update(connect_to_ready_ms=elapsed(connect, ready), audio_end_to_final_ms=elapsed(end, final),
                   audio_end_to_complete_ms=elapsed(end, complete))
    require(all(isinstance(p.get('keys'), list) and all(k in ARROWS for k in p['keys'])
                for p in plans), 'invalid plan')
    sizes = [len(p['keys']) for p in plans]
    out['plan_sizes'] = sizes
    require(sizes == ([1]*6 if mode == 'single' else [6]), 'wrong plan sizes')
    intended = [k for p in plans for k in p['keys']]
    if stop:
        require(intended == STOP_PLAN, 'wrong stop probe')
        intended = intended[:2]
    require([k.get('key') for k in dispatch] == intended == [k.get('key') for k in keys],
            'missing, wrong or extra key')
    require(out['trusted'] == len(keys), 'untrusted key')
    # Optional status and extra reads are allowed only between calls.
    sequence = [] if stop else ['opensky_start']
    sequence += ['loaded', 'observation']
    if stop:
        sequence += ['plan'] + ['dispatch', 'keydown'] * 2 + ['takeover', 'cancelled', 'observation']
    else:
        for size in sizes:
            sequence += ['opensky_act', 'plan'] + ['dispatch', 'keydown'] * size + ['sent', 'observation']
        if out['explicit_stop']:
            sequence.append('opensky_stop')
        require(all(type(r.get('count')) is int for r in events('sent'))
                and [r['count'] for r in events('sent')] == sizes, 'wrong sent count')
    actual, pending, moves = [], 0, 0
    previous = None
    for i, row in enumerate(rows):
        name = row['event']
        if name == 'loaded':
            previous = board(row)
            opening, score = previous
            require(score == 0 and opening.count(0) == 14 and max(opening) <= 4, 'not a fresh game')
        elif name == 'keydown':
            pending += 1
        elif name == 'observation':
            require(previous is not None, 'missing opening')
            current = board(row)
            moves += effective(previous, current, pending)
            previous, pending = current, 0
            if not stop and i and rows[i-1]['event'] == 'opensky_observe':
                continue
        elif not stop and name in ('opensky_status', 'opensky_observe'):
            if name == 'opensky_observe':
                require(i+1 < len(rows) and rows[i+1]['event'] == 'observation'
                        and actual and actual[-1] == 'observation', 'misplaced observation')
            else:
                require(not actual or actual[-1] in ('observation', 'opensky_stop'), 'misplaced status')
            continue
        actual.append(name)
    require(actual == sequence, 'missing or out-of-order bridge event')
    intervals, effects = cadence(dispatch, keys)
    obs = events('observation')
    cells, score = previous
    out.update(browser_inter_key_ms=intervals, key_to_pixel_ms=effects,
               inter_dispatch_ms=[elapsed(a, b) for a, b in zip(dispatch, dispatch[1:])],
               first_to_last_dispatch_ms=elapsed(dispatch[0], dispatch[-1]),
               observation_to_first_dispatch_ms=elapsed(obs[0], dispatch[0]),
               final_score=score, effective_moves=moves, board_changed=opening != cells,
               changed_cells=sum(a != b for a, b in zip(opening, cells)),
               pixel_responses=sum(x is not None for x in effects))
    if stop:
        out['takeover_to_cancelled_ms'] = elapsed(events('takeover')[0], events('cancelled')[0])
    else:
        start = events('opensky_start')[0]
        out.update(audio_end_to_first_dispatch_ms=elapsed(end, dispatch[0]),
                   audio_end_to_first_observation_ms=elapsed(end, obs[0]),
                   audio_end_to_last_dispatch_ms=elapsed(end, dispatch[-1]),
                   final_to_start_ms=elapsed(final, start), start_to_observation_ms=elapsed(start, obs[0]))
        require(moves > 0, 'no game progress')


def trial(path, mode):
    out = {'ok': False}
    try:
        require(path.is_dir() and not path.is_symlink(), 'missing trial')
        rows = read(path/'bridge.jsonl')
        voice_path = path/'voice.jsonl'
        voice = [] if mode == 'stop' and not voice_path.exists() else read(voice_path)
        analyze(rows, voice, mode, out)
        out['ok'] = True
    except Invalid as error:
        out['error'] = str(error)
    except (OSError, ValueError, RecursionError):
        out['error'] = 'unreadable or malformed trace'
    return out


def stats(values):
    numbers = sorted(values)
    if not numbers:
        return {'n': 0}
    n = len(numbers)
    return {'n': n, 'min': numbers[0], 'median': median(numbers), 'p95': numbers[math.ceil(.95*n)-1],
            'max': numbers[-1], 'within_170_ms': sum(v <= 170 + 1e-7 for v in numbers)}


def aggregate(attempts):
    good = [t for t in attempts if t['ok']]
    out = {'planned': len(attempts), 'passed': len(good), 'failed': len(attempts) - len(good),
           'trusted': sum(t['trusted'] for t in good), 'effective_moves': sum(t['effective_moves'] for t in good),
           'final_scores': [t['final_score'] for t in good]}
    for k in sorted({k for t in good for k in t if k.endswith('_ms')}):
        out[k] = stats(x for t in good for x in (t[k] if isinstance(t[k], list) else [t[k]]) if x is not None)
    return out


def rounded(value):
    if isinstance(value, dict):
        return {k: rounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [rounded(x) for x in value]
    return round(value, 3) if isinstance(value, float) else value


def report(root):
    trials, groups, extras = {}, {}, {}
    for group, count in GROUPS.items():
        names = [f'{group}{i+1:02d}' for i in range(count)]
        for name in names:
            trials[name] = trial(root/name, group.split('-')[-1])
        groups[group] = aggregate([trials[name] for name in names])
    for path in sorted(root.iterdir()):
        if path.name in trials or path.is_symlink() or not path.is_dir():
            continue
        if any((path/f'{tag}.jsonl').exists() for tag in ('voice', 'bridge')):
            mode = 'stop' if 'stop' in path.name else (
                'single' if 'single' in path.name or (path/'single').exists() else 'batch')
            extras[path.name] = trial(path, mode)
    return rounded({'groups': groups, 'trials': trials, 'extra_trials': extras})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error('Expected a directory of trial directories')
    print(json.dumps(report(args.root), indent=2, allow_nan=False))
