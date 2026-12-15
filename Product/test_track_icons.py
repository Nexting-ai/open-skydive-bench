import base64
import json
import math
import struct
import subprocess
import unittest
import zlib
from unittest.mock import patch

import track_icons as bench


class TrackingTests(unittest.TestCase):
    def test_fixture_pixels_and_wire_format(self):
        for frame in bench.scenes():
            request = json.loads(frame.request())
            left, top = frame.tiles[0][:2]
            if frame.case == 'select':
                self.assertEqual(request['region'], [left/frame.width, top/frame.height,
                                                     frame.size/frame.width, frame.size/frame.height])
                previous = left, top
            else:
                self.assertEqual(set(request), {'png'})
                self.assertEqual(frame.tiles[1][:2], previous)
                self.assertNotEqual(frame.tiles[1][2], frame.icon)
                if frame.case == 'move':
                    previous = left, top
            png = base64.b64decode(request['png'], validate=True)
            self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
            width, height = struct.unpack_from('>II', png, 16)
            self.assertEqual((width, height), (frame.width, frame.height))
            length = struct.unpack_from('>I', png, 33)[0]
            data = zlib.decompress(png[41:41+length])
            self.assertEqual(len(data), height * (width+1))

            # Recover glyphs at tile centers independently of the generator's labels.
            def pixel(x, y):
                return data[y * (width+1) + 1 + x]

            matches = []
            for x, y, *_ in frame.tiles:
                face = pixel(x, y)
                mask = tuple(''.join('#' if pixel(x + i * frame.scale, y + j * frame.scale)
                                     != face else '.' for i in range(1, 8)) for j in range(1, 8))
                if mask == bench.ICONS[frame.icon]:
                    matches.append((x, y))
            if frame.case in ('move', 'select'):
                self.assertEqual(matches, [(left, top)])
            else:
                self.assertEqual(len(matches), 0 if frame.case == 'missing' else 2)

    def test_stale_coordinates_stops_and_accuracy(self):
        rows, stale = [], []
        for frame in bench.scenes():
            left, top = frame.tiles[0][:2]
            point = dict(x=(left+frame.size/2)/frame.width, y=(top+frame.size/2)/frame.height, ms=3)
            if frame.case != 'select':
                stop = dict(stop='ambiguous', ms=1)
                rows.append(bench.score(frame, point if frame.case == 'move' else stop))
                stale.append(bench.score(frame, last))
                if frame.case == 'move':
                    self.assertEqual(bench.score(frame, stop)['result'], 'miss')
                else:
                    self.assertEqual(bench.score(frame, point)['result'], 'misclick')
            if frame.case in ('move', 'select'):
                last = point
        report = bench.summarize(rows)
        self.assertEqual((report['frames'], report['hits'], report['safe_stops']), (120, 84, 36))
        self.assertEqual(report['visible_accuracy_pct'], 100)
        self.assertEqual(bench.summarize(stale)['misclicks'], 120)
        self.assertEqual(bench.latency([{'ms': i} for i in range(1, 21)]),
                         {'median_ms': 10.5, 'p95_ms': 19})

    def test_wrong_or_invalid_decisions(self):
        frame = next(frame for frame in bench.scenes() if frame.case == 'move')
        left, top = frame.tiles[0][:2]
        edge = dict(ms=1, x=(left+frame.size)/frame.width, y=top/frame.height)
        self.assertEqual(bench.score(frame, edge)['result'], 'misclick')
        for malformed in [dict(ms=1), dict(edge, stop='both'), dict(edge, x=1.1), dict(edge, y=True),
                          dict(edge, ms=-1), dict(edge, x=math.nan), dict(edge, ms=math.inf)]:
            with self.assertRaises(ValueError):
                bench.score(frame, malformed)

    def test_missing_replies_or_probe_failure_abort_the_run(self):
        for code, stdout in [(0, ''), (1, 'failed')]:
            with patch.object(bench.subprocess, 'run', return_value=subprocess.CompletedProcess(
                    ['probe'], code, stdout=stdout)), self.assertRaises(ValueError):
                bench.run('probe')


if __name__ == '__main__':
    unittest.main()
