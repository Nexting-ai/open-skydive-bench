"""Score observer-side events. Client identity and collection are self-reported."""

import hashlib
import json
import math
import re
from statistics import mean

DURATION_US = 60_000_000
SHARED = {"pair_id", "host", "board_sha256", "prompt_sha256", "seed"}
FIELDS = SHARED | {
    "client",
    "build",
    "model_speed",
    "action_speed",
    "setup_ms",
    "events",
}


def cells(seed):
    """Fresh target order shared by both observers, withheld from both clients."""
    previous = None
    index = 0
    while True:
        cell = hashlib.sha256(f"{seed}:{index}".encode("ascii")).digest()[0]
        index += 1
        if cell != previous:
            yield cell
            previous = cell


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate field {key}")
        obj[key] = value
    return obj


def read(path):
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(data, dict) or set(data) != FIELDS:
        raise ValueError("unexpected trace schema")
    for key in FIELDS - {"events", "setup_ms"}:
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValueError(f"missing {key}")
    for key in ("seed", "board_sha256", "prompt_sha256"):
        if not re.fullmatch("[0-9a-f]{64}", data[key]):
            raise ValueError(f"invalid {key}")
    if type(data["setup_ms"]) is not int or data["setup_ms"] < 0:
        raise ValueError("invalid preparation time")
    return data


def score(data):
    events = data["events"]
    if not isinstance(events, list) or len(events) < 2:
        raise ValueError("need a first display and a full-minute end marker")
    targets = cells(data["seed"])
    latencies = []
    last = -1
    active = shown = None
    misses = outside = 0
    for index, event in enumerate(events):
        if not isinstance(event, list) or len(event) != 3:
            raise ValueError("expected [time_us, event, cell]")
        time, kind, cell = event
        if type(time) is not int or not last < time <= DURATION_US:
            raise ValueError("invalid observer clock")
        if index == 0 and (time != 0 or kind != "show"):
            raise ValueError("start at the first visible target")
        if index == len(events) - 1:
            if kind != "end" or time != DURATION_US or cell is not None:
                raise ValueError("missing 60 s end marker")
            break
        last = time
        if type(cell) is not int or not -1 <= cell < 256:
            raise ValueError("invalid grid cell")
        if kind == "show":
            if active is not None or cell != next(targets):
                raise ValueError("unexpected target or skipped unfinished target")
            active, shown = cell, time
        elif kind == "click":
            if active is None:
                outside += 1
            elif cell == active:
                latencies.append(time - shown)
                active = None
            else:
                misses += 1
        else:
            raise ValueError("unexpected event")
    hits = len(latencies)
    unfinished = DURATION_US - shown if active is not None else 0
    return {
        **{
            k: data[k]
            for k in ("client", "build", "model_speed", "action_speed", "setup_ms")
        },
        "hits": hits,
        "wrong_clicks": misses,
        "clicks_during_redraw": outside,
        "no_target_ms": (DURATION_US - sum(latencies) - unfinished) / 1000,
        "unfinished_target_age_ms": unfinished / 1000 if active is not None else None,
        "first_hit_ms": latencies[0] / 1000 if hits else None,
        "mean_hit_ms": round(mean(latencies) / 1000, 3) if hits else None,
        "p95_hit_ms": sorted(latencies)[math.ceil(0.95 * hits) - 1] / 1000
        if hits
        else None,
    }


def score_pair(official, candidate):
    a, b = read(official), read(candidate)
    if a["client"] != "Skydive" or b["client"].strip().casefold() == "skydive":
        raise ValueError("expected Skydive and a distinct candidate")
    if a["model_speed"] not in {"Default", "Fastest"} or a["action_speed"] not in {
        "Deliberate",
        "Balanced",
        "Fast",
    }:
        raise ValueError("record both Skydive speed settings separately")
    for key in sorted(SHARED):
        if a[key] != b[key]:
            raise ValueError(f"unmatched {key}")
    if (
        a["events"] == b["events"]
        and isinstance(a["events"], list)
        and len(a["events"]) > 2
    ):
        raise ValueError(
            "indistinguishable traces, cannot establish independent observations"
        )
    return {
        "provenance": "user-supplied, unverified",
        **{key: a[key] for key in sorted(SHARED)},
        "skydive": score(a),
        "candidate": score(b),
    }
