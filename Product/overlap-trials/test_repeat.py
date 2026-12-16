import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import export
import rescore

# Durations for the published serial clips, including 800 ms before 2–4.
DURATIONS = [1, 33872/24000, 52104/24000, 52102/24000, 53183/24000]


def reference():
    data = json.loads((rescore.HERE.parent/'strategy-results/observations.json').read_text())
    return dict(runs_per_client=1, durations_s=DURATIONS, trials={
        f'{client}-run01': dict(checked='111100', data=data[f'{client}-paceEnd'])
        for client in rescore.CLIENTS})


def synthetic(data, *, launch=-.010, ready=.051, hit=.130):
    """Synthetic timing for turn 2 only. Keep all other controls in the recorded trial."""
    lines = data['events'].splitlines()
    end = float(next(line.split()[1] for line in lines if line.startswith('end2 ')))
    events = []
    for line in lines:
        key = line.split()[0]
        if key == 'frame2':
            # The probe prints both timestamps on delivery after opening.
            events.append(f'prefetch2 {end+launch}')
            line = f'frame2 {end+ready}'
        elif key == 'granted2':
            line = f'granted2 {end+.087}'
        elif key == 'issued' and not any(s.startswith('issued ') for s in events):
            line = f'issued {end+hit} 0.125 0.546875'
        events.append(line)
    data['events'] = '\n'.join(events)+'\n'


class RepeatTrials(unittest.TestCase):
    def test_serial_controls_are_still_counted(self):
        archive = reference()
        rows = list(rescore.evaluate(archive))
        self.assertEqual(len(rows), 8)
        stats = rescore.summary(rows, 1)
        self.assertEqual(stats['claude']['followups']['prefetched'], 0)
        self.assertEqual(stats['codex']['followups']['median_ms'], 189.534)
        self.assertEqual(stats['claude']['followups']['p95_ms'], 191.493)
        self.assertEqual(stats['claude']['all_three_within_170'], 0)
        buf = io.StringIO()
        rescore.write_csv(rows, buf)
        self.assertEqual(len(buf.getvalue().splitlines()), 9)

    def test_ready_before_and_after_final_and_no_rounded_pass(self):
        for ready, launch, hit, overlap, within in [
            (.051, -.010, .13, 61, 1), (.086, .025, .170001, 55.682, 0)]:
            with self.subTest(ready=ready):
                data = reference()['trials']['claude-run01']['data']
                synthetic(data, ready=ready, launch=launch, hit=hit)
                row = rescore.measure(data, DURATIONS)[1]
                self.assertEqual(row['frame_wait_ms'], 61)
                self.assertEqual(row['overlap_before_final_ms'], overlap)
                self.assertEqual(row['within_170'], within)

    def test_no_time_warp_early_input_or_extra_grant(self):
        for kwargs in [dict(launch=.001), dict(launch=-.200), dict(ready=.09), dict(hit=.098)]:
            with self.subTest(**kwargs):
                data = reference()['trials']['claude-run01']['data']
                synthetic(data, **kwargs)
                self.assertRaises(ValueError, rescore.measure, data, DURATIONS)
        for kwargs in [dict(frame_ms=0), dict(between_ms=0), dict(paced=False)]:
            data = reference()['trials']['claude-run01']['data']
            data.update(kwargs)
            self.assertRaises(ValueError, rescore.measure, data, DURATIONS)

    def test_failure_never_contributes_a_fast_partial_run(self):
        archive = reference()
        archive['trials']['claude-run01']['checked'] = '111110'
        archive['trials']['codex-run01']['data']['actions'] += 'rejected 1234567.8\n'
        rows = list(rescore.evaluate(archive))
        self.assertEqual([r['status'] for r in rows], ['invalid_evidence', 'rejected_tool'])
        stats = rescore.summary(rows, 1)
        self.assertEqual(stats['codex']['followups']['planned'], 3)
        self.assertEqual(stats['codex']['followups']['verified'], 0)
        self.assertNotIn('median_ms', stats['codex']['followups'])

    def test_missing_extra_or_replayed_trials(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = export.collect(root, 2)
            self.assertEqual([r['status'] for r in rescore.evaluate(archive)], ['missing_events']*4)
            (root/'codex-run03').mkdir()
            self.assertRaises(ValueError, export.collect, root, 2)
            del archive['trials']['claude-run01']
            self.assertRaises(ValueError, list, rescore.evaluate(archive))
        archive = reference()
        trial = reference()['trials']['claude-run01']
        trial['data']['client'] = 'codex'
        archive['trials']['codex-run01'] = trial
        self.assertRaises(ValueError, list, rescore.evaluate(archive))

    def test_fixed_interval_and_nonfinite_audio(self):
        data = reference()['trials']['claude-run01']['data']
        for wrong in (0, 1.371, 2.2, float('nan')):
            self.assertRaises(ValueError, rescore.measure, data, DURATIONS[:3]+[wrong]+DURATIONS[4:])

    def test_export_requires_overlap_flag_and_recorded_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            warm = project/'warm'
            warm.mkdir()
            for name in ('comparison', 'continuation', 'paced', 'events'):
                (warm/name).touch()
            self.assertEqual(export.read(project, 'claude', {})['setup_error'], 'missing_flags')
            (warm/'overlap').touch()
            (warm/'checks.json').write_text('[true,true,true,true,false,false]')
            data = reference()['trials']['claude-run01']['data']
            with patch.object(export, 'inputs', return_value=({}, DURATIONS)), \
                 patch.object(export.strategy_trials, 'read_trial', return_value=data):
                self.assertEqual(export.read(project, 'claude', {})['setup_error'], 'missing_receipt')
                (project/'rows.json').write_text('[]')
                self.assertEqual(export.read(project, 'claude', {})['setup_error'], 'score_mismatch')
                (project/'rows.json').write_text(json.dumps(rescore.strategy_trials.score(data)))
                self.assertEqual(export.read(project, 'claude', {})['checked'], '111100')

    def test_unrecognized_output_cannot_be_exported(self):
        cleaned = export.sanitize('launched 21232\nFAIL private-name\ntranscript 2 private-text\n'
                                  'unexpected 3\nframe2 123.444\n')
        self.assertEqual(cleaned, 'launched 1001\nFAIL\nFAIL\nFAIL\nframe2 123.444\n')
        self.assertFalse(export.known({'ids': ['private']}))
        data = reference()['trials']['claude-run01']['data']
        for key in ('events', 'actions'):
            self.assertEqual(export.sanitize(data[key]), data[key])

    def test_p95_nearest_rank_and_entire_sequence(self):
        rows = [dict(trial=f'codex-run{n//3+1:02d}', status='complete', turn=(n%3)+2,
                     within_170=int(n < 20), audio_end_to_hit_ms=151+n,
                     prefetch_from_end_ms=5, overlap_before_final_ms=61)
                for n in range(21)]
        stats = rescore.summary(rows, 7)['codex']
        self.assertEqual(stats['all_three_within_170'], 6)
        self.assertEqual(stats['followups']['within_170'], 20)
        self.assertEqual(stats['followups']['p95_ms'], 170)
        self.assertEqual(stats['by_turn']['4']['max_ms'], 171)
