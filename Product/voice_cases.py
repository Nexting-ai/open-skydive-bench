"""Opt-in only. No microphone. Replays PCM into the real conversation and click path."""
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

root = Path(os.environ["OPENSKY_VOICE_SAMPLES"])
out = Path(os.environ["BENCH_OUT"])
for key in ("OPENSKY_NEXTING", "OPENSKY_ASR_MODEL", "OPENSKY_ASR_PYTHON"):
    if not Path(os.environ[key]).is_absolute() or not Path(os.environ[key]).exists():
        raise SystemExit("Missing dependency " + key)

def score(text):
    events = {}
    for row in text.splitlines():
        if ' ' in row:
            key, t = row.split(' ', 1)
            if key in ('blue', 'red', 'pending', 'posted', 'onset', 'interrupt', 'end', 'gate'):
                events.setdefault(key, []).append(float(t))
    if [len(events[k]) for k in ("blue","red","pending","posted","onset","interrupt","end","gate")] != [1,1,1,2,2,2,2,2]:
        raise ValueError("Unexpected action count")
    e = events
    if not (e['end'][0] < e['blue'][0] < e['pending'][0] < e['onset'][1] <
            e['interrupt'][1] < e['end'][1] < e['red'][0]):
        raise ValueError("Events out of order")
    return [round(t*1000,2) for t in (e['blue'][0]-e['end'][0], e['interrupt'][1]-e['onset'][1],
                                      e['red'][0]-e['end'][1], e['red'][0]-e['onset'][1])]

def run():
    cases = [v + str(r) for r in [185,155,215] for v in ["Tingting","Meijia"]]
    failures = 0
    with (out/"voice.csv").open("w",newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["sample","status","end_to_blue_ms","onset_to_cancel_ms","end_to_red_ms","onset_to_red_ms"])
        for name in cases:
            files = [str(root/(name+"-"+color+".pcm")) for color in ("blue","red")]
            try:
                result = subprocess.run([sys.argv[1],"--voice",*files],capture_output=True,text=True,timeout=35)
                (out/(name+".log")).write_text(result.stdout+result.stderr)
                if result.returncode or "PASS" not in result.stdout.splitlines():
                    raise ValueError("aborted")
                row = score(result.stdout)
                writer.writerow([name,"pass",*row])
                print("PASS",name,*row,flush=True)
            except (KeyError, ValueError, subprocess.TimeoutExpired) as error:
                failures += 1
                writer.writerow([name,"failed"])
                print("FAIL", name, error,flush=True)
            f.flush()
    if failures:
        raise SystemExit(1)

if __name__ == "__main__":
    run()
