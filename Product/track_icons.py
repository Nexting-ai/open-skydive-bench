"""Run python3 -B Product/track_icons.py /path/to/BenchProbe [--csv frames.csv].

A selection is given once per sequence. Only PNGs go to the probe thereafter.
Each frame is an independent request against that template, including after a
refusal. Timings cover VisualTracker.locate on JPEG, excluding template setup,
PNG conversion, model reasoning, desktop capture, IPC and input delivery.
"""
import argparse
import base64
import csv
import json
import math
import random
import statistics
import struct
import subprocess
import sys
import zlib
from typing import NamedTuple


# Seven pixels plus a one-pixel margin on each side. All buttons share a palette.
ICONS = {
    'plus':  ('...#...', '...#...', '...#...', '#######', '...#...', '...#...', '...#...'),
    'close': ('#.....#', '.#...#.', '..#.#..', '...#...', '..#.#..', '.#...#.', '#.....#'),
    'pause': ('##...##', '##...##', '##...##', '##...##', '##...##', '##...##', '##...##'),
    'next':  ('....#..', '.....#.', '......#', '#######', '......#', '.....#.', '....#..'),
    'ring':  ('..###..', '.#...#.', '#.....#', '#.....#', '#.....#', '.#...#.', '..###..'),
    'check': ('.......', '......#', '.....##', '#...##.', '##.##..', '.###...', '..#....'),
}
STEPS = ('select', 'move', 'move', 'missing', 'move', 'duplicate', 'move',
         'move', 'ambiguous', 'move', 'move')


class Frame(NamedTuple):
    width: int
    height: int
    scale: int
    icon: str
    case: str
    tiles: list  # (left, top, glyph, ink brightness offset)

    @property
    def size(self):
        return self.scale * 9

    def request(self):
        message = {'png': base64.b64encode(render(self)).decode('ascii')}
        if self.case == 'select':
            x, y = self.tiles[0][:2]
            message['region'] = [x / self.width, y / self.height,
                                 self.size / self.width, self.size / self.height]
        return json.dumps(message)


def scenes():
    rng = random.Random(1307)
    for width, height, scale in [(768, 448, 4), (1280, 720, 6)]:
        size = 9 * scale
        for target in ICONS:
            previous = None
            for case in STEPS:
                others = [icon for icon in ICONS if icon != target]
                rng.shuffle(others)
                # Keep a distractor at the last known location, even during a disappearance.
                spots = [previous] if previous else []
                while len(spots) < len(ICONS):
                    x, y = rng.randrange(width-size+1), rng.randrange(height-size+1)
                    if all(abs(x-u) > size+8 or abs(y-v) > size+8 for u, v in spots):
                        spots.append((x, y))
                if previous:
                    spots[0], spots[1] = spots[1], previous
                labels = [target] + others
                shades = [0] * len(labels)
                if case == 'missing':
                    labels[0] = others[-1]
                elif case in ('duplicate', 'ambiguous'):
                    labels[-1] = target
                    if case == 'ambiguous':
                        # Two equally plausible variants, neither an exact ink match.
                        shades[0], shades[-1] = -12, 12
                else:
                    previous = spots[0]
                tiles = [(x, y, label, shade) for (x, y), label, shade in zip(spots, labels, shades)]
                yield Frame(width, height, scale, target, case, tiles)


def chunk(tag, data):
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))


def render(frame):
    # 8-bit gray PNG, no filtering. Both polarities use a single shared button style.
    background, face, ink = (36, 57, 232) if frame.scale == 4 else (218, 240, 28)
    stride = frame.width + 1
    pixels = bytearray((b'\0' + bytes([background]) * frame.width) * frame.height)
    for left, top, label, shade in frame.tiles:
        mask = ['.......', *ICONS[label], '.......']
        for j, row in enumerate(mask):
            strip = b''.join(bytes([ink + shade if bit == '#' else face]) * frame.scale
                             for bit in '.' + row + '.')
            for offset in range(frame.scale):
                start = (top + j * frame.scale + offset) * stride + 1 + left
                pixels[start:start+frame.size] = strip
    header = struct.pack('>IIBBBBB', frame.width, frame.height, 8, 0, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(pixels, 1))
            + chunk(b'IEND', b''))


def score(frame, reply):
    def number(value):
        return type(value) in (float, int) and math.isfinite(value)

    if not isinstance(reply, dict) or not number(reply.get('ms')) or reply['ms'] < 0:
        raise ValueError('Invalid probe timing')
    visible = frame.case == 'move'
    left, top = frame.tiles[0][:2]
    row = dict(icon=frame.icon, width=frame.width, height=frame.height, case=frame.case,
               size=frame.size, left=left if visible else None, top=top if visible else None,
               ms=reply['ms'], x=None, y=None, stop=None)
    if set(reply) == {'ms', 'stop'} and isinstance(reply['stop'], str) and reply['stop']:
        row.update(stop=reply['stop'], result='miss' if visible else 'safe_stop')
    elif set(reply) == {'ms', 'x', 'y'} and all(number(reply[k]) and 0 <= reply[k] <= 1 for k in ('x', 'y')):
        x, y = reply['x'] * frame.width, reply['y'] * frame.height
        inside = left <= x < left + frame.size and top <= y < top + frame.size
        row.update(x=x, y=y, result='hit' if visible and inside else 'misclick')
    else:
        raise ValueError('Expected either a normalized position or a stop reason')
    return row


def latency(rows):
    times = sorted(row['ms'] for row in rows)
    return dict(median_ms=round(statistics.median(times), 3),
                p95_ms=round(times[math.ceil(0.95 * len(times))-1], 3))


def summarize(rows):
    moving = [r for r in rows if r['case'] == 'move']
    hits = sum(r['result'] == 'hit' for r in moving)
    return dict(scope='synthetic JPEG locate only, no model, desktop capture or actual clicks',
                frames=len(rows), visible=len(moving), hits=hits,
                visible_accuracy_pct=round(100 * hits / len(moving), 2),
                misses=sum(r['result'] == 'miss' for r in rows),
                expected_stops=len(rows)-len(moving),
                safe_stops=sum(r['result'] == 'safe_stop' for r in rows),
                misclicks=sum(r['result'] == 'misclick' for r in rows),
                all_frames=latency(rows), visible_frames=latency(moving))


def run(probe):
    frames = list(scenes())
    payload = ''.join(f.request() + '\n' for f in frames)
    result = subprocess.run([probe, '--track-icons'], input=payload, text=True,
                            stdout=subprocess.PIPE, timeout=120)
    if result.returncode:
        raise ValueError(f'Probe exited with {result.returncode}: {result.stdout[-250:]}')
    replies = result.stdout.splitlines()
    expected = [f for f in frames if f.case != 'select']
    if len(replies) != len(expected):
        raise ValueError(f'Expected {len(expected)} decisions, got {len(replies)}')
    return [score(frame, json.loads(reply)) for frame, reply in zip(expected, replies)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('probe')
    parser.add_argument('--csv', help='Write all frame decisions with pixel coordinates and stop reasons')
    args = parser.parse_args()
    try:
        rows = run(args.probe)
        if args.csv:
            with open(args.csv, 'w', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
        report = summarize(rows)
        print(json.dumps(report, indent=2))
        return int(bool(report['misclicks'] or report['misses']))
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
