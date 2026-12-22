"""Offline scoring for the separate 2048 preloaded-frame condition.

Usage: python3 -B score_prepared.py prepared-results > prepared-summary.json
"""
import argparse
import json
from pathlib import Path

import score
from score import elapsed, require

GROUPS = ('claude-prepared', 'codex-prepared')
VOICE = ['connect', 'ready', 'preparedReady', 'audioEnd', 'final', 'attached', 'complete']
BRIDGE = (['preparing', 'loaded', 'observation', 'opensky_act', 'plan']
          + ['dispatch', 'keydown'] * 6 + ['sent', 'observation', 'opensky_stop'])


def analyze(rows, voice, out):
    """The MCP process can begin preparing before the client signals ready."""
    dispatch = [r for r in rows if r['event'] == 'dispatch']
    keys = [r for r in rows if r['event'] == 'keydown']
    out.update(trusted=sum(k.get('trusted') is True for k in keys),
               dispatched=len(dispatch), explicit_stop=any(r['event'] == 'opensky_stop' for r in rows))
    require(not any(r['event'] == 'rejected' for r in rows), 'rejected')
    require([r['event'] for r in voice] == VOICE, 'incomplete prepared voice trial')
    connect, ready, prepared, end, final, attached, complete = voice
    text = final.get('text')
    require(isinstance(text, str) and ('六' in text or '6' in text), 'missing six-key instruction')

    # Read-only status calls are harmless only between completed tool calls.
    # No opensky_start, replacement observations or implicit stop in this arm.
    core = []
    for row in rows:
        if row['event'] == 'opensky_status':
            require(core and core[-1]['event'] in ('observation', 'opensky_stop')
                    and attached['at'] <= row['at'] <= complete['at'], 'misplaced status')
        else:
            core.append(row)
    require([r['event'] for r in core] == BRIDGE, 'missing or out-of-order prepared bridge event')
    preparing, loaded, first, act, plan = core[:5]
    sent, last, stop = core[-3:]
    require(connect['at'] <= preparing['at'] and first['at'] <= prepared['at']
            and attached['at'] <= act['at'] and stop['at'] <= complete['at'], 'invalid prepared clock')

    intended = plan.get('keys')
    require(isinstance(intended, list) and len(intended) == 6 and all(k in score.ARROWS for k in intended),
            'invalid six-key plan')
    out['plan_sizes'] = [len(intended)]
    require([k.get('key') for k in dispatch] == intended == [k.get('key') for k in keys],
            'missing, wrong or extra key')
    require(out['trusted'] == 6, 'untrusted key')
    require(type(sent.get('count')) is int and sent['count'] == 6, 'wrong sent count')
    intervals, effects = score.cadence(dispatch, keys)
    opening, points = score.board(loaded)
    require(points == 0 and opening.count(0) == 14 and max(opening) <= 4, 'not a fresh game')
    before, after = score.board(first), score.board(last)
    score.effective((opening, points), before, 0)
    moves = score.effective(before, after, len(keys))
    cells, points = after

    # The initial observation precedes audio playback. Keep that lead time
    # separate instead of moving audioEnd or synthesizing an opensky_start.
    out.update(connect_to_ready_ms=elapsed(connect, ready),
               connect_to_prepared_ready_ms=elapsed(connect, prepared),
               ready_to_prepared_ready_ms=elapsed(ready, prepared),
               preparing_to_observation_ms=elapsed(preparing, first),
               observation_to_audio_end_ms=elapsed(first, end),
               observation_to_first_dispatch_ms=elapsed(first, dispatch[0]),
               audio_end_to_final_ms=elapsed(end, final),
               final_to_attached_ms=elapsed(final, attached),
               audio_end_to_attached_ms=elapsed(end, attached),
               attached_to_first_dispatch_ms=elapsed(attached, dispatch[0]),
               audio_end_to_first_dispatch_ms=elapsed(end, dispatch[0]),
               audio_end_to_last_dispatch_ms=elapsed(end, dispatch[-1]),
               audio_end_to_complete_ms=elapsed(end, complete),
               first_to_last_dispatch_ms=elapsed(dispatch[0], dispatch[-1]),
               inter_dispatch_ms=[elapsed(a, b) for a, b in zip(dispatch, dispatch[1:])],
               browser_inter_key_ms=intervals, key_to_pixel_ms=effects,
               pixel_responses=sum(x is not None for x in effects),
               final_score=points, effective_moves=moves, board_changed=opening != cells,
               changed_cells=sum(a != b for a, b in zip(opening, cells)))
    require(moves > 0, 'no game progress')


def trial(path):
    out = {'ok': False}
    try:
        require(path.is_dir() and not path.is_symlink(), 'missing trial')
        analyze(score.read(path/'bridge.jsonl'), score.read(path/'voice.jsonl'), out)
        out['ok'] = True
    except score.Invalid as error:
        out['error'] = str(error)
    except (OSError, ValueError, RecursionError):
        out['error'] = 'unreadable or malformed trace'
    return out


def report(root):
    trials, groups, extras = {}, {}, {}
    for group in GROUPS:
        names = [f'{group}{i:02d}' for i in range(1, 4)]
        for name in names:
            trials[name] = trial(root/name)
        groups[group] = score.aggregate([trials[name] for name in names])
    for path in sorted(root.iterdir()):
        if path.name in trials or path.is_symlink() or not path.is_dir():
            continue
        if any((path/f'{tag}.jsonl').exists() for tag in ('voice', 'bridge')):
            extras[path.name] = trial(path)
    return score.rounded({'groups': groups, 'trials': trials, 'extra_trials': extras})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error('Expected a directory of trial directories')
    print(json.dumps(report(args.root), indent=2, allow_nan=False))
