"""Three matched routes. Only --use-account can resume a dedicated model client."""
import argparse
import json
import os
from pathlib import Path
import subprocess

import offline_strategy
import warm_turns


IDS = ('r6', 't3', 'q1', 'z9', 'k4', 'a5')
ALLOWED = set(IDS) - {'k4'}


def score(data):
    client, arm, delay = data['client'], data['arm'], data['frame_ms']
    paced = data['paced']
    events, actions = data['events'], data['actions']
    handles, decisions = data['handles'], data['decisions']
    if arm == 'offline':
        if client != 'none' or actions or handles or decisions or data['strategies']:
            raise ValueError('Client contamination in disconnected control')
        return offline_strategy.score(events, delay, paced)
    if client not in ('claude', 'codex') or arm not in ('prepared', 'online'):
        raise ValueError('Invalid client/arm')
    prepared = arm == 'prepared'
    rows = warm_turns.score(client, events, actions, prepared, False, delay, paced)[:4]
    turns = {'1'} if prepared else {'1', '2', '3', '4'}
    if (set(handles) != turns or set(decisions) != turns or
            set(data['strategies']) != ({'1'} if prepared else set())):
        raise ValueError('Missing or unexpected decision')
    seen = set()
    for row, (_, index) in zip(rows, warm_turns.TARGETS):
        turn = str(row[2])
        if turn in turns:
            lookup, call = handles[turn], decisions[turn]
            if (row[4] != 'model' or len(lookup) != 6 or set(lookup.values()) != set(IDS)
                    or seen.intersection(lookup) or call['checked'] is not True
                    or [lookup.get(i) for i in call['ids']] != [IDS[index]]):
                raise ValueError('Reused handle, wrong decision or wrong route')
            seen.update(lookup)
            if prepared:
                plan = call.get('voice_strategy', {})
                if (set(plan) != {'check', 'uncheck'} or
                        any(not isinstance(ids, list) or len(set(ids)) != len(ids) for ids in plan.values())):
                    raise ValueError('Invalid direction constraints')
                decoded = {k: [lookup.get(i) for i in ids] for k, ids in plan.items()}
                if (decoded != data['strategies']['1'] or
                        not set(decoded['check'] + decoded['uncheck']) <= ALLOWED):
                    raise ValueError('Strategy differs from verified model action')
        elif row[4] != 'local' or IDS[index] not in data['strategies']['1']['check']:
            raise ValueError('Action outside agent strategy')
    keys = {2: 'turn', 3: 'target', 4: 'route', 5: 'audio_end_to_transcript_ms',
            7: 'pipe_to_tool_ms', 9: 'audio_end_to_hit_ms', 10: 'input_end_to_completion_ms'}
    return [{name: r[col] for col, name in keys.items()} for r in rows]


def read_trial(folder, client, arm):
    def load_all(prefix):
        return {p.stem.split('-')[-1]: json.loads(p.read_text()) for p in folder.glob(prefix+'-*.json')}
    return dict(client=client, arm=arm, frame_ms=int((folder/'frame-ms').read_text()),
                between_ms=int((folder/'between-ms').read_text()), paced=(folder/'paced').exists(),
                events=(folder/'events').read_text(),
                actions=(folder/'actions').read_text() if (folder/'actions').exists() else '',
                handles=load_all('handles'), decisions=load_all('decision'), strategies=load_all('strategy'))


def run(args):
    root = args.project.resolve(strict=True)
    folder = root/'warm'
    probe = args.probe.resolve(strict=True)
    if args.overlap and (args.arm != 'prepared' or args.frame_ms != 60):
        raise ValueError('Overlap requires the prepared strategy and 60 ms first frame')
    if args.arm == 'offline':
        if args.client != 'none' or args.session or args.use_account:
            raise ValueError('Offline mode does not accept a client, session or account')
        command = [probe, '--offline-strategy', folder]
    else:
        if not args.use_account or args.client not in ('claude', 'codex') or not args.session:
            raise ValueError('Dedicated session and --use-account required')
        if args.paced and args.arm == 'online':
            raise ValueError('Use completion-paced speech for the online control')
        command = [probe, '--warm-turns', args.client, args.session, folder]
    warm_turns.prepare(probe, folder, args.samples, args.arm == 'prepared', args.between_ms)
    (folder/'frame-ms').write_text(str(args.frame_ms))
    (folder/'comparison').touch()
    if args.overlap:
        (folder/'overlap').touch()
    if args.paced:
        (folder/'paced').touch()
    env = dict(os.environ, OPENSKY_BENCH_QUICK='1', OPENSKY_BENCH_FIRST='1')
    with (folder/'events').open('x') as events, (folder/'errors').open('x') as errors:
        result = subprocess.run(command, cwd=root, stdout=events, stderr=errors, env=env, timeout=500)
    data = read_trial(folder, args.client, args.arm)
    if result.returncode:
        raise ValueError('Incomplete run. Retain events and actions for failure analysis.')
    return score(data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('arm', choices=('offline', 'prepared', 'online'))
    parser.add_argument('probe', type=Path)
    parser.add_argument('project', type=Path)
    parser.add_argument('--client', default='none', choices=('none', 'codex', 'claude'))
    parser.add_argument('--session')
    parser.add_argument('--samples', type=Path, required=True)
    parser.add_argument('--frame-ms', type=int, choices=(0, 60, 250), default=60)
    parser.add_argument('--between-ms', type=int, default=800)
    parser.add_argument('--paced', action='store_true')
    parser.add_argument('--overlap', action='store_true')
    parser.add_argument('--use-account', action='store_true')
    print(json.dumps(run(parser.parse_args()), ensure_ascii=False))
