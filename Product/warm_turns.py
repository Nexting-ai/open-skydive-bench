"""Replay four spoken tasks and three text controls on one dedicated live connection."""
import argparse
import base64
from collections import defaultdict
import csv
import json
import math
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import uuid
import wave

HERE = Path(__file__).resolve().parent
TARGETS = [('每日新闻', 1), ('天气预报', 3), ('体育新闻', 0), ('电影推荐', 2)]
BINDING_SECONDS = 45  # VoiceBindings.lifetime, counted from the model tool call.


def write_clip(path, data):
    with wave.open(str(path), 'wb') as audio:
        audio.setparams((1, 2, 24000, 0, 'NONE', ''))
        audio.writeframes(data)


def make_audio(folder):
    folder.mkdir(mode=0o700)
    write_clip(folder/'0.wav', bytes(48000))
    for turn, (title, _) in enumerate(TARGETS, 1):
        source = folder/f'{turn}.aiff'
        raw = folder/f'{turn}-raw.wav'
        subprocess.run(['say', '-v', 'Tingting', '-r', '185', '-o', str(source), '勾选' + title],
                       check=True, timeout=20)
        subprocess.run(['afconvert', '-f', 'WAVE', '-d', 'LEI16@24000', '-c', '1', source, raw],
                       check=True, timeout=20)
        with wave.open(str(raw)) as audio:
            if audio.getparams()[:3] != (1, 2, 24000):
                raise ValueError('Invalid converted audio')
            data = audio.readframes(audio.getnframes())
        end = len(data)
        while end and abs(struct.unpack_from('<h', data, end-2)[0]) <= 800:
            end -= 2
        if end <= 10000:
            raise ValueError('Missing synthesized speech')
        write_clip(folder/f'{turn}.wav', data[:end])


def prepare(probe, folder, samples, continuation, between_ms=0, background=False):
    if not 0 <= between_ms <= 3000:
        raise ValueError('Inter-utterance silence must be 0–3000 ms')
    if (probe.parent/'virtual-board').read_bytes() != (HERE/'virtual-board').read_bytes():
        raise ValueError('Rebuild with ./check-product --build-warm')
    folder.mkdir(mode=0o700)
    if samples is None:
        samples = folder/'stimuli'
        make_audio(samples)
    for number in range(5):
        clip = samples/f'{number}.wav'
        with wave.open(str(clip)) as audio:
            if audio.getparams()[:3] != (1, 2, 24000) or not 0 < audio.getnframes() <= 240000:
                raise ValueError('Expected a short mono 24 kHz PCM16 clip')
            if number == 0 and audio.readframes(audio.getnframes()) != bytes(48000):
                raise ValueError('Expected one second of leading silence')
            samples_pcm = audio.readframes(audio.getnframes()) if number >= 2 and between_ms else None
        dest = folder/clip.name
        if samples_pcm is not None:
            write_clip(dest, bytes(48 * between_ms) + samples_pcm)
        else:
            shutil.copyfile(clip, dest)
    (folder/'between-ms').write_text(str(between_ms))
    shutil.copy2(probe, folder/'BenchProbe')
    shutil.copy2(HERE/'virtual-board', folder/'virtual-board')
    for flag in ('natural', 'policy', 'warm-turns'):
        (folder/flag).touch()
    if continuation:
        (folder/'continuation').touch()
    if background:
        (folder/'background').touch()
    (folder/'checks.json').write_text(json.dumps([False] * 6))
    board = runpy.run_path(str(folder/'virtual-board'))
    for mask in range(64):
        image = board['policy_image'](mask)
        (folder/f'first-{mask}.png').write_bytes(base64.b64decode(image['data'], validate=True))


def run(args):
    root = args.project.resolve(strict=True)
    folder = root/'warm'
    probe = args.probe.resolve(strict=True)
    prepare(probe, folder, args.samples, args.continuation, args.between_ms, args.background)
    env = dict(os.environ, OPENSKY_BENCH_QUICK='1', OPENSKY_BENCH_FIRST='1')
    with (folder/'events').open('x') as events, (folder/'errors').open('x') as errors:
        subprocess.run([probe, '--warm-turns', args.client, args.session, folder], check=True, cwd=root,
                       stdout=events, stderr=errors, env=env, timeout=500)
    return folder


JOB_COLUMNS = ['tool_to_pending_ms', 'pending_to_status_ms', 'pending_to_job_ready_ms',
               'job_ready_to_verified_ms', 'verified_to_completion_ms']


