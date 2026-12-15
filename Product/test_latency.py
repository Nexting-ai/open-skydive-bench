import base64
import csv
import struct
import zlib
import io
from pathlib import Path
import runpy
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

from latency_score import model
from model_grid import cells, symbol_cells, HERE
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

    def test_symbols_show_one_plus_and_ignore_blue_distractor(self):
        board = runpy.run_path(str(HERE/'virtual-board'))['Board']
        order = symbol_cells()
        self.assertEqual(len(order), 323)
        self.assertNotEqual(order, cells())
        events = []
        with patch.dict(board.call.__globals__, sequence=order, side=512, symbols=True, mark=events.append):
            device = board()
            frame, picture = device.call('opensky_start', {'mode':'control'})
            data = base64.b64decode(picture['data'])
            size, = struct.unpack('>I', data[33:37])
            pixels = zlib.decompress(data[41:41+size])
            def sample(cell, dx, dy):
                x = cell % 16 * 32 + 16 + dx
                y = cell // 16 * 32 + 16 + dy
                index = y * (512*3 + 1) + 1 + x*3
                return pixels[index:index+3]
            blue, = [c for c in range(256) if sample(c,0,0)==bytes([26,128,255])]
            icons = [c for c in range(256) if sample(c,0,0)==bytes(3)]
            self.assertEqual(len(icons),3)
            self.assertEqual([c for c in icons if sample(c,8,0)==sample(c,0,8)==bytes(3)], [order[0]])
            for cell,event in [(blue,'miss'),(order[0],'plus')]:
                frame, _ = device.call('opensky_act', dict(
                    frame_id=frame['text'].split('=')[1], action='click',
                    x=(cell%16+.5)/16, y=(cell//16+.5)/16))
                self.assertEqual(events[-1],event)
            self.assertEqual(device.blue, order[1])

    def test_symbol_score_verifies_sequence_and_counts_retry_time(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            run = Path(tmp)
            (run/'symbols').touch()
            (run/'events').write_text('prompt 3\ndone 70\n')
            (run/'actions').write_text('display 6\nmiss 8\nplus 9\nplus 67\n')
            (run/'sequence').write_text(' '.join(map(str,cells())))
            with self.assertRaises(ValueError):
                model(run)
            (run/'sequence').write_text(' '.join(map(str,symbol_cells())))
            model(run)
            rows = list(csv.DictReader(io.StringIO(out.getvalue())))
            self.assertEqual([r['event'] for r in rows],['miss','plus'])
            self.assertEqual(float(rows[-1]['since_target_ms']),3000)

    def test_grid_rejects_wrong_or_out_of_order_events(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run = Path(tmp)
            (run/'sequence').write_text(' '.join(map(str,cells())))
            (run/'events').write_text('prompt 3\ndone 70\n')
            for bad in ('plus 7', 'miss 9\nblue 8', 'blue nan', 'display 7'):
                (run/'actions').write_text('display 6\n'+bad+'\n')
                with self.assertRaises(ValueError):
                    model(run)

    def test_plan_score_distinguishes_misses_and_separate_model_calls(self):
        from latency_score import plan
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run/'sequence').write_text(' '.join(map(str, symbol_cells())))
            (run/'plan').touch()
            (run/'events').write_text('prompt 1\nattached 1.2\ndone 15\n')
            trace = 'display 1.1\nopensky_act 5\ncorrect 5.25\ncorrect 5.3\ncorrect 5.4\n'
            for variant,ok in [(trace, True),(trace.replace('correct 5.3','miss 5.3'),False)]:
                (run/'actions').write_text(variant)
                with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as report:
                    plan(run)
                self.assertIn('pass '+str(ok), report.getvalue())
                rows = list(csv.DictReader(io.StringIO(out.getvalue())))
                self.assertEqual([float(r['step_ms']) for r in rows],[250,50,100])
            (run/'actions').write_text(trace+'opensky_act 6\n')
            with self.assertRaises(ValueError):
                plan(run)
            with self.assertRaises(ValueError):
                model(run)

    def test_policy_requires_a_verified_outcome(self):
        from latency_score import plan
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run/'sequence').write_text(' '.join(map(str, cells())))
            (run/'policy').touch()
            (run/'events').write_text('prompt 1\nattached 1.2\ndone 15\n')
            trace = 'display 1.1\nopensky_act 5\ncorrect 5.25\ncorrect 5.3\ncorrect 5.4\n'
            for suffix,ok in [('verified 6\n',True),('rejected 6\n',False),('',False)]:
                (run/'actions').write_text(trace + suffix)
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as report:
                    plan(run, policy=True)
                self.assertIn('pass '+str(ok), report.getvalue())
            with self.assertRaises(ValueError):
                model(run)
            with self.assertRaises(ValueError):
                plan(run)

    def test_policy_judge_rejects_fixed_positions(self):
        from types import SimpleNamespace
        judge = runpy.run_path(str(HERE/'virtual-board'))['judge_policy']
        request = dict(frame_id='id', action='set_checked', ids=['d','w','m'], checked=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marks = []
            with patch.dict(judge.__globals__, folder=root, actions=root/'actions', mark=marks.append):
                for rows in [(0,3,1), (0,1,3), (0,3,4)]:
                    stdout = ''.join(f'issued {i} 0.125 {(64+72*y)/512}\n' for i,y in enumerate(rows))
                    with patch('subprocess.run', return_value=SimpleNamespace(stdout=stdout,returncode=0)):
                        if rows == (0,3,1):
                            judge(request)
                        else:
                            with self.assertRaises(ValueError):
                                judge(request)
            self.assertEqual(marks,['verified'])

    def test_first_image_token_cannot_be_replayed(self):
        import uuid
        env = runpy.run_path(str(HERE/'virtual-board'))
        board = env['Board']
        marks = []
        with tempfile.TemporaryDirectory() as tmp, patch.dict(board.call.__globals__,folder=Path(tmp),mark=marks.append):
            seed = Path(tmp)/'attached'
            frame = str(uuid.uuid4()).upper()
            seed.write_text(frame+' 0 1')
            device = board()
            args = dict(frame_id=frame, action='click', x=0.125, y=0.875)
            device.call('opensky_act',args)
            self.assertEqual(marks[-1], 'blue')
            with self.assertRaises(ValueError):
                device.call('opensky_act',args)
            seed.write_text(str(uuid.uuid4()).upper()+' 0 2')
            with self.assertRaises(ValueError):
                device.call('opensky_act',args)

    def test_redirect_requires_ack_and_only_new_target(self):
        from latency_score import redirect
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run/'sequence').write_text(' '.join(map(str,symbol_cells())))
            (run/'redirect').touch()
            for ack,event,expected in [('steerAccepted 5\n','plus','1'),('','plus','0'),('steerAccepted 5\n','rejected','0')]:
                (run/'events').write_text('prompt 1\nattached 1.1\nattached 2\nsteer 2.1\n'+ack+'done 6\n')
                (run/'actions').write_text('display 1.1\nopensky_act 3\n'+event+' 4\n')
                with redirect_stdout(io.StringIO()) as out:
                    redirect(run)
                row, = csv.DictReader(io.StringIO(out.getvalue()))
                self.assertEqual(row['passed'],expected)
