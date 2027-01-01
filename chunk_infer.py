"""Persistent, bounded audio inference. Each chunk has its own speaker namespace."""
import hashlib,json,subprocess,wave,os
from pathlib import Path

def save(path,obj):
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf8'); os.replace(tmp,path)

def infer(kind,wav,cache,command):
    wav=Path(wav); cache=Path(cache); cache.mkdir(parents=True,exist_ok=True)
    digest=hashlib.sha256(wav.read_bytes()).hexdigest()[:20]
    cache=cache/digest; cache.mkdir(exist_ok=True)
    rows=[]; chunks=[]
    with wave.open(str(wav),'rb') as f:
        rate=f.getframerate(); total=f.getnframes(); params=f.getparams()
        def process(a,b,left,right):
            key=f'{a}_{b}'; out=cache/(key+'.json'); clip=cache/(key+'.wav'); log=cache/(key+'.log')
            if not out.exists():
                f.setpos(a)
                with wave.open(str(clip),'wb') as w: w.setparams(params); w.writeframes(f.readframes(b-a))
                print(f'{kind}: {a/rate:.1f}–{b/rate:.1f}s',flush=True)
                with log.open('w',encoding='utf8') as stream:
                    p=subprocess.run(command+[kind,str(clip),str(out)],stdout=stream,stderr=subprocess.STDOUT)
                clip.unlink(missing_ok=True)
                if p.returncode:
                    out.unlink(missing_ok=True)
                    msg=log.read_text(encoding='utf8',errors='replace'); print(msg[-5000:])
                    if any(x in msg.lower() for x in ('out of memory','outofmemory','cuda error: memory allocation')) and right-left>10*rate:
                        mid=(left+right)//2; pad=2*rate
                        process(a,min(b,mid+pad),left,mid); process(max(a,mid-pad),b,mid,right); return
                    raise RuntimeError(f'{kind} failed; log: {log}')
            raw=json.loads(out.read_text(encoding='utf8')); chunks.append(dict(start=a/rate,end=b/rate,owned_start=left/rate,owned_end=right/rate,result=raw))
            for r in raw['segments']:
                s=max(left/rate,a/rate+r['start']); e=min(right/rate,a/rate+r['end'])
                if e>s: rows.append(dict(r,start=s,end=e,speaker=key+':'+str(r['speaker']),original_speaker=r['speaker']))
        size=(60 if kind=='moss' else 30)*rate; pad=round(2.5*rate)
        for left in range(0,total,size):
            right=min(total,left+size); process(max(0,left-pad),min(total,right+pad),left,right)
    return dict(segments=rows,chunks=chunks,seconds=sum(c['result'].get('seconds',0) for c in chunks),peak_allocated_bytes=max((c['result'].get('peak_allocated_bytes') or 0 for c in chunks),default=0) or None)
