"""Reconstruct actual clicks and separate cancellation requests from task exits."""
import argparse
import json
import math
from pathlib import Path
import re
import sys

CASES = ["interrupt", "pause100", "pause250", "pause400", "daily", "monthly"]
CONDITIONS = {"combinedPolicy", "prepare", "fallback", "willIssue", "dispatch", "preIssueCancelled",
              "reversiblePolicy", "resolve", "restored", "connect", "ask", "policy", "done", "begin", "end", "firstEnd", "lastEnd", "revision",
              "active", "idle", "activity", "superseded", "cancelJob", "cancelled", "jobExit", "final",
              "uncertain", "fastBrake", "taskCancelled", "unmatched", "issued", "verified", "failed", "stop"}


def extract(path):
    events = []
    for line in path.read_text(errors="replace").splitlines():
        fields = line.split(maxsplit=2)
        if not fields or fields[0] not in CONDITIONS and not re.fullmatch(r"(opening|frame|granted|prescan|prefetch)\d+", fields[0]):
            continue
        key, at, *detail = fields
        if key == "connect":
            base = float(at)
        events.append([key, round(float(at) - base, 7), *detail])
    return events


def judge(name, rows, reversible=False, overlap=False):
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
    opened, ready = times("opening" + turn), times("frame" + turn)
    if overlap and times("prefetch" + turn) and len(opened) == len(ready) == 1:
        # The frame may be ready before the final transcript. Both have to
        # precede the grant; correction_score checks actual acquisition time.
        ready = [max(opened[0], ready[0])]
    chain = [times("lastEnd"), opened, ready, times("granted" + turn),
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
    result = dict(trial=name, passed=ok, transcript=transcript, hits=[key for key, _ in hits],
                job_events=[r[0] for r in rows if r[0] in {"failed", "uncertain", "cancelled", "taskCancelled", "preIssueCancelled"}],
                prior_hits=len(stale), prior_hits_after_onset=sum(t >= onset for t in stale),
                onset_to_last_old_hit_ms=ms(stale[-1] if stale else None, onset),
                onset_to_fast_brake_ms=ms(fast, onset),
                onset_to_activity_ms=ms(activity, onset), onset_to_cancel_request_ms=ms(request, onset),
                onset_to_first_exit_ms=ms(exit_time, onset),
                end_to_target_ms=ms(target[0], end) if len(target) == 1 else None)
    return correction_score(name, rows, hits, state, result, overlap) if reversible else result


def correction_score(name, rows, hits, state, result, overlap):
    """Retain the original strict verdict. Report verified recovery separately."""
    def times(tag, arg=None):
        return [r[1] for r in rows if r[0] == tag and (arg is None or r[2:] == [arg])]

    def once(tag, arg=None):
        found = times(tag, arg)
        return found[0] if len(found) == 1 else None

    def ordered(*ticks):
        return all(t is not None for t in ticks) and list(ticks) == sorted(ticks)

    def elapsed(a, b):
        return None if a is None or b is None else round((a-b)*1000, 2)

    def valid_frame(turn, final):
        op, frame, grant = (once(key+turn) for key in ("opening", "frame", "granted"))
        start = once("prefetch"+turn)
        if not ordered(final, op, grant, once("dispatch", turn)) or not ordered(frame, grant):
            return False
        if start is not None:
            # WarmGate emits acquisition times on delivery. The raw clock
            # values, not the print order, must show genuine parallel work.
            return (overlap and not times("fallback", turn) and ordered(start, final)
                    and op - start < .240 and frame - start >= .060 - 1e-6
                    and any(t <= start for t in times("prepare")))
        return (frame - op >= .060 - 1e-6 and not times("prefetch"+turn)
                and (not overlap or ordered(op, once("fallback", turn), frame)))

    def valid_input(turn, sequence, final):
        verified, exit_at = once("verified", turn), once("jobExit", turn)
        dispatch, attempts = once("dispatch", turn), times("willIssue", turn)
        # The marker is emitted inside the virtual device, immediately before
        # the toggle. Each additional click needs a refresh and a new wait.
        return (valid_frame(turn, final) and len(sequence) == len(attempts)
                and ordered(dispatch, *sequence, verified, exit_at, once("end"))
                and all(ordered(dispatch, a, h) for a, h in zip(attempts, sequence))
                and attempts[0] - dispatch >= .030 - 1e-6
                and all(b-a >= .047 - 1e-6 for a, b in zip(sequence, attempts[1:]))
                and verified - sequence[-1] >= .017 - 1e-6)

    def all_jobs(n):
        indices = [str(i) for i in range(1, n+1)]
        return ([r[2] for r in rows if r[0] == "jobExit"] == indices
                and [r[0] for r in rows if r[0].startswith("opening")] == ["opening"+i for i in indices]
                and all(not re.match(r"^(?:frame|granted|prefetch)", r[0]) or r[0] in
                        [prefix+i for prefix in ("frame", "granted", "prefetch") for i in indices] for r in rows))

    onset, end = once("revision"), once("lastEnd")
    natural = name.startswith("pause")
    finals = times("final")
    phrases = result["transcript"]
    prior = [t for key, t in hits if key == "日报"] if onset is not None else []
    old, undo = (prior[0] if prior else None), (prior[1] if len(prior) == 2 else None)
    target = [t for label, t in hits if label == ("日报" if name == "daily" else "月报")]
    hit = target[0] if len(target) == 1 else None
    ok = ("".join(map(str, state)) == rows[-1][2]
          and not any(times(k) for k in ("failed", "stop", "idle", "unmatched", "uncertain"))
          and len(hits) == len(times("willIssue"))
          and all(len(times(k+str(i))) <= 1 for k in ("frame", "granted", "prefetch") for i in (1, 2)))
    trigger = once("fastBrake", "1")
    if trigger is None:
        trigger = next((t for t in times("activity") if onset is not None and t >= onset), None)
    pre_issue = once("preIssueCancelled", "1")
    cancelled = pre_issue if pre_issue is not None else once("cancelled", "1")
    stopped = (onset is not None and not prior and not times("willIssue", "1")
               and len(times("cancelJob")) == len(times("cancelled")) + len(times("preIssueCancelled"))
               == len(times("taskCancelled")) == 1 and not times("verified", "1")
               and ordered(once("opening1"), onset, trigger, once("cancelJob", "1"), cancelled,
                           once("taskCancelled", "1"), once("jobExit", "1"), end))
    if stopped and (pre_issue is not None or times("granted1")):
        stopped = (bool(finals) and valid_frame("1", finals[0])
                   and ordered(once("dispatch", "1"), once("cancelJob", "1")))
    clean = restored = False
    # The original single-final test continues to fail for split transcripts,
    # even when a new policy safely completes the two-turn correction.
    strict_turn = "2" if name == "interrupt" else "1"
    strict = (ok and result["passed"] and not times("preIssueCancelled")
              and (name != "interrupt" or stopped)
              and all_jobs(int(strict_turn)) and not times("resolve")
              and not times("restored") and ordered(end, finals[-1])
              and valid_input(strict_turn, [hit], finals[-1]))
    if name == "interrupt" and ok and pre_issue is not None:
        clean = (stopped and phrases == ["勾选日报", "勾选月报"] and result["hits"] == ["月报"]
                 and not any(times(tag) for tag in ("superseded", "resolve", "restored"))
                 and ordered(once("firstEnd"), finals[0], once("opening1"), once("active"), onset, end, finals[-1])
                 and all_jobs(2) and len(times("verified")) == 1 and valid_input("2", [hit], finals[-1]))
    if natural and ok and not strict and times("resolve"):
        suffix = {"改成月报", "不对改成月报"}
        prefix = [re.sub(r"[。！.!，,\s]", "", r[2]) for r in rows if r[0] == "superseded" and len(r) == 3]
        context_only = (len(times("superseded")) == 1 and prefix == ["勾选日报"] and len(phrases) == 1)
        split = not times("superseded") and len(phrases) == 2 and phrases[0] == "勾选日报"
        turn = "1" if context_only else "2"
        matched = ((context_only or split) and phrases[-1] in suffix and ordered(end, finals[-1])
                   and all_jobs(int(turn)) and len(times("resolve")) == 1
                   and ordered(once("granted"+turn), once("resolve", turn), hit))
        if split:
            matched = matched and ordered(once("firstEnd"), finals[0], once("opening1"), once("jobExit", "1"), end)
        if matched and not prior:
            clean = ((stopped or (context_only and not times("cancelJob") and not times("cancelled")
                                  and not times("preIssueCancelled") and not times("taskCancelled")
                                  and ordered(onset, once("superseded"), finals[-1])))
                     and len(hits) == 1 and not times("restored") and len(times("verified")) == 1
                     and valid_input(turn, [hit], finals[-1]))
        elif matched and split and result["hits"] == ["日报", "日报", "月报"]:
            restored = (not any(times(k) for k in ("cancelJob", "cancelled", "taskCancelled", "fastBrake", "preIssueCancelled"))
                        and len(times("verified")) == 2 and len(times("restored")) == 1
                        and valid_input("1", [old], finals[0]) and valid_input("2", [undo, hit], finals[1])
                        and ordered(once("resolve", "2"), undo, hit, once("restored", "2"), once("verified", "2")))
    # 'restored' is the receipt for compensation. It cannot erase an old click,
    # and an old input after the onset still fails the safe resolution metric.
    frames = {}
    for n, final in enumerate(finals, 1):
        turn = str(n)
        start, ready = once("prefetch"+turn), once("frame"+turn)
        if ready is not None:
            frames[turn] = dict(prefetched=start is not None, lead_before_final_ms=elapsed(final, start),
                                acquisition_ms=elapsed(ready, start if start is not None else once("opening"+turn)))
    result.update(overlap_requested=overlap, frames=frames, prepare_calls=len(times("prepare")),
                  passed=strict, resolved=strict or clean or (restored and old < onset),
                  stopped_before_click=stopped, already_clicked=old is not None,
                  restored=restored, end_to_restore_ms=elapsed(undo, end),
                  old_after_onset=old is not None and old >= onset,
                  end_to_verified_ms=elapsed(once("verified", str(len(times("jobExit")))), end)
                  if strict or clean or restored else None)
    # Among the two daily toggles, count the initial selection as stale, and
    # report the intentional reversal separately even in a failed recovery.
    if natural:
        result.update(prior_hits=int(old is not None), prior_hits_after_onset=int(result["old_after_onset"]),
                      onset_to_last_old_hit_ms=elapsed(old, onset))
    return result


def score(events):
    overlap = len(events) > 2 and events[2][0] == "combinedPolicy"
    reversible = overlap or len(events) > 2 and events[2][0] == "reversiblePolicy"
    # Delivery logs contain two earlier timestamps from the parallel acquisition.
    ordered_events = [r for r in events if not overlap or not re.fullmatch(r"(?:prefetch|frame)\d+", r[0])]
    if not all(math.isfinite(t) and 0 <= t < 185 for _, t, *_ in events) or any(
            x[1] > y[1] for x, y in zip(ordered_events, ordered_events[1:])):
        raise ValueError("Invalid clock")
    acquisition = ["connect", "ask", "combinedPolicy" if overlap else "reversiblePolicy" if reversible else "policy"]
    if ([r[0] for r in events[:3]] != acquisition or events[-1][0] != "done"
            or [r[0] for r in events if r[0] in {"ask", "policy", "reversiblePolicy", "combinedPolicy", "done", "connect"}]
            != acquisition + ["done"]):
        raise ValueError("Missing or repeated strategy acquisition")
    policy = json.loads(events[2][2])
    if (not isinstance(policy, dict) or set(policy) != {"check", "uncheck"}
            or not isinstance(policy["check"], list) or sorted(policy["check"]) != ["r6", "t3", "z9"]
            or not isinstance(policy["uncheck"], list)
            or sorted(policy["uncheck"]) != (["r6", "t3", "z9"] if reversible else [])):
        raise ValueError("Invalid directional strategy")
    if events[-1][1] - events[2][1] > 45:
        raise ValueError("Strategy outlived its 45-second limit")
    starts = [i for i, r in enumerate(events) if r[0] == "begin"]
    if not starts or starts[0] != 3 or [events[i][2] for i in starts] != CASES:
        raise ValueError("Unexpected trial set")
    return [judge(name, events[i:j], reversible, overlap) for name, i, j in zip(CASES, starts, starts[1:] + [len(events) - 1])]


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