def unpack_jobs(actions):
    # Pending and readyJob use the child clock. The client often asks for
    # status after completion. The log is in read order, not timestamp order.
    rows = [line.split() for line in actions.splitlines() if line.strip()]
    simplified, jobs, seen = [], [], set()
    while rows:
        group, rows = rows[:6], rows[6:]
        if [item[0] for item in group] != ['opensky_act', 'pending', 'opensky_status',
                                           'readyJob', 'clicked', 'verified']:
            raise ValueError('Expected a complete background operation')
        first, pending, status, ready, hit, verified = group
        if len(hit) != 4:
            raise ValueError('Malformed background hit')
        job_id = pending[-1]
        if str(uuid.UUID(job_id)).upper() != job_id or job_id in seen:
            raise ValueError('Invalid or repeated job ID')
        seen.add(job_id)
        records = [pending, status, ready]
        if rows and rows[0][0] == 'opensky_stop':
            records.append(rows.pop(0))
        if any(len(item) != 3 or item[2] != job_id for item in records):
            raise ValueError('Mismatched background job')
        jobs.append((int(hit[1]), *(float(item[1]) for item in records)))
        simplified.extend(' '.join(line) for line in [first, hit, verified])
    return jobs, '\n'.join(simplified)


def score(client, events, actions, continuation=False, background=False):
    if background:
        jobs, actions = unpack_jobs(actions)
    times = defaultdict(list)
    hits = defaultdict(list)
    local_hits = []
    transcripts = {}
    process = []
    text_ok = []
    known = {'connect', 'ready', 'end0', 'attached', 'pipe', 'reply', 'opensky_act', 'verified', 'launched'}
    known.update(f'done{i}' for i in range(1, 8))
    known.update(f'text{i}' for i in range(5, 8))
    known.update(f'{name}{i}' for name in ('stable', 'end', 'local', 'localVerified') for i in range(1, 5))
    device_tags = ('opensky_act', 'clicked', 'verified')
    event_lines = events.splitlines()
    for number, line in enumerate(event_lines + actions.splitlines()):
        row = line.split()
        if not row:
            continue
        tag, *fields = row
        if (tag in device_tags) != (number >= len(event_lines)):
            raise ValueError('Event recorded by wrong source')
        if tag == 'transcript':
            turn = int(fields[0])
            if turn in transcripts:
                raise ValueError('Duplicate transcript')
            transcripts[turn] = ''.join(fields[1:])
        elif tag == 'clicked':
            turn, tick, index = fields
            hits[int(turn)].append((float(tick), int(index)))
        elif tag == 'issued':
            tick, x, y = map(float, fields)
            index = next((i for i in range(6) if 48 <= x*512 < 80 and 48 <= y*512 - i*72 < 80), None)
            local_hits.append((tick, index))
        elif tag == 'sameProcess':
            process.append(fields)
        elif tag == 'textOK':
            text_ok.append(fields)
        elif tag not in known:
            raise ValueError('Failed or unexpected operation')
        else:
            value, = fields
            if not math.isfinite(float(value)):
                raise ValueError('Non-finite event timestamp')
            times[tag].append(float(value))

    def one(tag):
        value, = times[tag]
        return value

    def ms(end, start):
        return round((end-start)*1000, 2)

    def ordered(*ticks):
        if not all(math.isfinite(t) and t >= 0 for t in ticks) or list(ticks) != sorted(ticks):
            raise ValueError('Invalid timestamp order')

    def check_device(start, hit, ready):
        # PolicyBoard always waits 30 ms to issue input and 17 ms to expose the
        # changed state. Allow one microsecond for roundoff between clocks.
        if hit - start < 0.030 - 1e-6 or ready - hit < 0.017 - 1e-6:
            raise ValueError('Impossible device latency')

    local = [i for i in range(1, 5) if times[f'local{i}']]
    count = 4-len(local)
    if background and len(jobs) != count:
        raise ValueError('Missing or extra job')
    if local != [i for i in range(1, 5) if times[f'localVerified{i}']]:
        raise ValueError('Unverified local action')
    if local and (not continuation or 1 in local):
        raise ValueError('Unexpected local execution')
    if (process != [['true', str(count+3), '0']] or not 1 < one('launched') < math.inf
            or text_ok != [[str(i), 'true'] for i in range(5, 8)]
            or len(times['pipe']) != count+3 or len(times['opensky_act']) != count
            or len(times['attached']) != count or len(times['verified']) != count
            or len(local_hits) != len(local) or sum(map(len, hits.values())) != count
            or set(transcripts) != {1, 2, 3, 4}):
        raise ValueError('Incomplete session, reconnect or unexpected action')
    previous = one('end0')
    ordered(one('connect'), one('ready'), previous)
    rows = []
    model_index = 0
    binding_deadline = None
    for turn, (target, expected) in enumerate(TARGETS, 1):
        end, stable, done = one(f'end{turn}'), one(f'stable{turn}'), one(f'done{turn}')
        extra = [None] * len(JOB_COLUMNS) if background else []
        if turn in local:
            hit, index = local_hits[local.index(turn)]
            selected = one(f'local{turn}')
            ordered(previous, end, stable, selected, hit, one(f'localVerified{turn}'), done)
            check_device(selected, hit, one(f'localVerified{turn}'))
            if binding_deadline is None or selected >= binding_deadline:
                raise ValueError('Expired local binding')
            route, send, request, execution = 'local', None, None, ms(hit, stable)
        else:
            attached = times['attached'][model_index]
            pipe = times['pipe'][model_index]
            tool = times['opensky_act'][model_index]
            verified = times['verified'][model_index]
            (hit, index), = hits[turn]
            ordered(previous, end, stable, attached, pipe, tool, hit, verified, done)
            if tool - attached >= 30:
                raise ValueError('Expired ticket')
            binding_deadline = tool + BINDING_SECONDS
            if background:
                step, pending, status, ready, *stop = jobs[model_index]
                if turn != step:
                    raise ValueError('Wrong job turn')
                ordered(tool, pending, hit, ready, verified, *stop, done)
                ordered(pending, status, verified)
                check_device(pending, hit, ready)
                extra = [ms(pending, tool), ms(status, pending), ms(ready, pending),
                         ms(verified, ready), ms(done, verified)]
            else:
                check_device(tool, hit, verified)
            model_index += 1
            route, send, request, execution = 'model', ms(pipe, stable), ms(tool, pipe), ms(hit, tool)
        if (index != expected or transcripts[turn].rstrip('。.!！') != '勾选' + target
                or done-end >= 55):
            raise ValueError(f'Wrong transcript, hit or timeout on turn {turn}')
        rows.append([client, 'voice', turn, target, route, ms(stable, end), send, request,
                     execution, ms(hit, end), ms(done, end), None] + extra)
        previous = done
    for turn in range(5, 8):
        start, pipe, done = one(f'text{turn}'), times['pipe'][model_index], one(f'done{turn}')
        ordered(previous, start, pipe, done)
        if done - start >= 55:
            raise ValueError('Text turn timed out')
        delta = next((tick for tick in times['reply'] if pipe <= tick <= done), None)
        rows.append([client, 'text', turn-4, '', 'model', None, ms(pipe, start), None,
                     None, None, ms(done, start), ms(delta, pipe) if delta is not None else None]
                    + ([None] * len(JOB_COLUMNS) if background else []))
        previous = done
        model_index += 1
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    audio = commands.add_parser('audio')
    audio.add_argument('output', type=Path)
    replay = commands.add_parser('run')
    replay.add_argument('probe', type=Path)
    replay.add_argument('client', choices=('codex', 'claude'))
    replay.add_argument('project', type=Path)
    replay.add_argument('--session', required=True)
    replay.add_argument('--use-account', action='store_true', required=True)
    replay.add_argument('--samples', type=Path)
    replay.add_argument('--between-ms', type=int, default=0,
                        help='Extra silence before clips 2–4 after the previous turn completes (0–3000)')
    replay.add_argument('--continuation', action='store_true')
    replay.add_argument('--background', action='store_true',
                        help='Require a background checkbox job and matching status call on every model action')
    rescore = commands.add_parser('score')
    rescore.add_argument('client', choices=('codex', 'claude'))
    rescore.add_argument('folder', type=Path)
    args = parser.parse_args()
    if args.command == 'audio':
        make_audio(args.output)
        return
    folder = run(args) if args.command == 'run' else args.folder
    background = (folder/'background').is_file()
    rows = score(args.client, (folder/'events').read_text(), (folder/'actions').read_text(),
                 (folder/'continuation').is_file(), background)
    writer = csv.writer(sys.stdout, lineterminator='\n')
    writer.writerow(['client', 'mode', 'turn', 'target', 'route', 'audio_end_to_transcript_ms',
                     'ready_input_to_pipe_ms', 'pipe_to_tool_ms', 'tool_or_local_transcript_to_hit_ms',
                     'audio_end_to_hit_ms', 'input_end_to_completion_ms', 'pipe_to_text_delta_ms']
                    + (JOB_COLUMNS if background else []))
    writer.writerows(rows)


if __name__ == '__main__':
    main()
