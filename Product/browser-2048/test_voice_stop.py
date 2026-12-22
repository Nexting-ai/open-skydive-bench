"""Re-score published traces and test failure handling without browser or audio."""
import json
from pathlib import Path
import unittest

from score import Invalid, read
from voice_stop import measure, report

RESULTS = Path(__file__).resolve().parent/'voice-stop-results'


class VoiceStop(unittest.TestCase):
    def setUp(self):
        trial = RESULTS/'voice-stop01'
        self.voice = read(trial/'voice.jsonl')
        self.bridge = read(trial/'bridge.jsonl')
        self.out = {}

    def test_frozen_summary(self):
        actual = report(RESULTS)
        self.assertEqual(actual, json.loads((RESULTS/'summary.json').read_text()))
        self.assertEqual(actual['summary']['passed'], 5)
        self.assertTrue(all(row['recognized_stop'] for row in actual['trials'].values()))
        self.assertEqual(report(RESULTS/'missing')['summary']['failed'], 5)

    def test_already_dispatched_key_is_not_a_new_action(self):
        measure(self.voice, self.bridge, self.out)
        self.assertEqual(self.out['dispatches_after_onset'], 0)
        self.assertEqual(self.out['replies_after_onset'], 1)
        self.assertGreater(self.out['onset_to_recognized_stop_ms'], self.out['onset_to_cancelled_ms'])

    def test_voice_activity_and_recognition_are_separate(self):
        self.voice = [v for v in self.voice if v['event'] != 'recognizedStop']
        measure(self.voice, self.bridge, self.out)
        self.assertFalse(self.out['recognized_stop'])
        self.assertIsNone(self.out['onset_to_recognized_stop_ms'])
        self.voice = [v for v in self.voice if v['event'] != 'activity']
        with self.assertRaises(Invalid):
            measure(self.voice, self.bridge, self.out)

    def test_old_dispatch_after_detection_fails(self):
        self.bridge.insert(-2, dict(event='dispatch', at=self.bridge[-2]['at'], key='right'))
        with self.assertRaisesRegex(Invalid, 'dispatch after activity'):
            measure(self.voice, self.bridge, self.out)
        self.assertEqual(self.out['dispatches_after_activity'], 1)

    def test_wrong_trigger_and_missed_delivery(self):
        packet = next(v for v in self.voice if v['event'] == 'firstPacket')
        packet['at'] += .03
        with self.assertRaisesRegex(Invalid, 'packet timing'):
            measure(self.voice, self.bridge, self.out)
        start = next(v for v in self.voice if v['event'] == 'audioStart')
        start['at'] -= .03
        with self.assertRaisesRegex(Invalid, 'invalid onset'):
            measure(self.voice, self.bridge, self.out)

    def test_incomplete_or_untrusted(self):
        with self.assertRaises(Invalid):
            measure(self.voice, self.bridge[:-1], self.out)
        self.bridge[4]['trusted'] = False
        with self.assertRaises(Invalid):
            measure(self.voice, self.bridge, self.out)


if __name__ == '__main__':
    unittest.main()
