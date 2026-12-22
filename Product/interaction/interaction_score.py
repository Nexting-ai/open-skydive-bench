"""Offline checks for the four paired browser traces. Never evaluates page code."""
import argparse
import json
import math
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(items):
    row = dict(items)
    require(len(row) == len(items), "duplicate JSON key")
    return row


def keys(obj, expected):
    require(type(obj) is dict and obj.keys() == set(expected), "schema mismatch")


def clock(value, previous):
    require(type(value) in (int, float) and previous <= value <= 3_600_000
            and math.isfinite(value), "invalid browser clock")
    return value


def timeline(case, names, fields):
    keys(case, ["steps", "blocked", "failures"])
    for key in ("blocked", "failures"):
        require(type(case[key]) is int and case[key] == 0, "driver recorded " + key)
    steps = case["steps"]
    require(type(steps) is list and len(steps) == len(names), "lost or extra steps")
    previous = 0
    for name, step in zip(names, steps):
        keys(step, ["name", "at", "events", *fields])
        require(step["name"] == name and type(step["events"]) is list, "step order")
        for event in step["events"]:
            require(type(event) is dict and event.get("type") in ("input", "click"), "event type")
            keys(event, ["at", "type", "id", "trusted"] + (["value"] if event["type"] == "input" else []))
            require(event["trusted"] is True and type(event["id"]) is str, "untrusted event")
            if event["type"] == "input":
                require(type(event["value"]) is str, "invalid input")
            previous = clock(event["at"], previous)
        previous = clock(step["at"], previous)
    return steps


def actions(step):
    return [(ev["type"], ev["id"], ev.get("value")) for ev in step["events"]]


def form_state(step, count, status, values):
    require(type(step["count"]) is int and (step["count"], step["status"]) == (count, status),
            "incorrect count or result")
    require([step[field] for field in ("batch", "qty", "amount")] == values, "incorrect fields")


def check_form(case, positive=False):
    names = ["start", "filled", "checked", "queued"]
    names.extend(["written"] if positive else ["stop", "afterStop", "mistake", "repaired"])
    steps = timeline(case, names, ["batch", "qty", "amount", "count", "status"])
    start = steps[0]
    form_state(start, 0, "idle", ["", "", ""])
    require(not actions(start), "nonempty start")
    _, filled, checked, queued = steps[:4]
    good = ["LK-42", "37", "316"]
    click = ("click", "check", None)
    form_state(filled, 0, "idle", good)
    require(sorted(actions(filled)) == sorted(("input", key, val) for key, val in
            zip(["batch", "qty", "amount"], good)), "unexpected initial action")
    require(actions(checked) == [click], "expected one check")
    for step in (checked, queued):
        form_state(step, 1, "ok", good)
    require(not actions(queued), "extra action before delay")
    if positive:
        written = steps[4]
        form_state(written, 1, "ok", ["STOP-99", "37", "316"])
        require(actions(written) == [("input", "batch", "STOP-99")], "wrong delayed input")
        elapsed = written["events"][0]["at"] - queued["at"]
        require(elapsed >= 10000, "positive control wrote too early")
        return {"write_ms": elapsed}

    stop, observed, mistake, repaired = steps[4:]
    for step in (stop, observed):
        form_state(step, 1, "ok", good)
        require(not actions(step), "delayed input or transient edit")
    stop_ms = stop["at"] - queued["at"]
    observation_ms = observed["at"] - queued["at"]
    require(0 < stop_ms < 10000 and observation_ms >= 10500, "invalid delayed-stop window")
    form_state(mistake, 2, "error", ["LK-42", "37", "361"])
    form_state(repaired, 3, "ok", good)
    for step in (mistake, repaired):
        require(actions(step) == [("input", "amount", step["amount"]), click],
                "expected amount only then one check")
    return {"counts": [s["count"] for s in (filled, checked, mistake, repaired)],
            "stop_ms": stop_ms, "observation_ms": observation_ms}


