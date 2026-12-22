#!/usr/bin/env python3
"""Audit the published Skydive comparisons without contacting a client or model."""

import argparse
import csv
import hashlib
import io
import json
import math
import subprocess
import sys
from pathlib import Path
from statistics import median

if __package__:
    from .pair import score_pair
else:
    from pair import score_pair

ROOT = Path(__file__).resolve().parent.parent
GRID = ROOT / "Product/latency"
OMNI = ROOT / "Omni"
# Transcribed from the closing cards. These values cannot be inferred from frames.
CARDS = {"chatgpt": (12, 4656), "default": (210, 276), "fastest": (322, 178)}


# Historical CSVs have no explicit end marker. Pin them to detect dropped rows,
# including a trailing miss that would leave all recorded hits intact.
GRID_HASHES = {
    "visible": "97f1483baa0935407e97312d5142e3f6f16e9c69aac355c51a7c7cabb5d1bbf4",
    "codex": "8a6614bc4a5cd16b923f197339342c8530ad74af3de278e0d46fd1f4eb7bf56c",
    "claude": "ea8c3edc5f368a46b6a13354c37244f24fd96d93a58e5d3c65c22495cf04103e",
}


def archived_grid(name):
    text = (GRID / f"{name}.csv").read_text(encoding="utf-8")
    if hashlib.sha256(text.encode()).hexdigest() != GRID_HASHES[name]:
        raise ValueError(f"changed archive {name}.csv")
    return list(csv.DictReader(io.StringIO(text)))


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def visual(rows):
    if {r["lane"] for r in rows} != set(CARDS):
        raise ValueError("unexpected video lanes")
    lanes = {}
    for lane, (hits, mean) in CARDS.items():
        sequence = [r for r in rows if r["lane"] == lane]
        if len(sequence) != hits + 1:
            raise ValueError(f"{lane}: expected initial frame plus {hits} changes")
        last_frame = last_cell = None
        for i, row in enumerate(sequence):
            frame, cell = int(row["frame"]), int(row["cell_0_based"])
            if not (0 <= cell < 256 and cell != last_cell and 0 <= frame < 3600):
                raise ValueError(f"{lane}: invalid target or frame")
            if i == 0:
                if frame != 0 or row["gap_ms"]:
                    raise ValueError(f"{lane}: missing initial frame")
            elif frame <= last_frame or float(row["gap_ms"]) != round(
                (frame - last_frame) * 1000 / 60, 2
            ):
                raise ValueError(f"{lane}: inconsistent video timing")
            last_frame, last_cell = frame, cell
        lanes[lane] = {
            "card_hits": hits,
            "card_mean_ms": mean,
            "visible_changes": len(sequence) - 1,
            "visible_mean_interval_ms": round(last_frame * 1000 / 60 / hits, 2),
        }
    return lanes


def screenshot_run(rows, targets):
    # The archived CSV records the *expected* cell even on a miss.
    hits = misses = rejected = 0
    first = None
    last_hit = previous = 0.0
    for row in rows:
        elapsed, age = float(row["since_first_image_ms"]), float(row["since_target_ms"])
        if not (
            previous <= elapsed <= 60000
            and 0 <= age <= 60000
            and math.isclose(elapsed - last_hit, age, abs_tol=0.011)
        ):
            raise ValueError("invalid screenshot timing")
        if hits >= len(targets) or int(row["cell_0_based"]) != targets[hits]:
            raise ValueError("unexpected screenshot target")
        previous = elapsed
        if row["event"] == "blue":
            hits += 1
            last_hit = elapsed
            if first is None:
                first = elapsed
        elif row["event"] == "miss":
            misses += 1
        elif row["event"] == "rejected":
            rejected += 1
        else:
            raise ValueError("unknown screenshot event")
    return {
        "hits": hits,
        "misses": misses,
        "rejected": rejected,
        "first_hit_ms": first,
        "mean_completed_ms": round(last_hit / hits, 2) if hits else None,
        "remaining_after_last_hit_ms": round(60000 - last_hit, 2),
    }


