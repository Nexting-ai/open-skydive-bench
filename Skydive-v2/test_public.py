import asyncio
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import arena
import replay_archive
import suite as s


class PublicRelease(unittest.TestCase):
    def test_frozen_pair_is_independent_of_local_audio(self):
        with patch.object(s, 'AUDIO', Path('/nonexistent')), patch.dict('os.environ', SKYDIVE_AUDIO='/nonexistent'):
            tracks = replay_archive.replay()['tracks']
        self.assertEqual(tracks['voice']['B']['extra_clicks'], 14)
        self.assertEqual(tracks['voice']['A']['extra_clicks'], 0)
        self.assertEqual(tracks['work']['outcomes'], dict(both=18, A=6, B=0, neither=0))

    def test_missing_audio_cannot_be_counted_as_run(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(s, 'AUDIO', Path(tmp)/'missing'), patch.dict('os.environ', {}, clear=True):
            root = Path(tmp)
            (root/'judge.json').write_text(s.encode(dict(seed=42,jobs=s.schedule(42))))
            with self.assertRaisesRegex(ValueError, 'local PCM'):
                asyncio.run(arena.run(SimpleNamespace(directory=root, selection='check')))
            self.assertFalse((root/'run.json').exists())

    def test_media_digest_and_bounds_are_computed_from_local_samples(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(s, 'AUDIO', Path(tmp)):
            path = Path(tmp, 'test.pcm')
            data = bytes(960) + b'\xff\x0f' * 480 + bytes(20)
            path.write_bytes(data)
            self.assertEqual(s.audio(path.name), dict(file=path.name,sha256=s.digest(data),on_ms=20,end_ms=40))
            for raw in (b'', b'x', bytes(960)):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    s.audio(path.name)
