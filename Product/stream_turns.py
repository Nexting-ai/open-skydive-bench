"""Deliver three spoken requests to one resumed voice session, with or without a wait tool."""
import argparse
from collections import defaultdict
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import uuid
import wave

from warm_turns import write_clip

HERE = Path(__file__).resolve().parent
SPEECH = {'initial': '勾选每日新闻', 'addition': '再加上天气预报', 'revision': '不对把天气预报换成电影推荐'}
CLIPS = ['silence', 'initial', 'addition', 'gap', 'revision']


class InvalidRun(ValueError):
    """A known diagnostic that can be shared without exposing log contents."""


def pcm(path):
    with wave.open(str(path)) as sample:
        n = sample.getnframes()
        if sample.getparams()[:3] != (1, 2, 24000) or not 0 < n <= 240000:
            raise InvalidRun('Expected a short mono 24 kHz PCM16 sample')
        data = sample.readframes(n)
        if len(data) != 2*n:
            raise InvalidRun('Truncated audio')
        return data


def quiet_tail_ms(samples):
    """Approximate the acoustic endpoint for the supplied synthetic PCM only."""
    for offset in range(len(samples) - 2, -1, -2):
        if abs(struct.unpack_from('<h', samples, offset)[0]) > 100:
            return round((len(samples) - offset - 2) / 48, 2)
    raise InvalidRun('No audible signal in speech clip')


def add_endpoints(value, folder):
    # Count the trailing low-level samples once. Do not remove them from
    # playback, shift the raw event clock or change strict scoring.
    tails = {name: quiet_tail_ms(pcm(folder/(name + '.wav'))) for name in SPEECH}
    value['quiet_tail_ms'] = tails
    for row in value.get('speech', []):
        row['estimated_voice_end_to_write_ms'] = round(
            row['audio_end_to_write_ms'] + tails[row['step']], 2)
    if 'final_audio_end_to_answer_ms' in value:
        value['estimated_voice_end_to_answer_ms'] = round(
            value['final_audio_end_to_answer_ms'] + tails['revision'], 2)


def audio(folder, gap_ms):
    if not 10 <= gap_ms <= 1500:
        raise InvalidRun('Gap must be 10–1500 ms')
    folder.mkdir(mode=0o700)
    write_clip(folder/'silence.wav', bytes(48000))
    write_clip(folder/'gap.wav', bytes(48*gap_ms))
    text = ['勾选每日新闻。', '再加上天气预报。', '不对，把天气预报换成电影推荐。']
    for name, phrase in zip(SPEECH, text):
        source = folder/f'{name}.aiff'
        subprocess.run(['say', '-v', 'Tingting', '-r', '178', '-o', str(source), phrase], check=True, timeout=20)
        subprocess.run(['afconvert', '-f', 'WAVE', '-d', 'LEI16@24000', '-c', '1',
                        source, folder/f'{name}.wav'], check=True, timeout=20)


def prepare(probe, samples, folder, natural=False):
    board = HERE/'virtual-board'
    if (probe.parent/board.name).read_bytes() != board.read_bytes():
        raise InvalidRun('Rebuild with ./check-product --build-warm')
    folder.mkdir(mode=0o700)
    for name in CLIPS:
        data = pcm(samples/f'{name}.wav')
        if name == 'silence' and data != bytes(48000):
            raise InvalidRun('Invalid leading/trailing silence')
        if name == 'gap' and (any(data) or not 480 <= len(data) <= 72000):
            raise InvalidRun('Invalid gap')
        write_clip(folder/f'{name}.wav', data)
    shutil.copy2(board, folder/board.name)
    (folder/'stream-turns').touch()
    if natural:
        (folder/'no-tools').touch()


