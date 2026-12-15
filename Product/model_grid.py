"""Replay the visible Fastest target sequence through a real, dedicated agent session."""
import argparse
import csv
import hashlib
from pathlib import Path
import shutil
import subprocess
from live_cases import prepare_first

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
    task = cli.add_mutually_exclusive_group()
    task.add_argument('--symbols', action='store_true')
    task.add_argument('--natural', action='store_true', help='Checkbox task with ordinary wording and the live product tool list')
    task.add_argument('--policy', action='store_true')
    task.add_argument('--plan', action='store_true')
    task.add_argument('--redirect', action='store_true')
    cli.add_argument('--session', required=True)
    cli.add_argument('--run', type=int, choices=range(1,100))
    cli.add_argument('--use-account', action='store_true', required=True)
    args = cli.parse_args()
    root = args.root.resolve()
    if args.redirect and args.client != 'codex':
        cli.error('In-turn image updates require Codex')
    name = 'symbols' if args.symbols else 'visual-grid'
    if args.plan or args.redirect:
        name = 'plan' if args.plan else 'redirect'
    if args.policy or args.natural:
        name = 'natural' if args.natural else 'policy'
    out = root/(name if args.run is None else f'{name}-{args.run}')
    out.mkdir(mode=0o700)
    shutil.copy2(HERE/'virtual-board', out/'virtual-board')
    shutil.copy2(args.probe.resolve(), out/'BenchProbe')
    if args.redirect:
        (out/'redirect').touch()
        args.symbols = True
    if args.natural:
        (out/'natural').touch()
    if args.policy or args.natural:
        (out/'policy').touch()
    if args.plan:
        (out/'plan').touch()
        args.symbols = True
    order = symbol_cells() if args.symbols else cells()
    if args.symbols:
        (out/'symbols').touch()
    (out/'sequence').write_text('\n'.join(map(str, order)))
    prepare_first(out)
    with (out/'events').open('w') as log:
        subprocess.run([args.probe.resolve(),'--model-grid',args.client,args.session,out],cwd=root,
                       stdout=log,stderr=subprocess.STDOUT,timeout=170,check=True)
    if not (out/'actions').is_file() or 'display ' not in (out/'actions').read_text():
        raise SystemExit('No image delivered')


if __name__ == '__main__':
    main()
