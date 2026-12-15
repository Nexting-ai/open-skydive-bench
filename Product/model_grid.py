"""Replay the visible Fastest target sequence through a real, dedicated agent session."""
import argparse
import csv
import hashlib
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent


def cells():
    with (HERE/'latency/visible.csv').open() as handle:
        changes = [int(r['cell_0_based']) for r in csv.DictReader(handle) if r['lane']=='fastest']
    if len(changes) != 323 or any(not 0 <= n < 256 for n in changes):
        raise ValueError('Invalid target sequence')
    return changes


def symbol_cells():
    # Unrelated to the published video and deliberately not a color task.
    result = []
    for n in range(512):
        cell = hashlib.sha256(f'visual-plus-v1/{n}'.encode()).digest()[0]
        if cell not in result[-4:]:
            result.append(cell)
        if len(result) == 323:
            return result
    raise ValueError('Incomplete test sequence')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('probe', type=Path)
    cli.add_argument('client', choices=('codex','claude'))
    cli.add_argument('root', type=Path)
    cli.add_argument('--symbols', action='store_true')
    cli.add_argument('--session', required=True)
    cli.add_argument('--run', type=int, choices=range(1,100))
    cli.add_argument('--use-account', action='store_true', required=True)
    args = cli.parse_args()
    root = args.root.resolve()
    name = 'symbols' if args.symbols else 'visual-grid'
    out = root/(name if args.run is None else f'{name}-{args.run}')
    out.mkdir(mode=0o700)
    shutil.copy2(HERE/'virtual-board', out/'virtual-board')
    shutil.copy2(args.probe.resolve(), out/'BenchProbe')
    order = symbol_cells() if args.symbols else cells()
    if args.symbols:
        (out/'symbols').touch()
    (out/'sequence').write_text('\n'.join(map(str, order)))
    with (out/'events').open('w') as log:
        subprocess.run([args.probe.resolve(),'--model-grid',args.client,args.session,out],cwd=root,
                       stdout=log,stderr=subprocess.STDOUT,timeout=170,check=True)
    if not (out/'actions').is_file() or 'display ' not in (out/'actions').read_text():
        raise SystemExit('No image delivered')


if __name__ == '__main__':
    main()
