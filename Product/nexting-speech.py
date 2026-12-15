"""Offline streaming ASR. Input is length-prefixed 24 kHz PCM, no audio on disk."""
import json
from pathlib import Path
import struct
import sys

import numpy as np
import sherpa_onnx


def serve(root):
    model = sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=str(root / 'tokens.txt'), encoder=str(root / 'encoder.int8.onnx'),
        decoder=str(root / 'decoder.onnx'), joiner=str(root / 'joiner.int8.onnx'),
        num_threads=3)
    print('{"ready":true}', flush=True)
    stream = None
    source = sys.stdin.buffer
    while header := source.read(4):
        length, = struct.unpack('<i', header)
        if length == -1:
            stream = model.create_stream()
            continue
        if stream is None or not 0 <= length <= 48000 or length % 2:
            raise ValueError('unexpected audio packet')
        data = source.read(length)
        if len(data) != length:
            raise EOFError
        if length:
            pcm = np.frombuffer(data, dtype='<i2').astype(np.float32) / 32768
            stream.accept_waveform(24000, pcm)
        else:
            stream.accept_waveform(24000, np.zeros(16800, dtype=np.float32))
            stream.input_finished()
        while model.is_ready(stream):
            model.decode_stream(stream)
        if not length:
            print(json.dumps({'text': model.get_result(stream)}, ensure_ascii=False), flush=True)
            stream = None


if __name__ == '__main__':
    serve(Path(sys.argv[1]))
