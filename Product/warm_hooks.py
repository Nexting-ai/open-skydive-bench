"""Instrument only the disposable BenchProbe copy made by check-product --build-warm."""
from pathlib import Path


def instrument(source):
    hooks = [
        ('        process = child', '        print("launched", child.processIdentifier); fflush(nil)\n'),
        ('    private func write(_ object:', '    var benchPID: Int32 { process?.processIdentifier ?? -1 }\n'),
        ('        let line = data, generation = owner',
         '        let benchTurn = object["method"] as? String == "turn/start" || object["type"] as? String == "user"\n'),
        ('            status = L("Replying")',
         '            if answer.isEmpty && !delta.isEmpty { print("reply", CACurrentMediaTime()); fflush(nil) }\n'),
    ]
    write = '                try input.write(contentsOf: line)'
    for anchor, before in hooks + [(write, '')]:
        if source.count(anchor) != 1:
            raise ValueError(f'Review timing hook for this version: {anchor.strip()}')
        source = source.replace(anchor, before + anchor)
    return 'import QuartzCore\n' + source.replace(
        write, write + '\n                if benchTurn { print("pipe", CACurrentMediaTime()); fflush(nil) }')


if __name__ == '__main__':
    copy = Path('Sources/BenchProbe/VoiceAgent.swift')
    copy.write_text(instrument(copy.read_text()))