def run(args):
    probe = args.probe.resolve(strict=True)
    project = args.project.resolve(strict=True)
    folder = project/'stream'
    session = str(uuid.UUID(args.session))
    prepare(probe, args.samples, folder, args.natural)
    env = dict(os.environ, OPENSKY_BENCH_QUICK='1', OPENSKY_BENCH_FIRST='0')
    with (folder/'events').open('x') as log, (folder/'errors').open('x') as errors:
        status = subprocess.run([probe, '--stream-turns', args.client, session, folder], cwd=project,
                                env=env, stdout=log, stderr=errors, timeout=210)
    if status.returncode:
        raise InvalidRun('Stream test incomplete. Review events and errors in the stream folder.')
    return folder


def client_receipts(client, log, origin=None):
    # Only report counters from the client. A write alone does not prove
    # Claude accepted an update, and not every result reports message IDs.
    receipts = []
    for when, info in log['metadata']:
        kind, sent, reported, matched, *_ = info
        sent, reported, matched = int(sent), int(reported), int(matched)
        if (client != 'claude' or kind not in ('user', 'result') or not 1 <= sent <= len(log['sent'])
                or not log['sent'][sent-1][0] <= when <= log['finished'][0][0]
                or not 0 <= matched <= min(sent, reported)):
            raise InvalidRun('Invalid receipt')
        receipt = dict(kind=kind, submitted=sent, reported=reported, matched=matched)
        if origin is not None:
            receipt['at_ms'] = round((when-origin)*1000, 2)
        receipts.append(receipt)
    return receipts


def score_natural(client, log, only, ms):
    ends = [only(f'end{n}') for n in range(7)]
    origin = ends[0]
    done, finish = only('answer'), only('finished')
    if (not only('connect') <= only('ready') <= origin or not ends[-1] <= done <= finish
            or any(x >= y for x, y in zip(ends, ends[1:]))):
        raise InvalidRun('Unexpected playback order')
    if [text for _, text in log['stable']] != [[s] for s in SPEECH.values()]:
        raise InvalidRun('Transcript error or merged/missing utterance')
    if len(log['sent']) != 3 or log['finished'][0][1][:1] != ['0']:
        raise InvalidRun('Missing submissions or interruption')
    rows, pipes = [], []
    starts = []
    ready = []
    acks = log['ack']
    if len(acks) != (3 if client == 'codex' else 0):
        raise InvalidRun('Missing acknowledgement')
    for index, name in enumerate(SPEECH):
        audio = ends[index*2+1]
        stable, text = log['stable'][index]
        sent, (method, step, mode) = log['sent'][index]
        if not ends[index*2] <= stable <= sent <= done or (rows and sent < log['sent'][index-1][0]):
            raise InvalidRun('Invalid speech clock')
        if step != name or mode not in ('start', 'update') or (index == 0 and mode != 'start'):
            raise InvalidRun('Missing or unordered message')
        if mode == 'start':
            starts.append(index)
        if client == 'claude' or mode == 'start':
            pipes.append(sent)
        row = dict(step=name, text=text[0], mode=mode, turn=len(starts), audio_end_ms=ms(audio, origin),
                   stable_ms=ms(stable, origin), sent_ms=ms(sent, origin),
                   audio_end_to_write_ms=ms(sent, audio), transcript_to_write_ms=ms(sent, stable))
        if client == 'codex':
            ack, kind = acks[index]
            if (not sent <= ack <= done or kind != ('started' if mode == 'start' else 'steered')
                    or method != ('turn/start' if mode == 'start' else 'turn/steer')):
                raise InvalidRun('Invalid Codex acknowledgment')
            row['ack_ms'] = ms(ack, origin)
            ready.append(ack)
        elif method != 'user':
            raise InvalidRun('Invalid Claude submission')
        else:
            ready.append(sent)
        rows.append(row)
    if pipes != [t for t, _ in log['pipe']] or len(starts) != len(log['complete']):
        raise InvalidRun('Mismatched writes or completions')
    # Compare raw clock samples, not rounded display values. Bind every
    # observation and acknowledgement to its own non-overlapping turn.
    completed = []
    remaining = iter(log['model'])
    observation = next(remaining, None)
    for turn, (when, (number, outcome)) in enumerate(log['complete'], 1):
        first = starts[turn-1]
        limit = starts[turn] if turn < len(starts) else len(rows)
        opened = log['sent'][first][0]
        next_open = log['sent'][limit][0] if limit < len(rows) else done
        if (number != str(turn) or outcome not in ('weather', 'initial', 'other', 'correct')
                or not max(ready[first:limit]) <= when <= next_open):
            raise InvalidRun('Invalid completion')
        if observation is None or not opened <= observation[0] <= when:
            raise InvalidRun('Missing model observation in completed turn')
        while observation is not None and observation[0] <= when:
            observation = next(remaining, None)
        completed.append(dict(turn=turn, at_ms=ms(when, origin), answer=outcome))
    if observation is not None or log['model'][-1][0] < ready[-1]:
        raise InvalidRun('Model observation outside turn or before final submission')
    final = log['complete'][-1][0]
    correct = (completed[-1]['answer'] == 'correct' and log['answer'][0][1] == ['correct']
               and log['finished'][0][1] == ['0', 'correct'] and log['model'][-1][1] == ['correct'])

    def stale(key):
        return any(t >= log['stable'][-1][0] and v in (['weather'], ['initial']) for t, v in log[key])

    return dict(client=client, late_finals=len(log['lateFinal']), final_correct=correct,
                same_connection=True, turns=len(starts), updates=3-len(starts),
                old_model_after_revision=stale('model'), old_host_after_revision=stale('host'),
                steering_acks=len(log['steered']), claude_receipts=client_receipts(client, log, origin),
                speech=rows, completions=completed, final_write_to_answer_ms=ms(final, log['sent'][-1][0]),
                final_audio_end_to_answer_ms=ms(final, ends[5]))


