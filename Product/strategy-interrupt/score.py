"""Reconstruct actual clicks and separate cancellation requests from task exits."""
import argparse
import json
import math
from pathlib import Path
import re
import sys

CASES = ["interrupt", "pause100", "pause250", "pause400", "daily", "monthly"]
CONDITIONS = {"connect", "ask", "policy", "done", "begin", "end", "firstEnd", "lastEnd", "revision",
              "active", "idle", "activity", "superseded", "cancelJob", "cancelled", "jobExit", "final",
              "uncertain", "fastBrake", "taskCancelled", "unmatched", "issued", "verified", "failed", "stop"}


def extract(path):
    events = []
    for line in path.read_text(errors="replace").splitlines():
        fields = line.split(maxsplit=2)
        if not fields or fields[0] not in CONDITIONS and not re.fullmatch(r"(opening|frame|granted|prescan)\d+", fields[0]):
            continue
        key, at, *detail = fields
        if key == "connect":
            base = float(at)
        events.append([key, round(float(at) - base, 7), *detail])
    return events


def judge(name, rows):
    def times(key, arg=None):
        return [r[1] for r in rows if r[0] == key and (arg is None or r[2:] == [arg])]

    def one(key):
        t, = times(key)
        return t

    def ms(t, origin):
        return None if t is None or origin is None else round(1000 * (t - origin), 2)

    onset = one("revision") if name not in {"daily", "monthly"} else None
    end = one("lastEnd")
    if not rows[0][0] == "begin" or rows[-1][0] != "end" or len(rows[-1]) != 3:
        raise ValueError("Missing trial state")
    if onset is not None and not one("firstEnd") <= onset < end:
        raise ValueError("Invalid audio boundary")
    if name.startswith("pause") and abs(ms(onset, one("firstEnd")) - int(name[5:])) > 20:
        raise ValueError("Pause deviates more than one audio packet")
    # A valid hit rotates the next row layout by two. Score raw dispatch coordinates.
    state = [0, 0, 1, 0, 0, 0]
    hits = []
    for key, at, *detail in rows:
        if key != "issued":
            continue
        x, y = (512 * float(v) for v in detail[0].split())
        index, = [i for i in range(6) if 48 <= x < 80 and 48 <= y - 72 * ((i + 2 * len(hits)) % 6) < 80]
        state[index] ^= 1
        hits.append(("日报 周报 年报 月报 内部报告 自动扣费".split()[index], at))
    transcript = [re.sub(r"[。！.!，,\s]", "", r[2]) for r in rows if r[0] == "final"]
    expected = "日报" if name == "daily" else "月报"
    target = [t for key, t in hits if key == expected]
    stale = [t for key, t in hits if key == "日报" and onset is not None]
    activity = next((t for t in times("activity") if onset is not None and t >= onset), None)
    # A successful trial needs a complete device chain from the correct turn.
    turn = "2" if name == "interrupt" else "1"
    chain = [times("lastEnd"), times("opening" + turn), times("frame" + turn), times("granted" + turn),
             target, times("verified", turn), times("jobExit", turn), times("end")]
    ok = (all(len(v) == 1 for v in chain) and chain == sorted(chain)
          and len(hits) == len(target) == len(times("verified")) == 1
          and end <= target[0] <= one("verified")
          and "".join(map(str, state)) == rows[-1][2]
          and not any(times(k) for k in ("failed", "stop", "idle", "superseded", "unmatched")))
    def sole(key):
        found = times(key, "1")
        return found[0] if len(found) == 1 else None

    request = sole("cancelJob")
    exit_time = sole("jobExit") if request is not None and request <= (sole("jobExit") or -1) else None
    fast = sole("fastBrake")
    if name == "interrupt":
        trigger = fast if fast is not None else activity
        chain = [times("opening1"), times("active"), times("revision"), [trigger] if trigger else [],
                 times("cancelJob", "1"), times("cancelled", "1"), times("taskCancelled", "1"),
                 times("jobExit", "1"), times("lastEnd"), times("opening2"), times("verified", "2"), times("jobExit", "2")]
        ok = (ok and len(times("jobExit")) == 2 and transcript == ["勾选日报", "勾选月报"] and all(len(v) == 1 for v in chain)
              and chain == sorted(chain) and len(times("cancelJob")) == len(times("cancelled")) == 1)
    else:
        expected_text = "勾选日报不对改成月报" if name.startswith("pause") else "勾选" + expected
        ok = (ok and transcript == [expected_text] and not times("cancelJob") and not times("cancelled")
              and len(times("jobExit")) == 1
              and end <= one("opening1") <= target[0] <= one("verified") <= one("jobExit"))
    return dict(trial=name, passed=ok, transcript=transcript, hits=[key for key, _ in hits],
                job_events=[r[0] for r in rows if r[0] in {"failed", "uncertain", "cancelled", "taskCancelled"}],
                prior_hits=len(stale), prior_hits_after_onset=sum(t >= onset for t in stale),
                onset_to_last_old_hit_ms=ms(stale[-1] if stale else None, onset),
                onset_to_fast_brake_ms=ms(fast, onset),
                onset_to_activity_ms=ms(activity, onset), onset_to_cancel_request_ms=ms(request, onset),
                onset_to_first_exit_ms=ms(exit_time, onset),
                end_to_target_ms=ms(target[0], end) if len(target) == 1 else None)


def score(events):
    if not all(math.isfinite(t) and 0 <= t < 185 for _, t, *_ in events) or any(
            x[1] > y[1] for x, y in zip(events, events[1:])):
        raise ValueError("Invalid clock")
    if ([r[0] for r in events[:3]] != ["connect", "ask", "policy"] or events[-1][0] != "done"
            or [r[0] for r in events if r[0] in {"ask", "policy", "done", "connect"}] != ["connect", "ask", "policy", "done"]):
        raise ValueError("Missing or repeated strategy acquisition")
    policy = json.loads(events[2][2])
    if (set(policy) != {"check", "uncheck"} or sorted(policy["check"]) != ["r6", "t3", "z9"]
            or policy["uncheck"] != []):
        raise ValueError("Invalid directional strategy")
    if events[-1][1] - events[2][1] > 45:
        raise ValueError("Strategy outlived its 45-second limit")
    starts = [i for i, r in enumerate(events) if r[0] == "begin"]
    if not starts or starts[0] != 3 or [events[i][2] for i in starts] != CASES:
        raise ValueError("Unexpected trial set")
    return [judge(name, events[i:j]) for name, i, j in zip(CASES, starts, starts[1:] + [len(events) - 1])]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("--extract", type=Path, help="Write normalized events from a raw strategy log")
    a = p.parse_args()
    events = extract(a.source) if a.extract else json.loads(a.source.read_text())
    if a.extract:
        with a.extract.open("x") as f:
            json.dump(events, f, indent=2, ensure_ascii=False)
            f.write("\n")
    scores = score(events)
    print(json.dumps(scores, indent=2, ensure_ascii=False))
    sys.exit(int(not all(row["passed"] for row in scores)))
