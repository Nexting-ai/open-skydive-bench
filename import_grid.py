"""Convert a single 16x16 BlueGrid realtime log; keep failed and missing trials visible."""
import json
import sys

with open(sys.argv[1]) as log:
    for seq, line in enumerate(log, 1):
        data = json.loads(line)
        hit, shown = data["hit"], data["shown"]
        if (data["mode"] != "realtime" or data["n"] != 16 or data["seq"] != seq
                or data["warmup"] != (seq <= 3) or hit["seq"] != seq or shown["seq"] != seq):
            raise ValueError("Unexpected run or sequence")
        if seq <= 3:
            continue
        valid = (hit["method"] == "mouse" and hit["ok"] is True
                 and 0 <= hit["cell"] < 256 and hit["cell"] == shown["cell"] == data["detected"])
        row = dict(attempt=seq-3, outcome="ok" if valid else "wrong")
        if valid:
            row.update(receipt="correct_cell", events=dict(submit=0, hit=1000*(hit["time"]-shown["submitted"])))
        print(json.dumps(row))
