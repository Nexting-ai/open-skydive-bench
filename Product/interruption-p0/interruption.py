"""Re-score synthetic interruptions from the two isolated modes of the live probe."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import wave

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from live_score import MANIFEST, score as live_score

CASE = 'Tingting185'
HOST = set('''connect ready start revision activity stable partial activeAtRevision idleAtRevision
              cancel ack cancelWritten revokeRequested interruptAccepted turnInterrupted
              unconfirmedInterrupt firstTaskEnded localStopped idleWhenStopped
              attached matched mismatch blue red posted miss done'''.split())
DEVICE = set('''opensky_start opensky_act opensky_observe opensky_stop opensky_status opensky_demo
                blue red miss rejected unknown'''.split())


def read_events(path, accepted):
    if not path.exists():
        return []
    events = []
    for line in path.read_text(errors='replace').splitlines():
        if path.name == 'events' and line == 'PASS':
            events.append(['PASS', None])
            continue
        parts = line.split()
        if not parts or parts[0] not in accepted:
            if path.name == 'actions':
                raise ValueError('Unexpected board output')
            continue  # e.g. system messages, never publish stderr
        if len(parts) != 2 or not math.isfinite(float(parts[1])):
            raise ValueError('Bad event timestamp')
        events.append([parts[0], float(parts[1])])
    return events


def bounds(folder, color):
    with wave.open(str(folder / (color + '.wav'))) as f:
        if f.getparams()[:3] != (1, 2, 24000):
            raise ValueError('Unexpected PCM format')
        raw = f.readframes(f.getnframes())
    if color == 'red' and folder.name.startswith('local-'):
        if not raw.endswith(bytes(96000)):
            raise ValueError('Missing trailing silence')
        raw = raw[:-96000]
    if hashlib.sha256(raw).hexdigest() != MANIFEST[f'{CASE}-{color}.pcm']['sha256']:
        raise ValueError('Unexpected sample')
    onset = next(i for i, (v,) in enumerate(struct.iter_unpack('<h', raw)) if abs(v) > 800)
    return {'on_sample': onset, 'end_sample': len(raw) // 2}


def extract(root, client, local):
    folder = root / client / (('local-' if local else '') + CASE)
    host = read_events(folder / 'events', HOST)
    board = read_events(folder / 'actions', DEVICE)
    # Avoid exposing machine uptime. Host and device both use the Mac uptime clock.
    first = next((t for k, t in host if k == 'connect'), 0)
    for pair in host + board:
        if pair[1] is not None:
            pair[1] = round(pair[1] - first, 7)
    return {'client': client, 'mode': 'local' if local else 'model',
            'pcm': {color: bounds(folder, color) for color in ('blue', 'red')},
            'host': host, 'board': board}


def score(data):
    client, mode = data['client'], data['mode']
    if client not in ('codex', 'claude') or mode not in ('local', 'model'):
        raise ValueError('Unknown run')
    local = mode == 'local'
    host, board = data['host'], data['board']
    for pairs, accepted in ((host, HOST), (board, DEVICE)):
        for key, value in pairs:
            if pairs is host and key == 'PASS' and value is None:
                continue
            if key not in accepted or not math.isfinite(value) or not 0 <= value < 180:
                raise ValueError('Invalid timing trace')
    if (local and board) or not local and any(k in {'blue', 'red', 'miss', 'posted', 'PASS'} for k, _ in host):
        raise ValueError('Unexpected source for device events')
    if any(x[1] > y[1] for x, y in zip(board, board[1:])):
        raise ValueError('Device clock reversed')

    def log(events):
        return '\n'.join(k if t is None else f'{k} {t}' for k, t in events)

    row = live_score(client, CASE, log(host), log(board), local=local)
    row['mode'] = mode

    def all_times(key):
        return [v for k, v in host + board if k == key]

    def only(key):
        times = all_times(key)
        return times[0] if len(times) == 1 else None

    revision = only('revision')
    # Preserve published 20 ms-block metrics above. Also report sample-trimmed
    # timing referenced to the same threshold as the published corpus.
    pcm = data['pcm']
    for color, (onset, end) in {'blue': (190, 45814), 'red': (148, 34830)}.items():
        if pcm[color] != {'on_sample': onset, 'end_sample': end}:
            raise ValueError('Audio boundaries do not match the reference')
    if revision is None:
        if row['status'] == 'pass':
            row['status'] = 'invalid_revision'
        return row
    begin = revision + pcm['red']['on_sample'] / 24000
    end = revision + pcm['red']['end_sample'] / 24000
    gate = next((t for t in all_times('activity') if t >= revision), None)
    response = 'interruptAccepted' if client == 'claude' else 'turnInterrupted'

    def delta(value, start=begin):
        return None if value is None else round(1000 * (value - start), 2)

    extras = [t for t in all_times('blue') if t >= begin]
    row.update(onset_to_activity_ms=delta(gate), onset_to_revoke_request_ms=delta(only('revokeRequested')),
               onset_to_cancel_write_ms=delta(only('cancelWritten')),
               onset_to_client_event_ms=delta(only(response)),
               onset_to_stop_return_ms=delta(only('localStopped')),
               onset_to_local_task_end_ms=delta(only('firstTaskEnded')),
               old_hits_after_onset=len(extras), onset_to_last_old_hit_ms=delta(max(extras)) if extras else None,
               red_end_to_hit_ms=delta(only('red'), end))
    if row['status'] != 'pass':
        return row
    if all_times('mismatch') or len(all_times('matched')) != 2:
        row['status'] = 'transcript_mismatch'
        return row
    if local:
        if len(all_times('posted')) != 2 or len(all_times('PASS')) != 1:
            row['status'] = 'missing_local_input'
            return row
        cancellation = [only('localStopped'), only('firstTaskEnded')]
        unexpected = ['idleWhenStopped', 'cancel', 'cancelWritten', 'revokeRequested', 'ack',
                      'interruptAccepted', 'turnInterrupted', 'attached']
    else:
        cancellation = [only('revokeRequested'), only('cancelWritten'), only(response), only('ack')]
        unexpected = ['localStopped', 'firstTaskEnded',
                      'interruptAccepted' if client == 'codex' else 'turnInterrupted']
    # Verify on the same clocks. Streaming output can interleave the order
    # of printed lines, so compare timestamps, not stdout line order.
    stable1, stable2 = all_times('stable')
    heard1, heard2 = all_times('matched')
    before = [only('connect'), only('ready'), only('start'), stable1, heard1]
    after = [stable2, heard2]
    if local:
        posted = all_times('posted')
        before += [posted[0]]
        after += [posted[1]]
    else:
        frames = all_times('attached')
        actions = all_times('opensky_act')
        if len(frames) != 2 or len(actions) != 2 or only('cancel') is None:
            row['status'] = 'missing_model_evidence'
            return row
        before += [frames[0], actions[0]]
        after += [frames[1], actions[1]]
    steps = before + [only('blue'), only('activeAtRevision'), revision, begin, gate] + cancellation
    if (any(all_times(k) for k in ['idleAtRevision', 'unconfirmedInterrupt', 'unknown'] + unexpected)
            or None in steps or only('done') is None or end > stable2
            or (not local and not only('revokeRequested') <= only('cancel') <= only('ack'))
            or steps != sorted(steps) or cancellation[-1] > after[-1]
            or (after + [only('red'), only('done')]) != sorted(after + [only('red'), only('done')])):
        row['status'] = 'missing_or_late_brake'
    return row


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--extract', type=Path, help='Extract sanitized events to a new file')
    args = parser.parse_args()
    if args.extract:
        trials = [extract(args.root, client, local)
                  for client in ('claude', 'codex') for local in (False, True)]
        with args.extract.open('x') as f:
            json.dump(trials, f, indent=2)
            f.write('\n')
    else:
        trials = json.loads(args.root.read_text())
    if sorted((x['client'], x['mode']) for x in trials) != [
            (client, mode) for client in ('claude', 'codex') for mode in ('local', 'model')]:
        raise ValueError('Require exactly one trial per client and mode')
    results = [score(item) for item in trials]
    print(json.dumps(results, indent=2))
    raise SystemExit(int(any(r['status'] != 'pass' for r in results)))
