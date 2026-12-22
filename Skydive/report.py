#!/usr/bin/env python3
"""Recompute the same-checkpoint audio inference comparison from recorded events."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import median

# The archive's verifier and scoring modules are also standalone scripts.
OMNI = Path(__file__).resolve().parent.parent / "Omni"
sys.path.insert(0, str(OMNI))
try:
    import evidence
    import scoring
finally:
    sys.path.pop(0)

SCHEDULES = {
    "native": "One inference after six quiet packets.",
    "stream": "Draft every 160 ms during speech and again at the first quiet packet.",
}
LIMITS = [
    "One synthetic Mandarin four-command sequence replayed three times.",
    "One frame sampled per second, virtual keypad only. No desktop or network latency.",
    "Timing starts at annotated speech end. Both modes wait for six quiet packets before action.",
    "A matching draft can change. Only a confirmed key with readback and a receipt counts.",
    "These are recorded runs without a stop detector. No live client comparison was performed.",
]


def median_delay(rows, start, end):
    # Per-event differences, never the difference between two aggregate medians.
    values = [r[end] - r[start] for r in rows if r["status"] == "hit"]
    if any(value < 0 for value in values):
        raise ValueError(f"{end} precedes {start}")
    return round(median(values), 3) if values else None


def evaluate_mode(root, mode, cases, masks):
    counts, durations = Counter(), Counter()
    scores, timing = [], []
    for run in evidence.ROUNDS:
        trace = evidence.load(root / f"results/{run}-{mode}.json")
        tracks = evidence.check_run(trace, run, mode, cases, masks, counts, durations)
        for label, case in cases.items():
            for score, detail in scoring.score_track(tracks[label], case, mode, run):
                scores.append(score)
                timing.append(detail)

    summary = scoring.summarize(scores)
    followups = scoring.followups(scores)
    followup_times = scoring.followups(timing)
    summary["schedule"] = SCHEDULES[mode]
    summary["followups"].update(
        median_final_inference_ms=median_delay(
            followup_times, "final_epoch_start", "final_prediction_ms"
        ),
        median_confirmation_to_apply_ms=median_delay(
            followup_times, "final_ms", "apply_ms"
        ),
        matching_candidate_before_end=sum(
            row["matching_candidate_ms"] is not None
            and row["matching_candidate_ms"] < 0
            for row in followups
        ),
        applied_before_end=sum(
            row["apply_ms"] is not None and row["apply_ms"] < row["end_ms"]
            for row in followups
        ),
        final_prediction_before_confirmation=sum(
            row["final_prediction_ms"] is not None
            and row["final_prediction_ms"] < row["final_ms"]
            for row in followup_times
        ),
    )
    summary["workload"] = {
        "model_calls": counts["decisions"],
        "cumulative_call_ms": round(sum(durations.values()), 3),
        "finals_reusing_first_quiet_draft": counts["quiet_reused"],
        "finals": counts["finals"],
    }
    return summary, followups


def paired_followups(native, stream):
    """Compare the same clip, command and repetition. Keep failed attempts visible."""

    def index(rows):
        by_id = {(r["run"], r["id"], r["step"]): r for r in rows}
        if len(by_id) != len(rows) or not by_id:
            raise ValueError("duplicate or empty follow-ups")
        return by_id

    left, right = index(native), index(stream)
    if left.keys() != right.keys():
        raise ValueError("unpaired follow-ups")
    gains = []
    for key in sorted(left):
        a, b = left[key], right[key]
        if a["end_ms"] != b["end_ms"] or a["expected"] != b["expected"]:
            raise ValueError("mismatched follow-up stimulus")
        if a["status"] == b["status"] == "hit":
            gains.append(round(a["lag_ms"] - b["lag_ms"], 3))
    return {
        "pairs": len(left),
        "both_correct": len(gains),
        "median_native_minus_stream_ms": round(median(gains), 3) if gains else None,
        "differences_ms": gains,
    }


def report(root=OMNI):
    evidence.verify_archive(root, audio_only=True)
    meta = evidence.load(root / "results/load.json")
    cases, masks = evidence.fixtures(root / "fixtures")
    modes, followups = {}, {}
    for mode in SCHEDULES:
        modes[mode], followups[mode] = evaluate_mode(root, mode, cases, masks)
    return {
        "evidence": {
            "source": "Omni/results/{1,2,3}-{native,stream}.json",
            "model": meta["model"],
            "revision": meta["revision"],
            "gpu": meta["gpu"],
            "dtype": meta["dtype"],
            "ready_ms": meta["ready_ms"],
            "audio_gap_ms": 800,
            "clock": "annotated speech end to correct virtual key application, ms",
            "target_ms": 170,
        },
        "modes": modes,
        "paired": paired_followups(**followups),
        "limits": LIMITS,
    }


def print_report(data):
    meta = data["evidence"]
    print(f"{meta['model']} | {meta['gpu']} | {meta['dtype']} | one checkpoint")
    print(f"Recorded traces: {meta['source']}")
    print(
        f"Model preparation: {meta['ready_ms']} ms (excludes provisioning and download)"
    )
    print(f"Command medians: {meta['clock']} | {meta['audio_gap_ms']} ms gaps")
    for mode, result in data["modes"].items():
        print(f"\n{mode} | {result['schedule']}")
        for step, row in {"1": result["first"], **result["by_step"]}.items():
            print(f"  #{step} | {row['median']} ms | {row['hits']}/{row['n']} correct")
        f = result["followups"]
        print(
            f"  #2-4 | median {f['median']} ms | {f['within']}/{f['n']} correct within 170 ms"
            f" | all three in budget {result['windows']}/{result['runs']} runs"
        )
        print(
            f"  #2-4 before speech end | matching draft {f['matching_candidate_before_end']}/{f['n']}"
            f" | keys applied {f['applied_before_end']}/{f['n']}"
        )
        print(
            f"  #2-4 final prediction ready before endpoint confirmation"
            f" | {f['final_prediction_before_confirmation']}/{f['n']}"
        )
        print(
            f"  #2-4 medians | final model call {f['median_final_inference_ms']:.3f} ms"
            f" | confirmation to key {f['median_confirmation_to_apply_ms']:.3f} ms"
        )
        rev, stop = result["revise"], result["stop"]
        print(
            f"  Correction | {rev['hits']}/{rev['n']} correct | old target pressed {rev['wrong_old']}"
        )
        print(
            f"  Stop | {stop['stopped']}/{stop['n']} succeeded | extra keypresses {stop['presses']}"
        )
        flash, cross = result["flash"], result["cross"]
        print(
            f"  Middle frame | {flash['hits']}/{flash['n']} | swapped layout {cross['hits']}/{cross['n']}"
        )
        usage = result["workload"]
        print(
            f"  All tasks | {usage['model_calls']} calls, {usage['cumulative_call_ms']} ms cumulative"
            f" | first quiet draft reused {usage['finals_reusing_first_quiet_draft']}/{usage['finals']}"
        )
    paired = data["paired"]
    print(
        f"\n#2-4 paired median gain (native minus stream): {paired['median_native_minus_stream_ms']} ms"
        f" | both correct {paired['both_correct']}/{paired['pairs']}"
    )
    for note in data["limits"]:
        print(f"- {note}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        data = report()
        if args.json:
            print(json.dumps(data, indent=2, allow_nan=False))
        else:
            print_report(data)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
