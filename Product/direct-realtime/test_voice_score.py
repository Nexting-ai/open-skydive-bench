"""Offline synthetic traces. No speech, network, credentials or system input."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import voice_score


def trace(source='provider', model='fixture', delays=(210, 170, 171, 100)):
    rows = [dict(event='start', at=0, source=source, model=model)]
    for i, (direction, delay) in enumerate(zip(('right', 'down', 'up', 'left'), delays), 1):
        at = i * 3000
        rows.extend([dict(event='speech', id=i, at=at-1000, expected=direction),
                     dict(event='end_audio', id=i, at=at),
                     dict(event='request', id=i, at=at+10),
                     dict(event='decision', id=i, at=at+40, key=direction),
                     dict(event='hit', id=i, at=at+delay, key=direction)])
    return rows + [dict(event='end', at=15000)]


class SpokenTurns(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'voice.jsonl'

    def write(self, rows, name='voice.jsonl'):
        file = self.path.with_name(name)
        file.write_text(''.join(json.dumps(row)+'\n' for row in rows), encoding='utf-8')
        return file

    def test_each_turn_and_overall_warm_budget(self):
        for source in ['provider', 'local-asr', 'claude-asr', 'codex-asr', 'loopback']:
            with self.subTest(source=source):
                r = voice_score.score(self.write(trace(source)))
                self.assertTrue(r['ok'], r)
                self.assertEqual(r['source'], source)
                self.assertEqual(r['first']['end_audio_to_hit_ms']['median'], 210)
                self.assertEqual([t['within_170_ms'] for t in r['by_turn']], [0, 1, 0, 1])
                warm = r['warm']
                self.assertEqual((warm['attempts'], warm['hits'], warm['within_170_ms']), (3, 3, 2))
                self.assertEqual(warm['rate_170'], 2/3)
                self.assertEqual(warm['end_audio_to_request_ms']['median'], 10)
                self.assertEqual(warm['request_to_decision_ms']['median'], 30)
                self.assertEqual(warm['decision_to_hit_ms']['median'], 130)
                self.assertEqual(warm['end_audio_to_hit_ms']['p95'], 171)

    def test_fractional_timestamps_at_budget_boundary(self):
        rows = trace()
        for i, value in enumerate([3500.1, 4010.1, 4020.1, 4050.1, 4180.1], 6):
            rows[i]['at'] = value
        r = voice_score.score(self.write(rows))
        self.assertEqual(r['by_turn'][1]['within_170_ms'], 1)
        rows[10]['at'] = 4180.100001
        self.assertEqual(voice_score.score(self.write(rows))['by_turn'][1]['within_170_ms'], 0)

    def test_wrong_decision_or_wrong_click_gets_no_credit(self):
        for i, label in [(9, 'wrong_decision'), (10, 'wrong_hit')]:
            rows = trace()
            rows[i]['key'] = 'left'
            r = voice_score.score(self.write(rows))
            self.assertFalse(r['ok'])
            self.assertEqual(r['warm']['outcomes'], {label: 1, 'correct': 2})
            self.assertEqual(r['warm']['end_audio_to_hit_ms']['n'], 2)
            self.assertEqual(r['warm']['rate_170'], 1/3)
        rows = trace()[:10]
        rows[-1]['key'] = 'miss'
        rows.append(dict(event='error', at=6100, reason='wrong_target'))
        r = voice_score.score(self.write(rows))
        self.assertEqual(r['warm']['outcomes'], {'wrong_decision': 1, 'missing': 2})

    def test_timeout_and_missing_turns_stay_in_denominator(self):
        first = self.write(trace('codex-asr'))
        second = self.write(trace('codex-asr')[:14] + [
            dict(event='error', at=12000, reason='decision_timeout')], 'timeout.jsonl')
        r = voice_score.score([first, second])
        self.assertFalse(r['ok'])
        self.assertEqual((r['completed_sessions'], r['sessions']), (1, 2))
        self.assertEqual(r['warm']['outcomes'], dict(correct=4, timeout=1, missing=1))
        self.assertEqual(r['warm']['rate_170'], 3/6)
        self.assertEqual(r['trials'][1]['turns'][2]['end_audio_to_request_ms'], 10)
        self.assertNotIn('end_audio_to_hit_ms', r['trials'][1]['turns'][2])
        self.assertEqual(r['by_turn'][3]['rate_170'], 1/2)
        r = voice_score.score(self.write(trace()[:6]))
        self.assertFalse(r['ok'])
        self.assertEqual(r['first']['hits'], 1)
        self.assertEqual(r['warm']['outcomes'], dict(missing=3))

    def test_early_hit_cannot_score_as_fast(self):
        rows = trace()
        early = rows[:7]+rows[8:11]
        for i, row in enumerate(early[7:]):
            row['at'] = 5600+i
        r = voice_score.score(self.write(early + [dict(event='error', at=5900, reason='early')]))
        self.assertFalse(r['ok'])
        self.assertEqual(r['warm']['outcomes'], dict(early_hit=1, missing=2))
        self.assertEqual(r['warm']['within_170_ms'], 0)

    def test_reject_mixed_or_repeated_traces(self):
        first = self.write(trace())
        float_copy = [dict(row, at=float(row['at'])) for row in trace()]
        for other in [float_copy, trace('local-asr'), trace('loopback'), trace('codex-asr'),
                      trace(model='other'), trace()]:
            r = voice_score.score([first, self.write(other, 'other.jsonl')])
            self.assertFalse(r['ok'])
            self.assertNotIn('warm', r)
        rows = trace()
        for bad in [rows+rows, rows[:10]+rows, rows[:7]+rows[8:], rows+rows[-1:], rows[:-1]]:
            self.assertFalse(voice_score.score(self.write(bad))['ok'])

    def test_reject_invalid_clock_id_field_type_or_direction(self):
        for i, change in [(0, dict(source='unknown')), (0, dict(at=1)), (0, dict(model='  ')),
                          (1, dict(id=True)), (2, dict(at=2000)), (2, dict(at=1)),
                          (3, dict(at=float('nan'))), (4, dict(at=True)), (6, dict(expected='right')),
                          (8, dict(id=1)), (9, dict(key='?')), (10, dict(ok=False)),
                          (-1, dict(at=float('inf'))), (-1, dict(at=10500))]:
            with self.subTest(change=change):
                rows = trace()
                rows[i].update(change)
                self.assertFalse(voice_score.score(self.write(rows))['ok'])
        path = self.write(trace())
        path.write_text(path.read_text().replace('"at": 0', '"at": 1, "at": 0', 1))
        self.assertFalse(voice_score.score(path)['ok'])

    def test_cli_nonzero_on_error_and_no_silent_drops(self):
        first = self.write(trace())
        other = self.write(trace(delays=(300, 120, 180, 220)), 'other.jsonl')
        for files, status in [([first, other], 0), ([other, other], 1), ([first, other.parent/'absent'], 1)]:
            proc = subprocess.run([sys.executable, '-B', voice_score.__file__, *files], capture_output=True)
            self.assertEqual(proc.returncode, status)
            result = json.loads(proc.stdout)
            self.assertEqual(len(result['trials']), 2)
            self.assertEqual(result['ok'], status == 0)


if __name__ == '__main__':
    unittest.main()
