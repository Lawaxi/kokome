"""Independent Nemotron + original voiceprint experiment; no production changes."""
import sys, os, time, tempfile, subprocess, json, itertools
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parent
OTHER='其他/原声'
def names(x): return set(x.split('+')) if x else set()
def union(xs):
    from multi_lab import union as u
    return u(xs)
def duration(xs): return sum(e-s for s,e in union(xs))
def activity(rows,s,e):
    tracks={k:union([(max(s,r['start']),min(e,r['end'])) for r in rows if r['speaker']==k and r['start']<e and r['end']>s]) for k in {r['speaker'] for r in rows}}
    tracks={k:v for k,v in tracks.items() if v}
    lengths={k:duration(v) for k,v in tracks.items()}
    overlap=duration([(max(a,c),min(b,d)) for x,y in itertools.combinations(tracks.values(),2) for a,b in x for c,d in y if max(a,c)<min(b,d)])
    return tracks,lengths,overlap

def worker(task):
    from setup_dual import RUNTIME,digest
    sys.path.insert(0,str(RUNTIME))
    import numpy as np
    import archive as a, dual_worker as dw, speaker215 as sp
    from lab216 import read_bank,combine,shifted,LABELS
    from zj import engine as core
    from multi_lab import exclusive
    job=a.read(task); samples,sig=dw.inputs(); c,w,y,W,b,sources=read_bank(samples,sig); stamp=digest(dw.BANK)
    eng=dw.get_engine(cls=sp.ReuseEngine,readonly=True)
    output=[]
    for doc in job:
        wav=Path(doc['wav']); ref=doc['ref']; rows=doc['raw']['segments']; start=ref['start']; audio,sr=core.load_wav_float32(wav); limit=len(audio)/sr
        times=[(r['start_sec'],r['end_sec']) for r in ref['rows']]
        eng.begin(ROOT/'data'/'tests'/'unused_k219_cache.npz')
        # Each exclusive interval is split into <=3s windows, never padded with another speaker.
        clips=[]; keys=[]
        for who in sorted({r['speaker'] for r in rows}):
            for s,e in exclusive(rows,who):
                s=max(0,s); e=min(limit,e)
                while e-s>=.65:
                    h=min(e,s+3); keys.append((who,s,h)); clips.append(audio[round(s*sr):round(h*sr)]); s=h
        t=time.perf_counter(); pairs=eng.extract_pairs_batch(clips,sr) if clips else []; extract=time.perf_counter()-t
        block=dict(key=ref['key'],nemotron_seconds=doc['raw'].get('seconds'),exclusive_seconds=extract,lanes={})
        for lane,mask in ([('full',y>=0)] if doc.get('full_only') else [('full',y>=0),('holdout',sources!=ref['key'].split('_')[0])]):
            cc,ww,yy=c[mask],w[mask],y[mask]
            if min(np.bincount(yy,minlength=len(LABELS)))<3: continue
            weights,bias=(W,b) if lane=='full' else core.fit_calibrated_classifier(cc,ww,yy)
            eng.set_classifier(cc,yy,weights,bias); scorer=sp.Scorer(eng,cc,ww,yy,sources[mask]); t=time.perf_counter()
            base=sp.infer(eng,scorer,wav,times,start); baseline_seconds=time.perf_counter()-t
            t=time.perf_counter()
            for delta in (-.16,.16):
                moved,valid=shifted(times,start,start+limit,delta)
                for r,p,ok in zip(base,sp.infer(eng,scorer,wav,moved,start),valid):
                    if ok:r.setdefault('jitter',[]).append(p['pred'])
            jitter_seconds=time.perf_counter()-t
            evidence=[]
            for (who,s,e),pair in zip(keys,pairs):
                if pair is None or pair[1] is None:continue
                v,j=pair; z=j[192:]; z=z/max(np.linalg.norm(z),1e-9)
                cs=cc@v; ws=ww@z
                scores=[float(np.mean(np.sort((.75*cs+.25*ws)[yy==i])[-5:])) for i in range(len(LABELS))]
                evidence.append(dict(who=who,start=s,end=e,scores=scores))
            result=[]
            for r,p in zip(ref['rows'],base):
                s,e=r['start_sec']-start,r['end_sec']-start; tr,ls,ov=activity(rows,s,e)
                pred=combine(p['pred'],p['reason'],p.get('jitter'),True)['pred']; ev=p.get('evidence') or {}; top=ev.get('top')
                result.append(dict(start=s,end=e,truth=r.get('truth'),text=r.get('content',r.get('text','')),pred=pred,top=top,cos=ev.get('scores',[[],[]])[1],tracks=ls,overlap=ov,
                    **({'legacy':dict(name=p['pred']['C'],score=p['Cscore'])} if doc.get('full_only') else {})))
            block['lanes'][lane]=dict(rows=result,evidence=evidence,baseline_seconds=baseline_seconds,jitter_seconds=jitter_seconds)
        output.append(block)
    if digest(dw.BANK)!=stamp:raise RuntimeError('bank changed')
    a.save(task.with_suffix('.out'),dict(labels=LABELS,bank=stamp,bank_size=len(y),sources=output))

