"""Independently re-grade the frozen check pair without running an adapter."""
import json
import arena
import compare
import suite as s

def replay():
    root = s.HERE / 'evidence'
    original = {name: sha for sha, name in
                (line.split() for line in (root / 'sources.sha256').read_text().splitlines())}
    saved = json.loads((root / 'pair.json').read_text())
    reports = []
    for name in ('responsive', 'delayed'):
        folder = root / name
        run = json.loads((folder / 'run.json').read_text())
        raw = (folder / 'judge.json').read_bytes()
        s.check(run['configuration'] == name and run['protocol'] == arena.PROTOCOL)
        s.check(run['selection'] == 'check' and run['evidence'] == 'headless-stdio')
        s.check(run['scorer'] == original['suite.py'] and run['runner'] == original['arena.py'])
        s.check(s.digest(raw) == saved['plan'] == run['plan_sha256'])
        plan = json.loads(raw)
        s.check(plan['jobs'] == s.schedule(plan['seed'], reference=True))
        jobs = arena.subset(plan['jobs'], 'check')
        rows = [json.loads(line) for line in (folder / 'rows.jsonl').read_text().splitlines()]
        s.check([r['id'] for r in rows] == run['selected'] == [j['id'] for j in jobs])
        reports.append(s.summarize(jobs, rows, folder))
    tracks = {}
    for track in ('grid','voice','work'):
        batch = [j for j in jobs if j['track'] == track]
        tracks[track] = dict(A=reports[0]['summary'][track], B=reports[1]['summary'][track],
                             **compare.paired(batch, *reports))
    result = dict(plan=s.digest(raw),selection='check',A='responsive',B='delayed',tracks=tracks)
    s.check(result == saved, 're-scored results differ from archive')
    return result

if __name__ == '__main__':
    print(compare.markdown(replay()))
