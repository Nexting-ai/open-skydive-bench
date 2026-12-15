"""Instrument only the disposable BenchProbe copy made by check-product --build-warm."""
from pathlib import Path


def instrument(source):
    hooks = [
        ('        process = child', '        print("launched", child.processIdentifier); fflush(nil)\n'),
        ('    private func write(_ object:', '    var benchPID: Int32 { process?.processIdentifier ?? -1 }\n'),
        ('        let line = data, generation = owner',
         '        #if STREAM_TURNS\n        let packet = StreamTurns.packet(object, submitted: submitted)\n        #endif\n'
         '        let benchTurn = object["method"] as? String == "turn/start" || object["type"] as? String == "user"\n'),
        ('        let event = codex?.receive(obj)',
         '        #if STREAM_TURNS\n        StreamTurns.received(obj)\n'
         '        defer { StreamTurns.rendered(answer, completed: completed) }\n        #endif\n'),
        ('            status = L("Replying")',
         '            if answer.isEmpty && !delta.isEmpty { print("reply", CACurrentMediaTime()); fflush(nil) }\n'),
    ]
    write = '                try input.write(contentsOf: line)'
    for anchor, before in hooks + [(write, '')]:
        if source.count(anchor) != 1:
            raise ValueError(f'Review timing hook for this version: {anchor.strip()}')
        source = source.replace(anchor, before + anchor)
    return 'import QuartzCore\n' + source.replace(
        write, write + '\n                let tick = CACurrentMediaTime()'
        '\n                if benchTurn { print("pipe", tick); fflush(nil) }'
        '\n                #if STREAM_TURNS'
        '\n                if let packet { print("sent", tick, packet); fflush(nil) }'
        '\n                #endif')


if __name__ == '__main__':
    copy = Path('Sources/BenchProbe/VoiceAgent.swift')
    copy.write_text(instrument(copy.read_text()))
