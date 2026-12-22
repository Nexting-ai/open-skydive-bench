"""Offline: python3 -B score_minute.py minute-results > minute-summary.json"""
import argparse
import hashlib
import json
from pathlib import Path

import score
from score import elapsed, require

TRIALS = [f'{client}-{mode}01' for mode in ('minute', 'overlap') for client in ('claude', 'codex')]
WINDOW_MS = 60_000
WIDTH = 6


def stats(values):
    return dict(score.stats(values),
                over_170_ms=sum(n > 170 + 1e-7 for n in values),
                over_1000_ms=sum(n > 1000 + 1e-7 for n in values))


def board(frame):
    # A settled frame can have an unfamiliar palette. Its image and score
    # still count, but do not infer a spawn count across such a frame.
    if 'boardRGB' in frame or 'boardHash' in frame:
        colors = frame.get('boardRGB')
        require(isinstance(colors, list) and len(colors) == 16 and all(
            isinstance(c, list) and len(c) == 3 and all(type(b) is int and 0 <= b < 256 for b in c)
            for c in colors), 'invalid board colors')
        digest = hashlib.sha256(bytes(b for c in colors for b in c)).hexdigest()
        require(frame.get('boardHash') == digest, 'board hash mismatch')
    return score.board(frame) if frame.get('board') is not None else None


