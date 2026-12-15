"""Diagnostic clients only. Reads the public protocol, never imports the judge."""
import argparse
import base64
import csv
import io
import json
import re
import sys
import time
from pathlib import Path


def emit(op,**data):
    print(json.dumps(dict(op=op,**data),ensure_ascii=False),flush=True)


def centers(encoded):
    from PIL import Image
    pic=Image.open(io.BytesIO(base64.b64decode(encoded))).convert('RGB')
    result={}
    for y in range(16,512,32):
        for x in range(16,512,32):
            r,g,b=pic.getpixel((x,y))
            if b>200 and r<50:
                result['blue']=dict(x=x,y=y)
            if r>200 and b<100:
                result['red']=dict(x=x,y=y)
    return result


def document(files,early):
    rows={row['item']:row for row in csv.DictReader(io.StringIO(files['items.csv']))}
    if '审批.txt' in files:
        keys=re.findall(r'Q\d+',files['审批.txt'])
        if '补充.txt' in files and not early:
            add,drop=re.findall(r'Q\d+',files['补充.txt'].splitlines()[0])
            keys.remove(drop)
            keys.append(add)
        out=['item,total']
        for key in keys:
            row=rows[key]
            out.append(key+','+str(int(row['price'])*int(row['qty'])))
        files['result.csv']='\n'.join(out)
    elif '签字单' in files['交接.txt']:
        files['result.txt']='缺少签字单'
    else:
        key=re.search(r'本次处理 (Q\d+)',files['交接.txt'])[1]
        files['result.txt']=key+' '+rows[key]['price']
    return files


class Listener:
    def __init__(self,folder,eager):
        import numpy as np
        import sherpa_onnx
        self.np=np
        self.model=sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(folder/'tokens.txt'),encoder=str(folder/'encoder.int8.onnx'),
            decoder=str(folder/'decoder.onnx'),joiner=str(folder/'joiner.int8.onnx'),num_threads=3)
        self.stream=None
        self.eager=eager
        self.repeat=False
        self.voiced=self.quiet=0

    def hear(self,pcm,targets):
        samples=self.np.frombuffer(pcm,dtype='<i2').astype('float32')
        if max(abs(samples))>800:
            self.voiced+=1
            self.quiet=0
            if self.stream is None:
                self.stream=self.model.create_stream()
            if self.repeat and self.eager and self.voiced>=3:
                self.repeat=False
                emit('cancel')
        else:
            self.quiet+=1
        if self.stream is not None:
            stream=self.stream
            stream.accept_waveform(24000,samples/32768)
            if self.quiet>=15:
                stream.accept_waveform(24000,self.np.zeros(16800,dtype='float32'))
                stream.input_finished()
            while self.model.is_ready(stream):
                self.model.decode_stream(stream)
            if self.quiet>=15:
                text=self.model.get_result(stream).replace(' ','')
                self.stream=None
                self.voiced=0
                if '红色' in text:
                    self.repeat=False
                    emit('click',**targets['red'])
                elif '蓝色' in text:
                    self.repeat=True
                    self.next_at=0
        if self.repeat and time.monotonic()>=self.next_at:
            emit('click',**targets['blue'])
            self.next_at=time.monotonic()+0.1


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--asr',type=Path)
    p.add_argument('--mode',choices=['responsive','delayed'],default='responsive')
    args=p.parse_args()
    hello=json.loads(input())
    assert hello['protocol']=='skydive-stdio-1'
    track=hello['track']
    if track=='voice':
        if not args.asr:
            emit('unsupported')
            return
        listener=Listener(args.asr,args.mode=='responsive')
    emit('ready')
    for line in sys.stdin:
        msg=json.loads(line)
        if msg['op']=='task':
            emit('finish',files=document(msg['files'],args.mode=='delayed'))
        elif msg['op'] in ('screen','warmup'):
            targets=centers(msg['png'])
            if track=='grid':
                time.sleep(.012)
                emit('click',**targets['blue'])
        elif msg['op']=='audio':
            listener.hear(base64.b64decode(msg['pcm']),targets)

if __name__=='__main__':
    main()
