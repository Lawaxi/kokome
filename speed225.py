"""Local whole-scene timing replay and paired Qwen benchmark. No GPU for diagnostics."""
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from time import perf_counter as clock
import gc
import sys
import json

import archive as a
import k221 as k
import k223
import k224

REPORT=a.D/'tests'/'jxmn225_result.json'
STAGES=('prepare','asr','nemotron','voice','rules')
TITLES=('准备','Qwen 含对齐','Nemotron','声纹','规则')


def scores(rows):
    bands=Counter()
    for r in rows:
        y=r['speaker_name']
        if '+' in y:
            bands['dual']+=1
        elif y==k.OTHER:
            bands['other']+=1
        else:
            s=r.get('speaker_conf',{}).get(y)
            band='missing' if s is None else ('lt_040' if s<.4 else '040_049' if s<.5 else '050_059' if s<.6 else 'ge_060')
            bands[band]+=1
    return dict(bands)


def timing_summary(docs):
    secs=sum(d['duration'] for d in docs)
    totals={n:sum(d['timing'][n] for d in docs) for n in STAGES}
    if not secs or not sum(totals.values()): return {}
    return dict(duration_sec=secs,processing_sec=sum(totals.values()),
                minutes_per_hour=sum(totals.values())*60/secs,
                factor=secs/sum(totals.values()),
                minutes_per_hour_by_stage={n:t*60/secs for n,t in totals.items()},
                stage_pct={n:t*100/sum(totals.values()) for n,t in totals.items()})


def folder_for(home,bv,p):
    return home/bv/f"P{int(p['page'])}_{int(p['cid'])}"


def predict(lane,allowed,labels=None):
    labels=k.LABELS if labels is None else labels
    for r in lane['rows']:
        r['base']=r['pred']
    results,stats=k223.infer(lane,labels,allowed)
    lane['track_stats223']=stats
    for r,item in zip(lane['rows'],results,strict=True):
        r['experiment223']=item
    for item,guard in zip(results,k224.infer(lane,labels,allowed),strict=True):
        item['Guard']=guard
    return results


def replay(home,doc,p):
    bv=doc['bvid']
    folder=folder_for(home,bv,p)
    data=a.read(folder/'voice.out')
    if not data:return dict(status='no_voice_cache')
    block=data['sources'][0]
    if (data['bank']!=doc['bank'] or data['labels']!=k.LABELS or block['key']!=a.key(doc,p)):
        return dict(status='different_bank_or_audio')
    lane=block['lanes']['full']
    rows=lane['rows']
    if len(rows)!=len(p['rows']) or any(abs(x['start']-y['start_sec'])>.001 or
          abs(x['end']-y['end_sec'])>.001 or x['text']!=y['content']
          for x,y in zip(rows,p['rows'])):
        return dict(status='different_rows')
    out=predict(lane,doc['allowed'])
    changes=Counter()
    for new,old in zip(out,p['rows'],strict=True):
        if k.members(new[doc['mode']])!=k.members(old['speaker_name']):
            return dict(status='baseline_mismatch')
        for mode in ('Off','On','Auto','Guard'):
            changes[mode]+=int(k.members(new[mode])!=k.members(old['speaker_name']))
    return dict(status='matched',changed_from_saved=dict(changes),
                exclusive_sec=block.get('exclusive_seconds'),baseline_sec=lane.get('baseline_seconds'),
                jitter_sec=lane.get('jitter_seconds'))


def load_docs(home,bvs):
    return [doc for bv in bvs if (doc:=a.read(home/(bv+'.json'))) and doc['bvid']==bv]


def diagnose(home,bvs,ab=None,enhanced=None):
    docs=load_docs(home,bvs)
    if not docs: raise ValueError('没有已保存的整场结果，先检查 F → 2')
    items=[]
    for doc in docs:
        parts=[]
        for p in doc['parts']:
            try: detail=replay(home,doc,p)
            except (KeyError,ValueError,TypeError,OSError,IndexError) as ex:
                detail=dict(status='cache_error',error=type(ex).__name__)
            parts.append(dict(page=p['page'],cid=p['cid'],duration=p['duration'],timing=p['timing'],
                              lines=len(p['rows']),bands=scores(p['rows']),voice=detail))
        items.append(dict(bvid=doc['bvid'],mode=doc['mode'],parts=parts,**timing_summary([doc])))
    totals=timing_summary(docs)
    print('已有结果',len(docs),'场，按总时长折算，每小时录播耗时 %.2f 分钟，%.2f 倍速'%(totals['minutes_per_hour'],totals['factor']))
    for n,title in zip(STAGES,TITLES):
        print(f"{title:14} {totals['minutes_per_hour_by_stage'][n]:6.2f} 分钟/小时  {totals['stage_pct'][n]:5.1f}%")
    # Keep a previous microbenchmark only when the source is unchanged.
    signature=k.fingerprint([(d['bvid'],d['bank'],d['timing']) for d in docs])
    last=a.read(REPORT,{})
    if last.get('signature')!=signature:last={}
    report=dict(version='2.25',signature=signature,original=totals,items=items,
                micro=ab or last.get('micro'),enhanced=enhanced or last.get('enhanced'))
    k.save(REPORT,report)
    print('回传文件',REPORT)
    return report


