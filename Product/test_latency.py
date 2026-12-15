import csv
import io
from pathlib import Path
import runpy
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

from latency_score import model
from model_grid import cells, HERE
from video_grid import detect, WIDTH, HEIGHT


class TestLatency(unittest.TestCase):
    def test_video_detector_rejects_ambiguous_frames(self):
        pixels = bytearray(WIDTH*HEIGHT*3)
        self.assertIsNone(detect(pixels,48))
        for index in (250, 1):
            for y in range(156+23*(index//16),156+23*(index//16)+22):
                x = 48+23*(index%16)
                pos = (y*WIDTH+x)*3
                pixels[pos:pos+66] = bytes((40,145,250))*22
            self.assertEqual(detect(pixels,48), 250 if index == 250 else None)

    def test_video_counter(self):
        with (HERE/'latency/visible.csv').open() as f:
            rows = list(csv.DictReader(f))
        for lane,count in [('chatgpt',12),('default',210),('fastest',322)]:
            series = [row for row in rows if row['lane']==lane]
            self.assertEqual(len(series), count+1)
            self.assertEqual(series[0]['frame'], '0')
            for a,b in zip(series,series[1:]):
                self.assertNotEqual(a['cell_0_based'], b['cell_0_based'])
                self.assertAlmostEqual(float(b['gap_ms']), (int(b['frame'])-int(a['frame']))*1000/60,places=2)

    def test_model_device_hides_answer_and_rejects_stale_frame(self):
        board = runpy.run_path(str(HERE/'virtual-board'))['Board']
        events = []
        with patch.dict(board.call.__globals__,sequence=cells(),side=512,mark=events.append):
            instance = board()
            response = instance.call('opensky_start',{'mode':'control'})
            self.assertEqual(len(response),2)
            self.assertEqual(response[1]['type'],'image')
            self.assertEqual(events[-1],'display')
            frame = response[0]['text'].split('=')[1]
            params = dict(frame_id=frame, action='click', x=15.5/16, y=6.5/16)
            instance.call('opensky_act',params)
            self.assertEqual(events[-1],'blue')
            self.assertEqual(instance.blue,215)
            with self.assertRaises(ValueError):
                instance.call('opensky_act',params)

    def test_misses_do_not_advance_and_late_actions_do_not_count(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            run = Path(tmp)
            (run/'sequence').write_text(' '.join(map(str,cells())))
            (run/'events').write_text('prompt 5\ndone 72\n')
            (run/'actions').write_text('display 10\nmiss 11\nblue 15\nblue 70.1\n')
            model(run)
            rows = list(csv.DictReader(io.StringIO(out.getvalue())))
            self.assertEqual([r['event'] for r in rows],['miss','blue'])
            self.assertEqual(float(rows[1]['since_target_ms']),5000)
            self.assertEqual(rows[1]['cell_0_based'],'111')