def analyze(rows, voice, overlap, out):
    def events(name):
        return [r for r in rows if r['event'] == name]

    plans, sent, frames = map(events, ('plan', 'sent', 'observation'))
    dispatch, keys, previews = map(events, ('dispatch', 'keydown', 'preview'))
    returns, requests = events('returnFrame'), events('opensky_act')
    loaded, deadlines = events('loaded'), events('deadline')
    out.update(plans=len(plans), dispatched=len(dispatch), trusted=sum(k.get('trusted') is True for k in keys),
               previews=len(previews), budget_blocked=bool(events('budgetBlocked')),
               deadline_seen=bool(deadlines), explicit_stop=bool(events('opensky_stop')))
    require(not events('rejected'), 'rejected')
    v = [r for r in voice if r['event'] in score.VOICE]
    require([r['event'] for r in v] == score.VOICE, 'incomplete voice trial')
    connect, ready, end, final, complete = v
    require(isinstance(final.get('text'), str) and final['text'].strip(), 'missing instruction')
    require(len(loaded) == 1 and loaded[0].get('score') == 0 and dispatch, 'missing opening or input')
    require(final['at'] <= loaded[0]['at'], 'page loaded before voice instruction')
    require(len(deadlines) == 1 and elapsed(dispatch[0], deadlines[0]) >= WINDOW_MS - 1,
            'missing or early deadline')
    require(deadlines[0]['at'] <= complete['at'] and final['at'] <= dispatch[0]['at'], 'invalid voice clock')
    require(elapsed(dispatch[0], dispatch[-1]) < WINDOW_MS and dispatch[-1]['at'] < deadlines[0]['at'],
            'dispatch outside minute')
    require(len(plans) == len(sent) and len(frames) == len(sent)+1, 'missing plan receipt or observation')
    require(all(isinstance(p.get('keys'), list) and len(p['keys']) == WIDTH
                and all(k in score.ARROWS for k in p['keys']) for p in plans), 'invalid plan')
    counts = [s.get('count') for s in sent]
    require(all(type(c) is int and 0 <= c <= WIDTH for c in counts)
            and all(c == WIDTH for c in counts[:-1]) and sum(counts) == len(dispatch),
            'incomplete non-final plan or wrong receipt count')
    if counts[0] == WIDTH:
        blocked = events('budgetBlocked')
        require(len(blocked) == 1 and sent[0]['at'] <= blocked[0]['at'] <= frames[1]['at'],
                'missing original budget check')
    require(counts[-1] == WIDTH or elapsed(dispatch[0], sent[-1]) >= WINDOW_MS - 1, 'premature truncation')
    intended = [key for p, n in zip(plans, counts) for key in p['keys'][:n]]
    require([r.get('key') for r in dispatch] == intended == [r.get('key') for r in keys]
            and out['trusted'] == len(keys), 'untrusted, missing or unexpected key')
    require([r['event'] for r in rows if r['event'] in ('dispatch', 'keydown')]
            == ['dispatch', 'keydown']*len(keys), 'invalid dispatch/receipt order')
    scores = [f.get('score') for f in frames]
    require(all(type(s) is int and s >= 0 and s % 4 == 0 for s in scores)
            and scores[0] == 0 and scores == sorted(scores), 'invalid visible score')
    boards = [board(f) for f in frames]
    moves = [score.effective(before, after, n) if before and after else None
             for before, after, n in zip(boards, boards[1:], counts)]
    out.update(effective_by_group=moves,
               effective_moves=sum(moves) if None not in moves else None,
               keys_with_known_moves=sum(n for n, m in zip(counts, moves) if m is not None))
    require(loaded[0]['at'] <= frames[0]['at'] <= plans[0]['at']
            and frames[-1]['at'] <= complete['at'], 'invalid observation clock')
    require(len(previews) == (sum(n != 0 for n in counts) if overlap else 0), 'invalid preview count')
    require(len(returns) == len(requests) and len(returns) in (len(plans), len(plans)+1),
            'missing tool events')
    require(len(events('opensky_stop')) == 1 and deadlines[0]['at'] <= events('opensky_stop')[0]['at']
            <= complete['at'], 'missing or premature tool stop')
    boundaries, within, between = [], [], []
    for i, (plan, count, receipt) in enumerate(zip(plans, counts, sent)):
        start, stop = i*WIDTH, i*WIDTH+count
        require(plan['at'] <= receipt['at'] <= frames[i+1]['at']
                and frames[i]['at'] <= receipt['at'], 'invalid group receipt')
        if not count:
            break
        require(max(plan['at'], frames[i]['at']) <= dispatch[start]['at']
                and keys[stop-1]['at'] <= receipt['at'], 'invalid plan/observation order')
        if overlap:
            last = dispatch[start+1] if count > 1 else receipt
            require(keys[start]['at'] <= previews[i]['at'] <= last['at'], 'misplaced preview')
        image = previews[i-1] if overlap and i else frames[i]
        require(image['at'] <= returns[i]['at'] <= requests[i]['at'] <= plan['at'],
                'invalid tool handoff order')
        if not i:
            continue
        previous = start-1
        # Acceptance of a plan can lag its arrival: the previous group may
        # still be settling when opensky_act is received. Keep both markers.
        gap = dict(after_key=start, next_key=start+1,
                   host_dispatch_gap_ms=elapsed(dispatch[previous], dispatch[start]),
                   host_receipt_to_observation_ms=elapsed(keys[previous], frames[i]),
                   host_observation_to_plan_ms=elapsed(frames[i], plan),
                   host_plan_to_dispatch_ms=elapsed(plan, dispatch[start]))
        gap.update(host_return_to_request_ms=elapsed(returns[i], requests[i]),
                   host_observation_to_request_ms=elapsed(frames[i], requests[i]),
                   host_request_to_plan_ms=elapsed(requests[i], plan))
        if overlap:
            require(previews[i-1]['at'] <= plan['at'], 'missing preceding preview')
            gap['host_preview_to_return_ms'] = elapsed(previews[i-1], returns[i])
            gap['host_return_to_last_dispatch_ms'] = elapsed(returns[i], dispatch[previous])
            gap['returned_before_second_dispatch'] = returns[i]['at'] < dispatch[start-WIDTH+1]['at']
            gap['host_preview_to_plan_ms'] = elapsed(previews[i-1], plan)
            gap['host_preview_to_last_dispatch_ms'] = elapsed(previews[i-1], dispatch[previous])
        else:
            require(gap['host_observation_to_plan_ms'] >= 0, 'serial plan before settled image')
        boundaries.append(gap)

    # Compare intervals only. Browser performance.now() and the host clock
    # have unrelated epochs. Each page key must fit its host request envelope.
    stamps = [k.get('browser_key_ms') for k in keys]
    require(all(score.number(t) for t in stamps), 'missing browser clock')
    for i in range(1, len(keys)):
        ms = stamps[i] - stamps[i-1]
        require(ms > 0 and elapsed(keys[i-1], dispatch[i])-3 <= ms <= elapsed(dispatch[i-1], keys[i])+3,
                'inconsistent browser clock')
        if i % WIDTH:
            within.append(ms)
        else:
            between.append(ms)
            boundaries[i//WIDTH-1]['browser_gap_ms'] = ms

    span = elapsed(dispatch[0], dispatch[-1])
    out.update(window_ms=WINDOW_MS, full_groups=counts.count(WIDTH), sent_counts=counts,
               final_score=scores[-1], scores=scores, reached_seventh=len(keys) >= 7,
               connect_to_ready_ms=elapsed(connect, ready), audio_end_to_final_ms=elapsed(end, final),
               audio_end_to_first_dispatch_ms=elapsed(end, dispatch[0]),
               observation_to_first_dispatch_ms=elapsed(frames[0], dispatch[0]),
               first_to_last_dispatch_ms=span, tail_idle_ms=WINDOW_MS-span,
               browser_within_ms=stats(within), browser_between_ms=stats(between), within_intervals_ms=within,
               between_total_ms=sum(between), between_share_pct=100*sum(between)/WINDOW_MS,
               boundaries=boundaries,
               host_breakdown={field: score.stats([b[field] for b in boundaries])
                               for field in (boundaries[0] if boundaries else []) if field.startswith('host_')})


def trial(path, *, overlap=None):
    out = {'ok': False}
    try:
        require(path.is_dir() and not path.is_symlink(), 'missing trial')
        if overlap is None:
            overlap = '-overlap' in path.name
        analyze(score.read(path/'bridge.jsonl'), score.read(path/'voice.jsonl'), overlap, out)
        out['ok'] = True
    except score.Invalid as error:
        out['error'] = str(error)
    except (OSError, ValueError, RecursionError):
        out['error'] = 'unreadable or malformed trace'
    return out


def barge(path, *, waiting=None):
    """Separate short run. Keep the triggering key and any extra keys visible."""
    if waiting is None:
        waiting = '-barge-wait' in path.name
    result = {'ok': False, 'phase': 'between' if waiting else 'within'}
    try:
        rows, voice = (score.read(path/(tag+'.jsonl')) for tag in ('bridge', 'voice'))
        def one(data, name):
            selected = [e for e in data if e['event'] == name]
            require(len(selected) == 1, 'missing or duplicate ' + name)
            return selected[0]
        dispatch = [r for r in rows if r['event'] == 'dispatch']
        keys = [r for r in rows if r['event'] == 'keydown']
        result.update(dispatched=len(dispatch), trusted=sum(r.get('trusted') is True for r in keys))
        require(len(dispatch) == len(keys) >= (6 if waiting else 8)
                and result['trusted'] == len(keys), 'incomplete key receipts')
        require(all(ticket['key'] == key['key'] in score.ARROWS and ticket['at'] <= key['at']
                    for ticket, key in zip(dispatch, keys)), 'invalid key receipt')
        start, packet, activity, stop, done = [one(voice, name) for name in
            ('stopAudioStart', 'firstPacket', 'activity', 'recognizedStop', 'complete')]
        require(start['at'] <= packet['at'] <= activity['at'] <= stop['at'] <= done['at'],
                'invalid interruption order')
        result.update(audio_to_first_packet_ms=elapsed(start, packet),
                      audio_to_activity_ms=elapsed(start, activity),
                      audio_to_recognized_stop_ms=elapsed(start, stop),
                      post_audio_dispatches=sum(r['at'] >= start['at'] for r in dispatch),
                      post_activity_dispatches=sum(r['at'] >= activity['at'] for r in dispatch),
                      observed_after_recognition_ms=elapsed(stop, done))
        if waiting:
            edge = one(rows, 'waitingForPlan')
            requests = [r for r in rows if r['event'] == 'opensky_act']
            require(keys[5]['at'] <= edge['at'] <= start['at'] and requests
                    and requests[0]['at'] < dispatch[0]['at']
                    and all(r['at'] >= start['at'] for r in requests[1:]), 'not waiting for the second request')
            result.update(trigger_to_audio_ms=elapsed(edge, start), sixth_receipt_to_audio_ms=elapsed(keys[5], start),
                          later_requests=len(requests)-1, client_active_at_end=done.get('active'),
                          turn_in_flight_at_end=done.get('inFlight'))
            if len(requests) > 1:
                received, cancelled = [one(rows, name) for name in ('brakeReceived', 'cancelled')]
                require(activity['at'] <= received['at'] <= cancelled['at'] <= done['at']
                        and requests[1]['at'] <= received['at'], 'missing rejection of late plan')
                result.update(audio_to_next_request_ms=elapsed(start, requests[1]),
                              late_request_to_cancel_ms=elapsed(requests[1], cancelled))
            require(len(keys) == 6 and result['observed_after_recognition_ms'] >= 9990
                    and done.get('active') is True and done.get('inFlight') is False,
                    'unexpected seventh key, incomplete turn or insufficient observation')
        else:
            received, cancelled = [one(rows, name) for name in ('brakeReceived', 'cancelled')]
            require(dispatch[7]['at'] <= start['at'] and activity['at'] <= received['at'] <= cancelled['at'] <= done['at'],
                    'invalid brake order')
            result.update(trigger_to_audio_ms=elapsed(dispatch[7], start),
                          audio_to_brake_ms=elapsed(start, received),
                          audio_to_cancelled_ms=elapsed(start, cancelled),
                          observed_after_cancel_ms=elapsed(cancelled, done))
            require(result['post_activity_dispatches'] == 0 and result['observed_after_cancel_ms'] >= 990,
                    'late dispatch or insufficient observation')
        result['ok'] = True
    except score.Invalid as e:
        result['error'] = str(e)
    except (OSError, ValueError, KeyError, RecursionError):
        result['error'] = 'unreadable or malformed trace'
    return result


def pool(runs):
    boundaries = [b for t in runs for b in t['boundaries']]
    return dict(completed=len(runs), trusted=sum(t['trusted'] for t in runs),
                within_ms=stats([ms for t in runs for ms in t['within_intervals_ms']]),
                between_ms=stats([b['browser_gap_ms'] for b in boundaries]),
                return_to_request_ms=stats([b['host_return_to_request_ms'] for b in boundaries]),
                early_between_ms=stats([b['browser_gap_ms'] for b in boundaries
                                        if b.get('returned_before_second_dispatch')]),
                preview_lead_ms=stats([b['host_return_to_last_dispatch_ms'] for b in boundaries
                                       if 'host_return_to_last_dispatch_ms' in b]))


def report(root):
    trials = {name: trial(root/name) for name in TRIALS}
    stops = {p.name: barge(p) for p in sorted(root.glob('*-barge*')) if p.is_dir() and not p.is_symlink()}
    extras = {p.name: trial(p) for p in sorted(root.iterdir()) if p.name not in trials and p.name not in stops and p.is_dir()
              and not p.is_symlink() and any((p/f'{tag}.jsonl').exists() for tag in ('voice', 'bridge'))}
    failures = {name: t['error'] for name, t in {**trials, **extras, **stops}.items() if not t['ok']}
    completed = {n:t for n, t in {**trials, **extras}.items() if t['ok']}
    groups = {key:pool([t for n,t in completed.items() if '-'+key in n])
              for key in ('minute', 'overlap')}
    groups['all'] = pool(list(completed.values()))
    return score.rounded(dict(groups=groups, trials=trials, failures=failures, extra_trials=extras, interruptions=stops))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error('Expected a directory of trial directories')
    print(json.dumps(report(args.root), indent=2, allow_nan=False))
