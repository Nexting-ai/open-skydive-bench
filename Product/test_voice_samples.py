"""Rescore the public, synthetic examples without running a client or a device."""
import json
from pathlib import Path
import unittest

import stream_turns
import warm_turns


ROOT = Path(__file__).parent / "voice-revisions" / "sessions"


class PublicVoiceExamples(unittest.TestCase):
    def test_stream_examples(self):
        for snapshot in ("live", "live-final"):
            for client in ("claude", "codex"):
                with self.subTest(snapshot=snapshot, client=client):
                    path = ROOT / snapshot / "sanitized" / f"stream-{client}.json"
                    data = json.loads(path.read_text(encoding="utf8"))
                    result = stream_turns.score(client, "\n".join(data["events"]),
                                                "\n".join(data["actions"]), natural=True)
                    passed = result["final_correct"] and not result["old_host_after_revision"]
                    self.assertEqual(passed, (snapshot, client) != ("live-final", "claude"))
                    self.assertEqual(passed, data["passed"])

    def test_warm_examples(self):
        for snapshot in ("live", "live-final"):
            for client in ("claude", "codex"):
                with self.subTest(snapshot=snapshot, client=client):
                    path = ROOT / snapshot / "sanitized" / f"warm-{client}.json"
                    data = json.loads(path.read_text(encoding="utf8"))
                    args = client, "\n".join(data["events"]), "\n".join(data["actions"])
                    if (snapshot, client) == ("live", "claude"):
                        self.assertFalse(data["passed"])
                        with self.assertRaisesRegex(ValueError, "Failed or unexpected operation"):
                            warm_turns.score(*args, continuation=True)
                    else:
                        self.assertTrue(data["passed"])
                        rows = warm_turns.score(*args, continuation=True)
                        self.assertEqual([row[1] for row in rows], ["voice"] * 4 + ["text"] * 3)