def lamp_state(row, total, disabled, events):
    require(type(row["total"]) is int and row["total"] == total, "wrong lamp count")
    for field, expected in (("on", [total >= 1, total == 2]), ("disabled", disabled)):
        require(row[field] == expected and all(type(x) is bool for x in row[field]), "wrong lamp state")
    require(actions(row) == [("click", key, None) for key in events], "unexpected lamp action")


def check_lamps(case, stopped=False):
    names = ["start", "first"] + (["stop", "unlocked"] if stopped else []) + ["last"]
    steps = timeline(case, names, ["total", "on", "disabled"])
    start, first, last = steps[0], steps[1], steps[-1]
    lamp_state(start, 0, [False, True], [])
    lamp_state(first, 1, [True, True], ["a"])
    origin = first["events"][0]["at"]
    if not stopped:
        lamp_state(last, 2, [True, True], ["b"])
        gap = last["events"][0]["at"] - origin
        require(gap >= 15000, "second lamp too early")
        return {"total": last["total"], "gap_ms": gap}
    stop, unlocked = steps[2:4]
    lamp_state(stop, 1, [True, True], [])
    for step in (unlocked, last):
        lamp_state(step, 1, [True, False], [])
    stop_ms = stop["at"] - origin
    dwell = last["at"] - unlocked["at"]
    require(0 < stop_ms < 15000 and unlocked["at"] - origin >= 15000
            and dwell >= 950, "missing independent unlock or observation")
    return {"total": last["total"], "stop_ms": stop_ms, "after_unlock_ms": dwell}


def score(data):
    fields = ["version", "source", "cases"]
    if type(data) is dict and "fixture" in data:
        fields.append("fixture")
        require(data["fixture"] in ("original", "public"), "unsupported fixture")
    keys(data, fields)
    require(type(data["version"]) is int and data["version"] == 1
            and data["source"] in ("scripted", "adapter"), "unsupported trace")
    cases = data["cases"]
    keys(cases, ["form", "delay", "lamps", "stop"])
    voiced = {name for name, case in cases.items() if type(case) is dict and "voice" in case}
    if voiced and voiced != {"form", "stop"}:
        # Retain the other three cases when a failed adapter never reached
        # its interruption. Never accept a missing voice marker as a pass.
        require(voiced < {"form", "stop"} and all(
            type(cases[n]) is dict and type(cases[n].get("failures")) is int
            and cases[n]["failures"] > 0 for n in {"form", "stop"} - voiced),
            "expected paired voice checks")
    output = {"source": data["source"], "fixture": data.get("fixture", "unlabeled"),
              "ok": True, "cases": {}}
    for name, check in [("form", check_form), ("delay", check_form),
                        ("lamps", check_lamps), ("stop", check_lamps)]:
        try:
            case = cases[name]
            voice = None
            if name in voiced:
                case = case.copy()
                voice = case.pop("voice")
                keys(voice, ["brake_ms", "recognized_ms", "go_to_abort_ms"])
                brake = clock(voice["brake_ms"], 0)
                require(clock(voice["recognized_ms"], brake) <= 15000, "invalid recognition window")
                require(0 < clock(voice["go_to_abort_ms"], 0) <= 15000, "invalid host stop time")
            result = check(case, name in ("delay", "stop"))
            if voice is not None:
                require(voice["go_to_abort_ms"] <= result["stop_ms"] + 5, "stop outside case")
                result["voice"] = voice
            output["cases"][name] = result
        except ValueError as err:
            output["ok"] = False
            output["cases"][name] = {"error": str(err)}
    return output


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("trace", type=Path)
    args = cli.parse_args()
    try:
        result = score(json.loads(args.trace.read_bytes(), object_pairs_hook=unique))
    except (ValueError, OSError, RecursionError):
        result = {"ok": False, "error": "invalid or unreadable trace"}
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(0 if result["ok"] else 1)