def batch_decode(model,items,prompt):
    """Reuse the exact single-block filtering, timestamp alignment and text cleanup."""
    import compare25 as c
    if len(items)==1:
        s,e,x=items[0]
        return [c.decode(model,x,s,e,prompt)]
    prev=model.max_new_tokens
    try:
        limit=c.ref._estimate_qwen3_max_new_tokens(max(e-s for s,e,x in items))
        model.max_new_tokens=limit
        results=model.transcribe(audio=[(x,16000) for s,e,x in items],
            language=['Chinese']*len(items),context=[prompt]*len(items),return_time_stamps=True)
    finally:
        model.max_new_tokens=prev
    if len(results)!=len(items): raise RuntimeError('Qwen 返回数量不符')
    class Decoded:
        def __init__(self,value):self.value=value
        def transcribe(self,**kwargs):return [self.value]
    out=[]
    for result,(s,e,x) in zip(results,items,strict=True):
        block=c.decode(Decoded(result),x,s,e,prompt)
        block['limit']=limit
        out.append(block)
    return out


def decode(model,items,prompt,size,torch):
    model.max_inference_batch_size=size
    if size==1:
        return [batch_decode(model,[z],prompt)[0] for z in items],False
    try:
        return batch_decode(model,items,prompt),False
    except RuntimeError as exc:
        if not (isinstance(exc,torch.cuda.OutOfMemoryError) or 'out of memory' in str(exc).lower()):
            raise
    gc.collect()
    torch.cuda.empty_cache()
    print('显存不足，本组及本次后续双块退回单块。',flush=True)
    return decode(model,items,prompt,1,torch)[0],True


def available(home,bvs):
    for doc in load_docs(home,bvs):
        for p in doc['parts']:
            f=folder_for(home,doc['bvid'],p)
            if all((f/file).is_file() for file in ('source.wav','asr.json','chunks/spans.json')):
                yield doc,p,f


def pick(items):
    if not items:raise ValueError('没有可用的整场 WAV 和切块缓存，旧结果仍可用 F → 3')
    for i,(d,p,_) in enumerate(items,1):
        print(i,d['bvid'],'P'+str(p['page']),round(p['duration']/60,1),'分钟')
    v=input('选择序号 [1] > ').strip() or '1'
    if not v.isdecimal() or not 1<=int(v)<=len(items): raise ValueError('序号无效')
    return items[int(v)-1]


