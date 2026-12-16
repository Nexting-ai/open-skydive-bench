"""Build the existing live probe in a disposable directory with timestamp hooks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
BENCH = HERE.parents[1]


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise ValueError(f'Review the interruption probe for this source version: {before!r}')
    return text.replace(before, after)


def instrument(folder):
    """Run once on Sources/BenchProbe after copying. Never edit production sources."""
    if folder.name != 'BenchProbe' or not (folder / 'LiveAgent.swift').exists():
        raise ValueError('Not a benchmark build')
    entry = folder / 'BenchMain.swift'
    anchor = '        let args = Array(CommandLine.arguments.dropFirst())'
    entry.write_text(replace_once(entry.read_text(), anchor, anchor + '''
        guard args == ["--guide-frames"] || (args.count == 7 &&
              ["--real-agent","--connected-local"].contains(args[0]) &&
              ["codex","claude"].contains(args[1]) && UUID(uuidString: args[2]) != nil)
        else { exit(2) }
'''))
    voice = folder / 'VoiceAgent.swift'
    text = 'import QuartzCore\n' + voice.read_text()
    anchor = '        let line = data, generation = owner'
    text = replace_once(text, anchor, '''
        let benchCancel = (object["method"] as? String == "turn/interrupt") ||
            (object["type"] as? String == "control_request" &&
             (object["request"] as? VoiceJSON)?["subtype"] as? String == "interrupt")
''' + anchor)
    anchor = '                try input.write(contentsOf: line)'
    text = replace_once(text, anchor, anchor + '''
                if benchCancel { print("cancelWritten", CACurrentMediaTime()); fflush(nil) }''')
    anchor = '            if let message = codex?.interrupt()'
    text = replace_once(text, anchor, '''            print("revokeRequested", CACurrentMediaTime()); fflush(nil)
''' + anchor)
    anchor = '        if event["interrupted"] as? Bool == true {'
    text = replace_once(text, anchor, anchor + '''
            let benchTurn = (obj["params"] as? VoiceJSON)?["turn"] as? VoiceJSON
            if codex != nil && benchTurn?["status"] as? String == "interrupted" {
                print("turnInterrupted", CACurrentMediaTime())
            } else if claude != nil && obj["type"] as? String == "control_response" {
                print("interruptAccepted", CACurrentMediaTime())
            } else {
                print("unconfirmedInterrupt", CACurrentMediaTime())
            }
            fflush(nil)''')
    voice.write_text(text)
    live = folder / 'LiveAgent.swift'
    text = live.read_text()
    anchor = '            mark("stable")'
    text = replace_once(text, anchor, anchor + '''
            let expected: SessionAction = count == 1 ? .square(.blue, repeatOnChange: true) : .square(.red, repeatOnChange: false)
            mark(SessionAction(text) == expected ? "matched" : "mismatch")''')
    live.write_text(text)
    replay = folder / 'SessionReplay.swift'
    text = replace_once(replay.read_text(), '        var turn = 0', '''        var benchRunning = false
        var turn = 0''')
    anchor = '                record("revision")'
    text = replace_once(text, anchor, '''                record(benchRunning ? "activeAtRevision" : "idleAtRevision")
''' + anchor)
    text = replace_once(text, '            if second { cancel() }', '''            if second {
                let running = benchRunning
                cancel()
                record(running ? "localStopped" : "idleWhenStopped")
            }''')
    anchor = '            work = Task { [self] in'
    text = replace_once(text, anchor, anchor + '''
                benchRunning = true
                defer {
                    benchRunning = false
                    if current == 1 { record("firstTaskEnded") }
                }''')
    anchor = '            record("stable")'
    text = replace_once(text, anchor, anchor + '''
            let expected: SessionAction = turn == 0 ? .square(.blue, repeatOnChange: true) : .square(.red, repeatOnChange: false)
            record(SessionAction(text) == expected ? "matched" : "mismatch")''')
    replay.write_text(text)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(source, base):
    source, base = source.resolve(strict=True), base.resolve(strict=True)
    temp = Path(tempfile.mkdtemp(prefix='interrupt-', dir=base))
    checks = temp / 'Product'
    checks.mkdir()
    for path in [*(BENCH / 'Product').glob('*.swift'), BENCH / 'Product/virtual-board']:
        shutil.copy2(path, checks)
    shutil.copy2(__file__, checks / 'interrupt.py')
    # Keep the normal check-product entry untouched. This job compiles only BenchProbe.
    shell = (BENCH / 'check-product').read_text()
    shell = replace_once(shell, 'build=(nexting-swift sky-product)', '''
python3 -B checks/interrupt.py --instrument
shasum -a 256 Sources/BenchProbe/*.swift >> "$out/sources.sha256"
build=(nexting-swift sky-p0-interrupt)''')
    shell = replace_once(shell, 'targets=()', 'targets=(--product BenchProbe)')
    script = temp / 'check-product'
    script.write_text(shell)
    env = dict(os.environ, OPENSKY_SOURCE=str(source), OPENSKY_BENCH_ROOT=str(temp), TMPDIR=str(temp))
    try:
        result = subprocess.run(['/bin/bash', script, '--build-live'], cwd=temp,
                                env=env, check=True, stdout=subprocess.PIPE, text=True)
    except subprocess.CalledProcessError as error:
        print(error.stdout)
        raise
    probe = Path(result.stdout.strip().splitlines()[-1])
    directory = probe.parents[1]
    manifest = {
        'probe_sha256': digest(probe), 'board_sha256': digest(probe.parent / 'virtual-board'),
        'sources_sha256': digest(directory / 'sources.sha256'),
        'build_script_sha256': digest(Path(__file__)),
        'product_base': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source, text=True).strip(),
        'bench_base': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=BENCH, text=True).strip(),
    }
    (directory / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(probe)


if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['--instrument']:
        instrument(Path('Sources/BenchProbe'))
    else:
        ap = argparse.ArgumentParser(description=__doc__)
        ap.add_argument('source', type=Path)
        ap.add_argument('base', type=Path)
        args = ap.parse_args()
        build(args.source, args.base)