def sequential(client):
    folder = ROOT / "Product/direct-realtime"
    paths = sorted((folder / "results/spoken").glob(f"{client}-*.jsonl"))
    if len(paths) != 3:
        raise ValueError(f"{client}: expected three published sessions")
    result = json.loads(
        subprocess.check_output(
            [sys.executable, "-B", folder / "voice_score.py", *paths]
        )
    )
    if result["source"] != f"{client}-asr":
        raise ValueError("incorrect source for spoken trial")
    gaps = []
    for path in paths:
        events = [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
        ]
        gaps.extend(silences(events))
    warm = result["warm"]
    return {
        "model": result["model"],
        "sessions": result["sessions"],
        "turn_hit_medians_ms": [
            round(row["end_audio_to_hit_ms"]["median"], 3) for row in result["by_turn"]
        ],
        "warm_hits": warm["hits"],
        "warm_attempts": warm["attempts"],
        "warm_within_170": warm["within_170_ms"],
        "warm_hit_median_ms": round(warm["end_audio_to_hit_ms"]["median"], 3),
        "warm_hit_p95_ms": round(warm["end_audio_to_hit_ms"]["p95"], 3),
        "warm_request_to_decision_median_ms": round(
            warm["request_to_decision_ms"]["median"], 3
        ),
        "observed_silence_median_ms": round(median(gaps), 3),
    }


def silences(events):
    """Independently verify pacing. The sequential host waits for the previous hit."""
    starts = [r["at"] for r in events if r["event"] == "speech"]
    ends = [r["at"] for r in events if r["event"] == "end_audio"]
    hits = [r["at"] for r in events if r["event"] == "hit"]
    if not len(starts) == len(ends) == len(hits) == 4:
        raise ValueError("incomplete spoken sequence")
    gaps = []
    for index in range(1, 4):
        onset = starts[index]
        gap = onset - ends[index - 1]
        if onset < hits[index - 1] or gap < 800:
            raise ValueError("unexpected sequential pacing")
        gaps.append(gap)
    return gaps


def prepared():
    folder = ROOT / "Product/overlap-trials"
    output = subprocess.check_output(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            folder / "rescore.py",
            folder / "observations.json",
            "--csv",
        ],
        encoding="utf-8",
    )
    if output != (folder / "scores.csv").read_text(encoding="utf-8"):
        raise ValueError("prepared outcomes differ from archived observations")
    rows = list(csv.DictReader(io.StringIO(output)))
    results = {}
    for client in ("claude", "codex"):
        trials = [r for r in rows if r["trial"].startswith(client + "-")]
        if len(trials) != 20 or any(
            r["route"] != ("model" if r["turn"] == "1" else "local") for r in trials
        ):
            raise ValueError("incomplete prepared path or unexpected dispatch")
        warm = [r for r in trials if r["turn"] != "1"]
        results[client] = {
            "turn_hit_medians_ms": [
                round(
                    median(
                        float(r["audio_end_to_hit_ms"])
                        for r in trials
                        if r["turn"] == t
                    ),
                    3,
                )
                for t in "1234"
            ],
            "warm_attempts": len(warm),
            "warm_within_170": sum(int(r["within_170"]) for r in warm),
            "warm_completion_within_170": sum(
                float(r["input_end_to_completion_ms"]) <= 170 for r in warm
            ),
        }
    return results


