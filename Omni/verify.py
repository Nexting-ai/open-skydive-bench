#!/usr/bin/env python3
"""Offline verification of nine Omni trace archives, including the failed stop trials."""

import argparse
import csv
import io
import json
import sys
import wave
from collections import Counter
from pathlib import Path

from evidence import (
    MODES,
    ROUNDS,
    check_run,
    fixtures,
    load,
    require,
    verify_archive,
    verify_guard,
)
from scoring import paired, score_track, summarize, workload

HERE = Path(__file__).resolve().parent


def compare_csv(path, rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    require(
        output.getvalue() == path.read_text(encoding="utf-8-sig"),
        f"{path.name} differs from the raw events",
    )


def compare_json(path, data):
    # Python treats True and 1 as equal. Comparing JSON also preserves types.
    expected = json.dumps(data, sort_keys=True, allow_nan=False)
    actual = json.dumps(load(path), sort_keys=True, allow_nan=False)
    require(expected == actual, f"{path.name} differs from the raw events")


def verify(root=HERE, wav_dir=None):
    verify_archive(root)
    cases, masks = fixtures(root / "fixtures", wav_dir)
    scores, timing, keys = [], [], {}
    counts = {mode: Counter() for mode in MODES}
    durations = {mode: Counter() for mode in MODES}
    for run in ROUNDS:
        for mode in MODES:
            trace = load(root / f"results/{run}-{mode}.json")
            tracks = check_run(
                trace, run, mode, cases, masks, counts[mode], durations[mode]
            )
            for label, case in cases.items():
                track = tracks[label]
                if mode == "stream":
                    keys[run, label] = [
                        e["key"] for e in track["events"] if e["kind"] == "apply"
                    ]
                for score, detail in score_track(track, case, mode, run):
                    scores.append(score)
                    timing.append(detail)
    require(len(scores) == 108, "missing labeled commands")
    guard_ms = verify_guard(load(root / "results/guard-replay.json"), cases, keys)
    timing.sort(key=lambda row: (row["run"], row["mode"]))
    compare_csv(root / "scores.csv", scores)
    compare_csv(root / "timing.csv", timing)
    summary = {m: summarize([r for r in scores if r["mode"] == m]) for m in MODES}
    summary["combined"] = summarize(scores)
    compare_json(root / "summary.json", summary)
    compare_json(root / "paired.json", paired(timing))
    usage = {m: workload(timing, m, counts[m], durations[m]) for m in MODES}
    compare_json(root / "workload.json", usage)
    return summary, usage, guard_ms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--wav-dir",
        type=Path,
        help="also verify the original, separately held WAV files",
    )
    args = parser.parse_args()
    try:
        summary, usage, guard_ms = verify(wav_dir=args.wav_dir)
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        wave.Error,
        EOFError,
    ) as err:
        sys.exit(f"Verification failed: {err}")
    print("Verified 9 recorded runs, 108 labels, both CSVs and all three JSON reports.")
    print(
        "WAVs checked."
        if args.wav_dir
        else "Packet activity only. Original WAVs were not supplied."
    )
    print("800 ms gap | correct | <=170 ms | median hit | revision | stop")
    for mode in MODES:
        report = summary[mode]
        follow = report["followups"]
        print(
            f"{mode:<10} | {follow['hits']}/9     | {follow['within']}/9      |"
            f" {follow['median']:7.3f} ms | {report['revise']['hits']}/3      |"
            f" {report['stop']['stopped']}/3"
        )
    for mode in ("native", "stream"):
        data = usage[mode]
        print(
            f"{mode}: {data['counts']['decisions']} decisions, {data['wall_ms']} ms total call time"
        )
    print("GPU results use a simulated keypad without a host stop detector.")
    print(
        f"Separate CPU guard replay: 3/3 extra keys blocked, median {guard_ms} ms from stop onset."
    )


if __name__ == "__main__":
    main()
