"""Re-score the published synthetic trials without an account or a screen."""
import csv
import json
import subprocess
import sys
from pathlib import Path
import unittest

from warm_turns import score

HERE = Path(__file__).resolve().parent / "voice-p0"
BOARD = {"体育新闻": "r6", "每日新闻": "t3", "电影推荐": "q1", "天气预报": "z9"}
ALLOWED = set(BOARD.values()) | {"a5"}


def verify():
    observations = json.loads((HERE / "observations.json").read_text())
    builds = json.loads((HERE / "builds.json").read_text())["builds"]
    clients = ("claude", "codex")
    kinds = {key.split("-", 1)[1] for key in observations}
    if kinds != {"decide", "reuse", "paced", "tight", "fast", "short", "normal", "model", "dense", "repeat"}:
        raise ValueError("Missing experimental condition")
    if set(observations) != {f"{client}-{kind}" for client in clients for kind in kinds}:
        raise ValueError("Missing paired trial")
    result = {}
    for key, trial in observations.items():
        client, kind = key.split("-")
        if trial["build"] not in builds or trial["gap_ms"] != {"tight": 400, "fast": 400, "short": 600, "dense": 400}.get(kind, 800):
            raise ValueError("Missing build or wrong stimulus")
        if trial["paced"] != (kind in ("paced", "tight", "fast", "normal", "short", "dense")) or (
                trial["continuation"] != (kind not in ("decide", "model", "repeat"))):
            raise ValueError("Wrong mode")
        try:
            rows = score(client, "\n".join(trial["events"]), "\n".join(trial["actions"]),
                         continuation=trial["continuation"], frame_ms=60, paced=trial["paced"])
        except ValueError:
            if trial["passed"] or not trial["events"][-1].startswith("FAIL "):
                raise
            result[key] = trial["events"][-1]
            continue
        if not trial["passed"]:
            raise ValueError("Unexpected passing run")
        nominations = set()
        for row in rows[:4]:
            if row[4] == "model":
                ids = trial["nominations"].get(f"bindings-{row[2]}", [])
                nominations = set(ids)
                if not nominations <= ALLOWED or len(ids) != len(nominations):
                    raise ValueError("Invalid nominated control")
            elif BOARD[row[3]] not in nominations:
                raise ValueError("Action outside the model's nominations")
        result[key] = [row[9] for row in rows[:4]]
    return result


class VoiceEvidence(unittest.TestCase):
    def test_rejected_audio_setting_remains_a_negative_control(self):
        for name in ("immediate", "buffered"):
            folder = HERE / name
            run = subprocess.run([sys.executable, "-B", HERE.parent / "voice-revisions" / "judge.py",
                                  folder / "events.txt"], capture_output=True)
            self.assertEqual(run.stdout, (folder / "results.csv").read_bytes())
            rows = list(csv.DictReader(run.stdout.decode().splitlines()))
            self.assertEqual(len(rows), 20)
            self.assertEqual(run.returncode, int(any(r["passed"] != "1" for r in rows)))
            corrections = [row for row in rows if row["trial"].startswith("c10-")]
            self.assertEqual(len(corrections), 4)
            if name == "immediate":
                self.assertTrue(all(row["hits"] == "日报" for row in corrections))
            else:
                self.assertTrue(all(row["passed"] == "1" and row["hits"] == "月报" for row in corrections))

    def test_paired_voice_trials(self):
        result = verify()
        for client in ("claude", "codex"):
            for kind in ("decide", "reuse", "paced"):
                self.assertEqual(len(result[f"{client}-{kind}"]), 4)
            for kind in ("tight", "fast", "dense"):
                self.assertIn("FAIL", result[f"{client}-{kind}"])
            for kind in ("normal", "repeat"):
                self.assertEqual(len(result[f"{client}-{kind}"]), 4)
        self.assertEqual({key for key, value in result.items() if isinstance(value, str)},
                         {f"{client}-{kind}" for client in ("claude", "codex")
                          for kind in ("tight", "fast", "dense")} | {"claude-short", "claude-model"})
        report = (HERE / "README.md").read_text()
        for key in ("claude-normal", "codex-normal", "codex-short", "claude-repeat", "codex-model", "codex-repeat"):
            self.assertIn(" | ".join(f"{ms:.2f}" for ms in result[key]), report)


if __name__ == "__main__":
    for name, times in verify().items():
        print(name, times)