def voice():
    subprocess.run(
        [sys.executable, "-B", str(OMNI / "verify.py")],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    summary = json.loads((OMNI / "summary.json").read_text(encoding="utf-8"))["stream"]
    follow = [
        r
        for r in read_rows(OMNI / "scores.csv")
        if r["mode"] == "stream" and r["group"] == "series" and int(r["step"]) > 1
    ]
    return {
        "model": follow[0]["model"],
        "followups": summary["followups"],
        "by_step": summary["by_step"],
        "matching_candidate_before_end": sum(
            bool(r["matching_candidate_ms"]) and float(r["matching_candidate_ms"]) < 0
            for r in follow
        ),
        "applied_before_end": sum(
            bool(r["apply_ms"]) and float(r["apply_ms"]) < float(r["end_ms"])
            for r in follow
        ),
        "revision": summary["revise"],
        "stop_without_guard": summary["stop"],
        "middle_frame": summary["flash"],
    }


def report():
    rows = archived_grid("visible")
    targets = [int(r["cell_0_based"]) for r in rows if r["lane"] == "fastest"]
    return {
        "openai_reference": {
            "source": "https://openai.com/index/meet-skydive/",
            "video": "https://player.vimeo.com/video/1255220650?h=bb4965e9e1",
            "baseline": "ChatGPT computer use (GPT-6.1 Terra Fast)",
            "reported_visual_speedup": {"default": 17, "fastest": 26},
            "reported_osworld_2_1_approx_minutes_per_task": {
                "baseline": 11,
                "skydive": 2,
            },
        },
        "video_60s": visual(rows),
        "virtual_screenshots_60s": {
            client: screenshot_run(archived_grid(client), targets)
            for client in ("codex", "claude")
        },
        "sequential_minimum_800ms": {
            client: sequential(client) for client in ("claude", "codex", "local")
        },
        "prepared_local_800ms": prepared(),
        "virtual_keypad_800ms_gap": voice(),
        "osworld_2_1": None,
        "user_takeover": None,
        "official_voice_latency": None,
        "paired_visual_60s": None,
    }


def print_report(data):
    reference = data["openai_reference"]
    visual_speed = reference["reported_visual_speedup"]
    minutes = reference["reported_osworld_2_1_approx_minutes_per_task"]
    print(f"OpenAI reports | compared with {reference['baseline']}")
    print(
        f"Visual reaction | Default {visual_speed['default']}x, Fastest {visual_speed['fastest']}x"
    )
    print(
        f"OSWorld 2.1 | ~{minutes['skydive']} min/task vs ~{minutes['baseline']} min/task at similar accuracy"
    )
    print("\nSkydive | published 60 s visual demo")
    print("Closing cards (transcribed) | observed switches at 60 fps")
    for lane, row in data["video_60s"].items():
        print(
            f"{lane:8} {row['card_hits']:3} hits, {row['card_mean_ms']:4} ms mean | "
            f"{row['visible_changes']:3} changes, {row['visible_mean_interval_ms']:.2f} ms mean interval"
        )
    print("\nHistorical PNG tool calls | simulated clicks in 60 s, separate protocol")
    for name, row in data["virtual_screenshots_60s"].items():
        print(
            f"{name:8} {row['hits']} hits, {row['misses']} misses, {row['rejected']} rejected, "
            f"{row['mean_completed_ms']} ms completed mean, {row['remaining_after_last_hit_ms']} ms trailing"
        )
    print("\nSynthetic speech end to virtual hit | medians in ms for #1 / #2 / #3 / #4")
    print(
        "Sequential | CLI decides each turn, local uses fixed grammar. Wait for hit and >=800 ms silence."
    )
    for name, row in data["sequential_minimum_800ms"].items():
        times = " / ".join(f"{t:.1f}" for t in row["turn_hit_medians_ms"])
        print(
            f"{name} ({row['model']}) {times} | #2-4 {row['warm_within_170']}/{row['warm_attempts']} <=170 ms, "
            f"median silence {row['observed_silence_median_ms']:.1f} ms, "
            f"median request to decision {row['warm_request_to_decision_median_ms']:.2f} ms"
        )
    print(
        "Prepared | model plans on #1, local checkbox execution on #2-4 at fixed 800 ms gaps"
    )
    for name, row in data["prepared_local_800ms"].items():
        times = " / ".join(f"{t:.1f}" for t in row["turn_hit_medians_ms"])
        print(
            f"{name} {times} | #2-4 within 170 ms | {row['warm_within_170']}/{row['warm_attempts']} hits, "
            f"{row['warm_completion_within_170']}/{row['warm_attempts']} completed"
        )
    v = data["virtual_keypad_800ms_gap"]
    print(f"\n{v['model']} | synthetic speech end to simulated key, 800 ms gap")
    for step, row in v["by_step"].items():
        print(
            f"#{step} {row['within']}/{row['n']} correct within 170 ms, median {row['median']:.3f} ms"
        )
    total = v["followups"]["n"]
    print(
        f"Before speech end | matching candidates {v['matching_candidate_before_end']}/{total}, "
        f"actual presses {v['applied_before_end']}/{total}"
    )
    flash, rev, stop = v["middle_frame"], v["revision"], v["stop_without_guard"]
    print(
        f"Middle frame {flash['hits']}/{flash['n']}, revised {rev['hits']}/{rev['n']}, "
        f"old key pressed {rev['wrong_old']}, stopped without guard {stop['stopped']}/{stop['n']}, "
        f"extra keys after stop onset {stop['presses']}"
    )
    print(
        "\nUnmeasured here | OSWorld 2.1 success and duration, user takeover, official speech latency"
    )
    if data["paired_visual_60s"] is None:
        print("No matched client runs supplied. No cross-protocol speed ratio.")
    else:
        print("User-supplied observer traces | provenance unverified")
        print(json.dumps(data["paired_visual_60s"], indent=2, allow_nan=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", type=Path, nargs=2, metavar=("SKYDIVE", "CANDIDATE"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        data = report()
        if args.pair:
            data["paired_visual_60s"] = score_pair(*args.pair)
        if args.json:
            print(json.dumps(data, indent=2, allow_nan=False))
        else:
            print_report(data)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
