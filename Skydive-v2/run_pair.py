"""Offline check of the file runner and pairing. No network or external clients."""
import argparse
from pathlib import Path
import secrets
import subprocess
import sys
import compare
import suite as s


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out',type=Path)
    parser.add_argument('--seed',type=int,default=None)
    args=parser.parse_args()
    seed=args.seed if args.seed is not None else secrets.randbits(31)
    root=args.out.resolve()
    root.mkdir(parents=True,exist_ok=False)
    py=[sys.executable,'-B']
    pair=[]
    for name in ['responsive','delayed']:
        path=root/name
        pair.append(path)
        subprocess.run([*py,str(s.HERE/'suite.py'),'plan',str(path),'--seed',str(seed)],check=True)
        result=subprocess.run([*py,str(s.HERE/'arena.py'),'--name',name,'--selection','work',
                               str(path),*py,str(s.HERE/'sample_adapter.py'),'--mode',name])
        s.check(result.returncode==int(name=='delayed'),'unexpected diagnostic exit')
    report=compare.compare(*pair)
    work=report['tracks']['work']
    s.check(work['outcomes']==dict(both=18,A=6,B=0,neither=0),'unexpected paired outcome')
    s.check(not work['B']['incomplete'] and work['B']['groups']['revise']['passed']==0,
            'diagnostic missed the revision fault')
    (root/'pair.json').write_text(s.encode(report))
    (root/'pair.md').write_text(compare.markdown(report)+'\n')
    print(root/'pair.md')


if __name__=='__main__':
    main()