def evaluate(data):
    labels=data['labels']; report={}
    for lane in ('full','holdout'):
        totals={}; details=[]
        for doc in data['sources']:
            if lane not in doc['lanes']:continue
            d=doc['lanes'][lane]; ev=d['evidence']
            def identity(who,s,e,threshold,margin,local):
                pool=[x for x in ev if x['who']==who]; near=[x for x in pool if x['start']<e+8 and x['end']>s-8]
                pool=(near or pool) if local else pool
                if not pool:return OTHER
                scores=[sum(x['scores'][i] for x in pool)/len(pool) for i in range(len(labels))]; rank=sorted(range(len(labels)),key=lambda i:scores[i],reverse=True); i,j=rank[:2]
                return labels[i] if scores[i]>=threshold and scores[i]-scores[j]>=margin else OTHER
            for r in d['rows']:
                p=dict(r['pred']); s,e=r['start'],r['end']; dur=e-s; ranked=sorted(r['tracks'],key=r['tracks'].get,reverse=True); second=r['tracks'][ranked[1]] if len(ranked)>1 else 0
                for base in ('B','J'):
                    for ov,share in itertools.product((.15,.35,.6),(.12,.25,.4)):
                        tag=f'K6-{base}-{ov}-{share}'; multi=len(ranked)>1 and second>=min(.8,dur*share) and (r['overlap']>=ov or second>=max(.65,dur*share))
                        p[tag]=p[base] if multi or '+' not in p[base] else (r['top'] if r['top'] in names(p[base]) else p[base].split('+')[0])
                        for threshold,margin,local in itertools.product((.35,.40,.45),(.025,.06),(False,True)):
                            k=f'K7-{base}-{ov}-{share}-{threshold}-{margin}-{int(local)}'; selected=ranked[:2] if multi else ranked[:1]; ids=[identity(w,s,e,threshold,margin,local) for w in selected]; known=[x for x in ids if x!=OTHER]
                            # Preserve existing dual when acoustic evidence supports it; compare strict track mapping separately.
                            p[k]='+'.join(dict.fromkeys(ids)) if ids else p[tag]
                            p[k+'-guard']=p[base] if multi and '+' in p[base] else ('+'.join(dict.fromkeys(known)) if known else p[tag])
                details.append(dict(key=doc['key'],**r,variants=p))
                if not r['truth']:continue
                for k,v in p.items():
                    m=totals.setdefault(k,Counter()); truth=names(r['truth']); pred=names(v); m.update(n=1,ok=int(truth==pred),true_dual=int(len(truth)>1),pred_dual=int(len(pred)>1),dual_tp=int(len(truth)>1 and len(pred)>1),dual_exact=int(len(truth)>1 and truth==pred),false_dual=int(len(truth)==1 and len(pred)>1))
        report[lane]=dict(scores={k:dict(v) for k,v in totals.items()},rows=details)
    return report

def run():
    import archive as a, tools28
    from lab216 import clean_job
    from multi_lab import environment
    target=a.D/'tests'; target.mkdir(parents=True,exist_ok=True); refs=a.read(ROOT/'review28_cases.json')
    with tempfile.TemporaryDirectory(dir=target) as tmp:
        tmp=Path(tmp); jobs=[]
        for i,ref in enumerate(refs):
            wav=tmp/f'{i}.wav'; clean_job(ref,wav,tools28.original_pcm(ref,tmp)); raw=tmp/f'{i}.json'
            subprocess.run(environment('nemotron')+[str(ROOT/'multi_model_worker.py'),'nemotron',str(wav),str(raw)],check=True)
            jobs.append(dict(wav=str(wav),ref=ref,raw=a.read(raw)))
        task=tmp/'job.json'; a.save(task,jobs); subprocess.run([sys.executable,__file__,'worker',str(task)],check=True); data=a.read(task.with_suffix('.out'))
    data['results']=evaluate(data); path=target/'jxmn219_result.json'; a.save(path,data)
    for lane,v in data['results'].items():
        print(lane, sorted(v['scores'].items(),key=lambda x:x[1]['ok'],reverse=True)[:8])
    print('回传',path)
if __name__=='__main__':
    if sys.argv[1:2]==['worker']:worker(Path(sys.argv[2]))
    else:run()