def score(client, events, actions, natural=False):
    log = defaultdict(list)
    if client not in ('codex', 'claude'):
        raise InvalidRun('Unknown client')
    recognized = {'connect', 'launched', 'ready', 'began', 'partial', 'activity', 'pipe', 'reply',
                  'stable', 'sent', 'waitBegin', 'waitEnd', 'steered', 'answer', 'finished',
                  'model', 'metadata', 'host', 'lateFinal', *(f'end{i}' for i in range(6))}
    if natural:
        if actions:
            raise InvalidRun('Unexpected tool use')
        recognized.update(['end6', 'started', 'complete'])
    for source, tool in [(events, False), (actions, True)]:
        for line in source.splitlines():
            tag, raw, *fields = line.split()
            if tag not in recognized or tool != (tag in ('waitBegin', 'waitEnd')):
                raise InvalidRun('Unexpected event, operation or failed probe')
            t = float(raw)
            if not math.isfinite(t) or t < 0 or (log[tag] and t < log[tag][-1][0]):
                raise InvalidRun('Invalid clock')
            if tag in ('started', 'steered'):
                if log['ack'] and t < log['ack'][-1][0]:
                    raise InvalidRun('Reordered Codex acknowledgements')
                log['ack'].append((t, tag))
            log[tag].append((t, fields))

    def only(tag):
        if len(log[tag]) != 1:
            raise InvalidRun(f'Expected a single {tag} event')
        return log[tag][0][0]

    def ms(end, start):
        return round((end-start)*1000, 2)

    if only('launched') <= 1 or not log['partial'] or not log['activity'] or not log['began']:
        raise InvalidRun('Missing client or recognizer')
    if only('finished') < only('answer') + 1:
        raise InvalidRun('Incomplete post-answer observation')
    if natural:
        return score_natural(client, log, only, ms)
    begin, end = only('waitBegin'), only('waitEnd')
    if not 11 <= end - begin < 14:
        raise InvalidRun('Invalid hold')
    if [text for _, text in log['stable']] != [[s] for s in SPEECH.values()]:
        raise InvalidRun('Transcript error or merged/missing utterance')
    if [info for _, info in log['sent']] != [[method, step] for method, step in zip(
            ['turn/start', 'turn/steer', 'turn/steer'] if client == 'codex' else ['user']*3, SPEECH)]:
        raise InvalidRun('Expected three messages in order with no replacement turn')
    expected_writes = log['sent'][:1] if client == 'codex' else log['sent']
    if [t for t, _ in log['pipe']] != [t for t, _ in expected_writes]:
        raise InvalidRun('Client restarted or missing write')
    if len(log['steered']) != (2 if client == 'codex' else 0):
        raise InvalidRun('Missing steering acknowledgement')
    a, b, c = (t for t, _ in log['stable'])
    first, addition, revision = (t for t, _ in log['sent'])
    done, finish = only('answer'), only('finished')
    order = [only('connect'), only('ready'), only('end0'), a, first, begin, b, addition, c, revision, end,
             done, finish]
    if (sorted(order) != order or not only('end0') < only('end1') <= begin < only('end2')
            < only('end3') < only('end4') < only('end5') < end
            or c <= only('end3') or b >= only('end4') or revision >= end or addition <= begin):
        raise InvalidRun('Updates must arrive while the tool is active')
    if not all(sent <= ack <= done for sent, (ack, _) in zip((addition, revision), log['steered'])):
        raise InvalidRun('Invalid acknowledgement time')
    if (not log['model'] or any(not first <= t <= done for t, _ in log['model'])
            or (log['steered'] and log['steered'][-1][0] > log['model'][-1][0])):
        raise InvalidRun('Missing model observation')
    if log['finished'][0][1][:1] != ['0']:
        raise InvalidRun('Unexpected interruption')
    result = (log['answer'][0][1] == ['correct'] and log['finished'][0][1] == ['0', 'correct']
              and log['model'][-1][1] == ['correct'] and log['model'][-1][0] >= end)

    def stale(key):
        return any(t >= c and v in (['weather'], ['initial']) for t, v in log[key])

    return dict(client=client, late_finals=len(log['lateFinal']), final_correct=result, old_model_after_revision=stale('model'),
                old_host_after_revision=stale('host'), same_connection=True,
                steering_acks=len(log['steered']), claude_receipts=client_receipts(client, log), wait_ms=ms(end, begin),
                addition_audio_end_to_write_ms=ms(addition, only('end2')),
                revision_audio_end_to_write_ms=ms(revision, only('end4')),
                addition_transcript_to_write_ms=ms(addition, b), revision_transcript_to_write_ms=ms(revision, c),
                final_write_to_answer_ms=ms(done, revision), tool_end_to_answer_ms=ms(done, end))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    make = commands.add_parser('audio')
    make.add_argument('folder', type=Path)
    make.add_argument('--gap-ms', type=int, default=500)
    replay = commands.add_parser('run')
    replay.add_argument('probe', type=Path)
    replay.add_argument('client', choices=('codex', 'claude'))
    replay.add_argument('project', type=Path)
    replay.add_argument('--natural', action='store_true', help='Fixed gaps between all phrases. Reject every tool call.')
    replay.add_argument('--session', required=True)
    replay.add_argument('--samples', type=Path, required=True)
    replay.add_argument('--use-account', action='store_true', required=True)
    rescore = commands.add_parser('score')
    rescore.add_argument('client', choices=('codex', 'claude'))
    rescore.add_argument('folder', type=Path)
    args = parser.parse_args()
    if args.command == 'audio':
        audio(args.folder, args.gap_ms)
        return 0
    try:
        folder = run(args) if args.command == 'run' else args.folder
        natural = (folder/'no-tools').is_file()
        actions = folder/'actions'
        value = score(args.client, (folder/'events').read_text(),
                      actions.read_text() if actions.exists() or not natural else '', natural)
        value['gap_ms'] = len(pcm(folder/'gap.wav')) / 48
        add_endpoints(value, folder)
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        reason = str(error) if isinstance(error, InvalidRun) else type(error).__name__
        print(json.dumps(dict(client=args.client, status='incomplete', reason=reason)))
        return 1
    print(json.dumps(value))
    return 0 if value['final_correct'] and not value['old_host_after_revision'] else 1


if __name__ == '__main__':
    sys.exit(main())
