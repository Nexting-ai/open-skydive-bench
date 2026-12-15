"""Real-time speech playback with synthetic local session files. No account access."""
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import wave

out = Path(os.environ["BENCH_OUT"])
manifest = json.loads(Path(sys.argv[2]).read_text())


def wav(name, data):
    path = out / (name + ".wav")
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 24000, 0, "NONE", ""))
        f.writeframes(data)
    return str(path)


def run_case(name, engine):
    files = [wav("silence", bytes(48000))]
    ends = []
    for color in ("blue", "red"):
        file = name + "-" + color + ".pcm"
        data = (root / file).read_bytes()
        ref = manifest[file]
        if hashlib.sha256(data).hexdigest() != ref["sha256"]:
            raise ValueError("sample mismatch")
        files.append(wav(name + "-" + color, data + (bytes(96000) if color == "red" else b"")))
        ends.append(ref["end_ms"])
    mode = "--simulate-session" if sys.argv[3] == "simulate" else "--session-replay"
    p = subprocess.run([sys.argv[1], mode, engine, *files],
                       capture_output=True, text=True, timeout=32)
    (out / (name + ".log")).write_text(p.stdout + p.stderr)
    if "（interrupted）" in p.stdout:
        raise InterruptedError("manual takeover or target change")
    if p.returncode or "PASS" not in p.stdout.splitlines():
        raise ValueError("turn failed")
    events = {}
    for line in p.stdout.splitlines():
        key, _, value = line.partition(" ")
        if key in ("start", "revision", "activity", "partial", "stable", "blue", "red", "posted", "miss"):
            events.setdefault(key, []).append(float(value) * 1000)
    start, = events["start"]
    rev, = events["revision"]
    blue, = events["blue"]
    red, = events["red"]
    a, b = events["activity"]
    s, t = events["stable"]
    x, y = events["posted"]
    if "miss" in events or not start < a < s < x <= blue <= rev < b < t < y <= red:
        raise ValueError("event order")
    return [round(v, 2) for v in (blue-start-ends[0], b-rev, red-rev-ends[1], red-rev, t-rev-ends[1], red-t)]


def grid():
    p = subprocess.run([sys.argv[1], "--session-replay", "codex"],
                       capture_output=True, text=True, timeout=35)
    (out / "grid.log").write_text(p.stdout + p.stderr)
    rows = [line.split()[1:] for line in p.stdout.splitlines() if line.startswith("grid ")]
    with (out / "grid.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["trial", "cell", "draw_to_click_ms", "warmup", "burst_start"])
        for i, (cell, latency) in enumerate(rows):
            w.writerow([i+1, cell, latency, int(i<3), int(i%5 == 0)])
    reference = Path(sys.argv[2]).parents[1] / "BlueGrid-Comparison/nexting-60s.csv"
    with reference.open() as f:
        cells = [row["cell_0_based"] for row in csv.DictReader(f)]
    return (p.returncode == 0 and "PASS" in p.stdout.splitlines() and len(rows) == 25
            and [c for c, _ in rows[3:]] == cells[:22])


if sys.argv[3] == "grid":
    ok = grid()
    print("PASS" if ok else "FAIL", "grid", flush=True)
    raise SystemExit(0 if ok else 1)

root = Path(os.environ["OPENSKY_VOICE_SAMPLES"])
failures = 0
with (out / (sys.argv[3] + ".csv")).open("w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["sample", "fixture", "status", "end_to_blue", "onset_to_brake", "end_to_red",
                     "onset_to_red", "end_to_stable", "stable_to_red"])
    for speed in (185, 155, 215):
        for voice, engine in (("Tingting", "codex"), ("Meijia", "cc")):
            name = voice + str(speed)
            try:
                result = run_case(name, engine)
                writer.writerow([name, engine, "pass", *result])
                print("PASS", name, *result, flush=True)
            except InterruptedError as exc:
                writer.writerow([name, engine, "interrupted"])
                print("STOP", name, exc, flush=True)
                raise SystemExit(1) from exc
            except (ValueError, KeyError, subprocess.TimeoutExpired) as exc:
                failures += 1
                writer.writerow([name, engine, "failed"])
                print("FAIL", name, exc, flush=True)
            f.flush()
if failures:
    raise SystemExit(1)
