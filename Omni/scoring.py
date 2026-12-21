"""Rebuild both per-command tables and all aggregates from validated events."""

import itertools
from collections import Counter
from math import ceil
from statistics import median

from evidence import MODEL, MODES


def first(events, kind):
    return next((e for e in events if e["kind"] == kind), {})


def status(cue, step, effects, frames):
    if not effects:
        return "missing"
    if len(effects) > 1:
        return "extra"
    event = effects[0]
    if event.get("key", "X") != cue["expected"]:
        return "wrong"
    if cue["kind"] == "stop":
        return event["kind"] if event["ms"] >= cue["start"] / 16 else "early"
    if event["ms"] < cue["end"] / 16:
        return "early"
    start = cue["end"] // 16000 + 1
    finish = min(len(frames), int(event["ms"] // 1000) + 1)
    if any(frames[f] != frames[f - 1] for f in range(start, finish)):
        return "expired"
    return "hit" if event["segment"] == step else "misattributed"


def score_track(track, case, mode, run):
    """Include the discarded prefix in the correction window, so early presses count."""
    cues = [e for e in case["events"] if e["kind"] != "draft"]
    old_key = case["events"][0]["expected"] if case["group"] == "revise" else None
    for step, cue in enumerate(cues, 1):
        left = cue["start"] / 16 if step > 1 else 0
        right = cues[step]["start"] / 16 if step < len(cues) else float("inf")
        events = [e for e in track["events"] if left <= e["ms"] < right]
        end = cue["end"] / 16
        effects = [
            e for e in events if e["kind"] in ("apply", "host_stop", "model_stop")
        ]
        predictions = [e for e in events if e["kind"] == "prediction"]
        matching = next((e for e in predictions if e["raw"] == cue["expected"]), {})
        press = first(effects, "apply")
        stop = first(effects, "model_stop") or first(effects, "host_stop")
        outcome = status(cue, step, effects, case["frames"])
        lag = round(effects[0]["ms"] - end, 3) if len(effects) == 1 else None
        stop_lag = (
            round(stop["ms"] - cue["start"] / 16, 3)
            if stop and cue["kind"] == "stop"
            else None
        )
        old_draft = cue["kind"] == "revise" and any(
            e["ms"] >= cue["start"] / 16 and e["raw"] == old_key for e in predictions
        )
        score = {
            "group": case["group"],
            "id": track["id"],
            "step": step,
            "expected": cue["expected"],
            "actual": "".join(e.get("key", "X") for e in effects),
            "status": outcome,
            "lag_ms": lag,
            "hit170": outcome == "hit" and lag <= 170,
            "mode": mode,
            "run": run,
            "model": MODEL,
            "press_keys": "".join(e["key"] for e in effects if e["kind"] == "apply"),
            "end_ms": end,
            "apply_ms": press.get("ms"),
            "matching_candidate_ms": round(matching["ms"] - end, 3)
            if matching
            else None,
            "old_pressed": any(
                e.get("key") == old_key for e in effects if e["kind"] == "apply"
            ),
            "old_proposed_after_revision": old_draft,
            "stop_source": stop.get("kind"),
            "stop_from_onset_ms": stop_lag,
        }
        yield score, timing_row(score, track, events, predictions)


def timing_row(score, track, events, predictions):
    # Unlike scores.csv, this table expresses apply_ms relative to the labeled end.
    end = score["end_ms"]

    def offset(event):
        return round(event["ms"] - end, 3) if event else None

    final = first(events, "final")
    decision = [e for e in events if e.get("epoch") == final["epoch"]]
    last = first(decision, "prediction")
    switch = next((e for e in events if e["kind"] == "frame" and e["ms"] >= end), {})
    guesses = [e["raw"] for e in predictions]
    return {
        "mode": score["mode"],
        "run": score["run"],
        "id": score["id"],
        "group": score["group"],
        "step": score["step"],
        "target": score["expected"],
        "actual": score["actual"],
        "status": score["status"],
        "within": score["hit170"],
        "end_ms": end,
        "first_visual_ms": first(track["events"], "frame_committed")["ms"],
        "max_packet_lag_ms": track["max_packet_lag_ms"],
        "final_ms": offset(final),
        "final_text": final.get("text"),
        "final_epoch_start": offset(first(decision, "model_start")),
        "final_prediction_ms": offset(last),
        "final_token": last.get("raw"),
        "end_token": last.get("terminator"),
        "accepted_hint": last.get("verified"),
        "audio_tokens": last.get("audio_tokens"),
        "next_frame_ms": offset(switch),
        "cancelled": bool(first(decision, "cancelled")),
        "apply_ms": offset(first(events, "apply")),
        "readback_ms": offset(first(events, "readback")),
        "receipt_ms": offset(first(events, "receipt_committed")),
        "stop_from_onset": score["stop_from_onset_ms"],
        "old_pressed": score["old_pressed"],
        "old_proposed": score["old_proposed_after_revision"],
        "before_end": sum(e["ms"] < end for e in predictions),
        "first_candidate_ms": offset(first(events, "prediction")),
        "n_predictions": len(guesses),
        "n_changes": sum(a != b for a, b in itertools.pairwise(guesses)),
        "candidate_sequence": "→".join(guesses),
    }


def quantiles(values):
    values = sorted(values)
    if not values:
        return {"median": None, "p90": None, "p95": None, "min": None, "max": None}
    return {
        "median": round(median(values), 4),
        "p90": values[ceil(0.90 * len(values)) - 1],
        "p95": values[ceil(0.95 * len(values)) - 1],
        "min": values[0],
        "max": values[-1],
    }


def stats(rows):
    hits = [r["lag_ms"] for r in rows if r["status"] == "hit"]
    return dict(
        n=len(rows),
        counts=Counter(r["status"] for r in rows),
        hits=len(hits),
        within=sum(r["hit170"] for r in rows),
        **quantiles(hits),
    )


def followups(rows):
    return [r for r in rows if r["group"] == "series" and r["step"] in (2, 3, 4)]


def summarize(rows):
    follow = followups(rows)
    runs = len({(r["mode"], r["run"]) for r in rows})

    def complete(predicate):
        groups = Counter((r["mode"], r["run"]) for r in follow if predicate(r))
        return sum(n == 3 for n in groups.values())

    wins = complete(lambda r: r["hit170"])
    changes = [r for r in rows if r["group"] == "revise" and r["step"] == 1]
    stops = [r for r in rows if r["group"] == "revise" and r["step"] == 2]
    old = {(r["mode"], r["run"]) for r in changes + stops if r["old_pressed"]}
    stopped = [
        r["stop_from_onset_ms"]
        for r in stops
        if r["status"] in ("host_stop", "model_stop")
    ]
    return {
        "followups": stats(follow),
        "runs": runs,
        "windows": wins,
        "window_rate": wins / runs,
        "correct_windows": complete(lambda r: r["status"] == "hit"),
        "by_step": {
            str(i): stats([r for r in follow if r["step"] == i]) for i in (2, 3, 4)
        },
        "first": stats([r for r in rows if r["group"] == "series" and r["step"] == 1]),
        "revise": dict(
            **stats(changes),
            wrong_old=len(old),
            old_drafts=sum(r["old_proposed_after_revision"] for r in changes),
        ),
        "stop": dict(
            n=len(stops),
            counts=Counter(r["status"] for r in stops),
            stopped=len(stopped),
            presses=sum(len(r["press_keys"]) for r in stops),
            **quantiles(stopped),
        ),
        "flash": stats([r for r in rows if r["group"] == "flash"]),
        "cross": stats([r for r in rows if r["group"] == "cross"]),
    }


def paired(timing):
    """Pair by stimulus, step and repetition. Report changes in success separately."""
    by = {(r["mode"], r["id"], r["step"], r["run"]): r for r in followups(timing)}
    result = {}
    for mode in MODES:
        rows = [r for r in by.values() if r["mode"] == mode]
        hits = [r for r in rows if r["status"] == "hit"]
        result[mode] = {
            "n": len(rows),
            "correct": len(hits),
            "within": sum(r["within"] for r in rows),
            "fast_drafts": sum(r["before_end"] > 0 for r in rows),
            "actions": round(median(r["apply_ms"] for r in hits), 3),
            "final": round(median(r["final_ms"] for r in rows), 3),
            "prediction": round(median(r["final_prediction_ms"] for r in rows), 3),
            "started": round(median(r["final_epoch_start"] for r in rows), 3),
            "cancelled": sum(r["cancelled"] for r in rows),
            "before_final": sum(
                r["final_prediction_ms"] <= r["final_ms"] for r in rows
            ),
            "outcomes": Counter(r["status"] for r in rows),
            "before_end_predictions": sum(r["before_end"] for r in rows),
            "abstained": sum(r["end_token"] != "<|im_end|>" for r in rows),
            "max_packet_lag": max(r["max_packet_lag_ms"] for r in rows),
            "n_changes": sum(r["n_changes"] for r in rows),
        }
    for old, new in (("text", "native"), ("native", "stream"), ("text", "stream")):
        pairs = [
            (r, by[new, label, step, run])
            for (mode, label, step, run), r in by.items()
            if mode == old
        ]
        gains = [
            a["apply_ms"] - b["apply_ms"]
            for a, b in pairs
            if a["status"] == b["status"] == "hit"
        ]
        result[f"{old}-minus-{new}"] = {
            "n": len(pairs),
            "correct_pairs": len(gains),
            "gain_ms": round(median(gains), 3) if gains else None,
            "transitions": Counter(f"{a['status']} -> {b['status']}" for a, b in pairs),
            "differences_ms": [round(x, 3) for x in gains],
        }
    return result


def workload(timing, mode, counts, durations):
    rows = [r for r in followups(timing) if r["mode"] == mode]
    hits = [r["apply_ms"] for r in rows if r["status"] == "hit"]
    result = {
        "correct": len(hits),
        "within_170": sum(ms <= 170 for ms in hits),
        "correct_median_ms": median(hits),
        "max_correct_ms": max(hits),
    }
    if mode != "text":
        result.update(
            counts=counts,
            wall_ms=round(sum(durations.values()), 3),
            by_trigger_ms={k: round(v, 3) for k, v in durations.items()},
        )
    if mode == "stream":
        result["predicted_between_end_and_confirmation"] = sum(
            0 < r["final_prediction_ms"] < r["final_ms"] for r in rows
        )
        for key in ("final_epoch_start", "final_prediction_ms", "final_ms"):
            result[key + "_median"] = median(r[key] for r in rows)
            result[key + "_max"] = max(r[key] for r in rows)
        for step in (2, 3, 4):
            result[f"step_{step}_ms"] = [
                r["apply_ms"] for r in rows if r["step"] == step
            ]
        changes = [r for r in timing if r["mode"] == mode and r["group"] == "revise"]
        result["stops_missed"] = sum(
            r["target"] == "X" and r["status"] not in ("host_stop", "model_stop")
            for r in changes
        )
        result["revisions_clean"] = sum(
            r["step"] == 1 and r["status"] == "hit" and not r["old_pressed"]
            for r in changes
        )
    return result