def micro(home,bvs):
    import torch
    import migration as m
    from zj.reference import _read_wav_span_chunks_as_float32 as read_audio
    doc,p,f=pick(list(available(home,bvs)))
    wav=f/'source.wav'
    job=a.read(f/'asr.json')
    if k.wav_info(wav)[1]!=job['ref']['pcm_hash'] or job['ref']['key']!=a.key(doc,p):
        raise ValueError('整场 WAV 与转写任务不匹配')
    spans=a.read(f/'chunks'/'spans.json')
    spans=[(s,e) for s,e in spans if e-s>=3 and 0<=s<e<=p['duration']+.01]
    if len(spans)<4:raise ValueError('有效切块不足 4 个')
    count=min(8,(len(spans)//2)*2)
    chosen=[spans[round(i*(len(spans)-1)/(count-1))] for i in range(count)]
    blocks=read_audio(wav,chosen)
    if len(blocks)!=count:raise ValueError('WAV 切块不完整')
    prompt=job['prompt']
    model=m.get_model()
    timings={1:0.,2:0.}
    peaks={1:0.,2:0.}
    diffs=[]
    fallback=False
    print('加载完成，预热后测同一批切块，不使用已存的转写答案。',flush=True)
    with torch.inference_mode():
        for b in (1,2):
            _,oom=decode(model,blocks[:b],prompt,b,torch)
            fallback|=oom
        for i in range(0,count,2):
            group=blocks[i:i+2]
            outputs={}
            for b in ((1,2) if i%4==0 else (2,1)):
                if b==2 and fallback:break
                torch.cuda.synchronize()
                torch.cuda.reset_peak_memory_stats()
                t=clock()
                outputs[b],oom=decode(model,group,prompt,b,torch)
                torch.cuda.synchronize()
                timings[b]+=clock()-t
                peaks[b]=max(peaks[b],round(torch.cuda.max_memory_allocated()/1048576))
                print('块',i+1,i+2,'批量',b,'累计 %.2fs'%timings[b],flush=True)
                fallback|=oom
            if fallback:break
            for u,v in zip(outputs[1],outputs[2],strict=True):
                diffs.append(dict(start=u['begin'],end=u['end'],text_equal=u['text']==v['text'],
                                  rows_equal=u['rows']==v['rows'],lines=[len(u['rows']),len(v['rows'])]))
    data=dict(bvid=doc['bvid'],page=p['page'],chunks=count,aligner_cpu=bool(a.cfg.get('aligner_cpu')),
              gpu=torch.cuda.get_device_name(),oom=fallback,paired=diffs)
    if not fallback:
        data.update(seconds=timings,peak_allocated_mib=peaks,speedup=timings[1]/timings[2])
        print('Qwen 含对齐的局部倍速 %.2f，原文相同 %d/%d，分句及时间也相同 %d/%d'%(
            data['speedup'],sum(x['text_equal'] for x in diffs),count,sum(x['rows_equal'] for x in diffs),count))
    else:print('双块超出显存，本次不计算加速比。')
    diagnose(home,bvs,ab=data)


def asr_worker(job_path):
    import torch
    import migration as m
    import vad25
    from zj import reference as ref
    from zj.terms28 import correct_rows
    job=a.read(job_path)
    wav=Path(job['wav'])
    started=clock()
    spans=vad25.spans(wav)
    vad=clock()-started
    if not spans: raise ValueError('未检出有效语音')
    import os
    use_vllm=os.getenv("JXMN_VLLM")=="1"
    model=None if use_vllm else m.get_model()
    size=job['batch']
    oom=False
    rows={}
    pos=0
    target=job_path.parent/'chunks'
    k.save(target/'spans.json',spans)
    fast_stats={}
    def store(item):
        for r in item['rows']:
            rows[r['start_sec'],r['end_sec'],r['content']]=r
        k.save(target/f"{round(item['begin']*16000)}_{round(item['end']*16000)}.json",item)
    with torch.inference_mode():
        if use_vllm:
            from vllm_bridge import stream
            for item in stream(wav,spans,job['prompt'],torch,fast_stats): store(item)
        elif job.get('profile')=='fast227':
            from fast227 import stream
            for item in stream(model,wav,spans,job['prompt'],torch,fast_stats,size):
                store(item)
            oom=bool(fast_stats['oom_events'])
        else:
            while pos<len(spans):
                group=spans[pos:pos+size]
                blocks=ref._read_wav_span_chunks_as_float32(wav,group)
                if len(blocks)!=len(group):raise ValueError('切块与 WAV 长度不符')
                result,failed=decode(model,blocks,job['prompt'],size,torch)
                for item in result:store(item)
                pos+=len(group)
                if failed:oom=True;size=1
                print('Qwen',pos,'/',len(spans),flush=True)
    end=job['ref']['end']
    q=m.clip_rows([rows[key] for key in sorted(rows)],0,end)
    off=m.clip_rows(job.get('official',[]),0,end)
    clean=[asdict(x) for x in ref.clean_bcc_payload(off)]
    fused,stats=m.fuse_qwen3_and_official_subtitles(q,clean)
    final=correct_rows(m.clip_rows(fused,0,end),job['event'])
    if not final:raise ValueError('没有可用字幕')
    detail=dict(chunks=len(spans),vad_sec=vad,batch_requested=job['batch'],oom=oom,
                official_requested=job['official_requested'],fusion=asdict(stats),
                corrected=sum('raw_content' in r for r in final))
    if use_vllm:
        detail.update(fast_stats,profile="vllm_wsl_1.7b")
    elif fast_stats:
        detail.update(fast_stats,profile='fast227',aligner_cpu=bool(a.cfg.get('aligner_cpu')))
        print('各批量执行组数',fast_stats['batches'],'显存降档',len(fast_stats['oom_events']),
              '单块复查',len(fast_stats['retries']),'峰值分配',fast_stats['peak_allocated_mib'],'MiB',flush=True)
    else:print('字幕统计',detail,flush=True)
    k.save(job_path.with_suffix('.out'),dict(rows=final,detail=detail,seconds=clock()-started))


if __name__=='__main__':
    from qwen_memory import worker
    worker(lambda: asr_worker(Path(sys.argv[1])))
