"""Fixed, independent multi-speaker benchmark. Never modifies the voice bank."""
import os, sys, json, subprocess, tempfile, shutil, math
from pathlib import Path
from collections import defaultdict, Counter
ROOT=Path(__file__).resolve().parent
KINDS=('nemotron','moss','dots')
OTHER='其他/原声'

def environment(kind):
    conda=os.environ.get('CONDA_EXE') or shutil.which('conda')
    if not conda: raise RuntimeError('请在 Anaconda Prompt 中启动')
    return [conda,'run','--no-capture-output','-n','jxmn-'+kind,'python']

def union(intervals):
    result=[]
    for s,e in sorted(intervals):
        if result and s<=result[-1][1]: result[-1][1]=max(e,result[-1][1])
        else: result.append([s,e])
    return result

def exclusive(rows,who):
    own=union([(r['start'],r['end']) for r in rows if r['speaker']==who])
    others=union([(r['start'],r['end']) for r in rows if r['speaker']!=who])
    out=[]
    for s,e in own:
        for a,b in others:
            if b<=s or a>=e: continue
            if a>s: out.append((s,a))
            s=max(s,b)
            if s>=e: break
        if s<e: out.append((s,e))
    return out

def mapping(rows,wav,eng,c,w,y,sources,labels):
    import numpy as np
    from zj.engine import load_wav_float32
    audio,sr=load_wav_float32(wav)
    duration=len(audio)/sr
    result={}
    for who in sorted({r['speaker'] for r in rows}):
        spans=[]
        for s,e in exclusive(rows,who):
            while e-s>=.8:
                end=min(s+3,e); spans.append((s,end)); s=end
        spans=sorted(spans,key=lambda x:x[1]-x[0],reverse=True)[:40]
        pairs=eng.extract_pairs_batch([audio[round(s*sr):round(e*sr)] for s,e in spans],sr) if spans else []
        scores=[]
        for pair in pairs:
            if pair is None or pair[1] is None: continue
            cc,j=pair; ww=j[192:]; ww=ww/max(np.linalg.norm(ww),1e-9)
            sim=.75*(c@cc)+.25*(w@ww)
            scores.append([float(np.mean(np.sort(sim[y==i])[-5:])) if np.any(y==i) else -1 for i in range(len(labels))])
        mean=np.mean(scores,axis=0) if scores else np.full(len(labels),-1.)
        rank=np.argsort(mean)[::-1]; best=int(rank[0]); margin=float(mean[best]-mean[rank[1]])
        result[who]=dict(name=labels[best] if scores and mean[best]>=.40 and margin>=.025 else OTHER, scores={n:float(v) for n,v in zip(labels,mean)},margin=margin,windows=len(scores),spans=spans)
    return result

def evaluate(ref,rows,match):
    out=[]; count=Counter()
    for r in ref['rows']:
        s,e=r['start_sec']-ref['start'],r['end_sec']-ref['start']; d=e-s
        active={}
        for who in match:
            intervals=union([(max(s,x['start']),min(e,x['end'])) for x in rows if x['speaker']==who and x['start']<e and x['end']>s])
            seconds=sum(b-a for a,b in intervals)
            if seconds>=min(.18,d*.35): active[who]=seconds
        names={match[k]['name'] for k in active}; names.discard(OTHER)
        pred='+'.join(sorted(names)) or OTHER
        truth=r.get('truth'); valid=bool(truth) and r.get('kind') not in ('未审','待定')
        if valid:
            count['n']+=1; count['ok']+=set(pred.split('+'))==set(truth.split('+'))
            dual='+' in truth; detected=len({match[k]['name'] if match[k]['name']!=OTHER else k for k in active})>=2
            count['true_dual']+=dual; count['pred_dual']+=detected; count['dual_tp']+=dual and detected; count['dual_exact']+=dual and set(pred.split('+'))==set(truth.split('+'))
        out.append(dict(**r,prediction=pred,anonymous_activity=active))
    return dict(metrics=dict(count),rows=out)

def run(kind):
    import archive as a
    import tools28
    from lab216 import clean_job
    refs=a.read(ROOT/'review28_cases.json')
    target=a.D/'tests'; target.mkdir(parents=True,exist_ok=True)
    result=dict(model=kind,version='2.18',sources=[])
    path=target/f'jxmn_{kind}_result.json'
    with tempfile.TemporaryDirectory(dir=target) as tmp:
        tmp=Path(tmp); jobs=[]
        for i,ref in enumerate(refs):
            wav=tmp/f'clip{i}.wav'; clean_job(ref,wav,tools28.original_pcm(ref,tmp))
            raw=tmp/f'{kind}{i}.json'
            command=environment(kind)+[str(ROOT/'multi_model_worker.py')]
            if kind=='nemotron':
                subprocess.run(command+[kind,str(wav),str(raw)],check=True)
                output=a.read(raw)
            else:
                from chunk_infer import infer
                output=infer(kind,wav,target/'multi_cache_218'/kind,command)
            jobs.append(dict(wav=str(wav),ref=ref,raw=output))
        task=tmp/'match.json'; a.save(task,jobs)
        subprocess.run([sys.executable,str(ROOT/'multi_lab.py'),'match',str(task)],check=True)
        result['sources']=a.read(task.with_suffix('.out'))
    for lane in ('full','holdout'):
        total=Counter()
        for src in result['sources']:
            if lane in src: total.update(src[lane]['metrics'])
        result[lane]=dict(total)
    a.save(path,result); print('回传',path)

def match_worker(task):
    from setup_dual import RUNTIME,digest
    sys.path.insert(0,str(RUNTIME))
    import archive as a, dual_worker as dw
    from lab216 import read_bank,LABELS
    samples,sig=dw.inputs(); c,w,y,W,b,sources=read_bank(samples,sig)
    stamp=digest(dw.BANK); eng=dw.get_engine(readonly=True)
    results=[]
    for job in a.read(task):
        ref=job['ref']; raw=job['raw']; limit=ref['end']-ref['start']; rows=[]
        for r in raw['segments']:
            s,e=r['start'],r['end']
            if math.isfinite(s) and math.isfinite(e) and min(e,limit)>max(s,0): rows.append(dict(r,start=max(s,0),end=min(e,limit)))
        src=dict(key=ref['key'],start=ref['start'],raw=raw,bank=stamp,bank_size=len(y),segments=rows)
        keep=sources!=ref['key'].split('_')[0]
        for lane,mask in [('full',y>=0),('holdout',keep)]:
            m=mapping(rows,Path(job['wav']),eng,c[mask],w[mask],y[mask],sources[mask],LABELS)
            src[lane]=dict(mapping=m,**evaluate(ref,rows,m))
        results.append(src)
    if digest(dw.BANK)!=stamp: raise RuntimeError('声纹库发生变化')
    a.save(task.with_suffix('.out'),results)

def menu():
    while True:
        print('\n多人模型实验 2.18\n1 NVIDIA Nemotron 3\n2 MOSS-Transcribe-Diarize\n3 dots.scribe-mini\n4 依次测试全部\nQ 返回')
        choice=input('选择 > ').strip().lower()
        if choice=='q': return
        if choice not in ('1','2','3','4'): continue
        for kind in KINDS if choice=='4' else [KINDS[int(choice)-1]]:
            try: run(kind)
            except Exception as e: print(kind,'失败:',e); import traceback; traceback.print_exc()

if __name__=='__main__':
    if sys.argv[1:2]==['match']: match_worker(Path(sys.argv[2]))
    else: menu()
