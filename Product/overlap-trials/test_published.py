"""Replay published measurements even if the local Mac has no client installed."""
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest

import rescore

ROOT = Path(__file__).resolve().parent


class PublishedMeasurements(unittest.TestCase):
    def test_all_planned_runs(self):
        source = json.loads((ROOT/'observations.json').read_text())
        self.assertEqual(source['runs_per_client'], 5)
        hashes = json.loads((ROOT/'builds.json').read_text())['warm_turns']
        self.assertEqual(source['sha256']['BenchProbe'], hashes['probe_sha256'])
        self.assertEqual(source['sha256']['virtual-board'], hashes['board_sha256'])
        rows = list(rescore.evaluate(source))
        self.assertEqual(rescore.summary(rows, 5), json.loads((ROOT/'summary.json').read_text()))
        stream = io.StringIO()
        rescore.write_csv(rows, stream)
        self.assertEqual(stream.getvalue(), (ROOT/'scores.csv').read_text())
        self.assertEqual({r['trial'] for r in csv.DictReader(stream.getvalue().splitlines())}, set(source['trials']))

    def test_correction_history_cannot_hide_a_restoration(self):
        folder = ROOT.parent/'strategy-interrupt'
        for client in ('claude', 'codex'):
            for mode in ('combined', 'revision'):
                stem = folder/'results'/f'{client}-{mode}'
                result = subprocess.run([sys.executable, '-B', folder/'score.py', stem.with_suffix('.json')],
                                        capture_output=True, text=True)
                rows = json.loads(result.stdout)
                self.assertEqual(rows, json.loads(Path(str(stem)+'-summary.json').read_text()))
                self.assertEqual(result.returncode, int(not all(r['passed'] for r in rows)))
                for row in rows:
                    if row['restored']:
                        self.assertEqual(row['hits'], ['日报', '日报', '月报'])
                        self.assertFalse(row['stopped_before_click'])
                        self.assertFalse(row['passed'])
                    if row['resolved']:
                        self.assertFalse(row['old_after_onset'])
