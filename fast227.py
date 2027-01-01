"""Reusable streaming Qwen batch runner and read-only comparison against F1."""
from collections import Counter
import gc
import archive as a
import speed226


def anomaly(item):
    if item['text'].strip() and not item['rows']:
        return 'filtered'
    if item['rows'] and not item['tokens']:
        return 'unaligned'
    for row in item['rows']:
        s,e = row['start_sec'],row['end_sec']
        if not item['begin']-.01 <= s < e <= item['end']+.01:
            return 'timestamp'
    return None


def stream(model, wav, spans, prompt, torch, stats, batch=4):
    """Yield each span once, in source order. No knowledge of F, H or N."""
    from zj.reference import _read_wav_span_chunks_as_float32 as read_audio
    from speed225 import batch_decode
    if batch not in (1,2,4):
        raise ValueError('批量只支持 1、2、4')
    cuda = torch.cuda
    cuda.reset_peak_memory_stats()
    size = batch
    pos = 0
    used = Counter()
    stats.update(oom_events=[], retries=[], batches={}, peak_allocated_mib=0)
    original = model.max_inference_batch_size
    def call(blocks):
        model.max_inference_batch_size = len(blocks)
        return batch_decode(model, blocks, prompt)
    try:
        while pos < len(spans):
            remaining = len(spans)-pos
            n = next(b for b in (4,2,1) if b<=min(remaining,size))
            blocks = read_audio(wav, spans[pos:pos+n])
            if len(blocks)!=n:
                raise ValueError('WAV 切块不完整')
            try:
                output = call(blocks)
            except RuntimeError as exc:
                if n==1 or not (isinstance(exc,cuda.OutOfMemoryError) or 'cuda out of memory' in str(exc).lower()):
                    raise
                output = None
            if output is None:
                # Leave the exception frame before releasing the CUDA cache.
                size = n//2
                stats['oom_events'].append(dict(index=pos,start=blocks[0][0],previous=n,next=size))
                gc.collect()
                cuda.empty_cache()
                print('显存不足，当前组从原位置改用批量',size,flush=True)
                continue
            used[str(n)] += 1
            for block,item in zip(blocks,output,strict=True):
                reason = anomaly(item)
                if n>1 and reason:
                    retry = call([block])[0]
                    stats['retries'].append(dict(start=block[0],end=block[1],reason=reason,
                        before=len(item['rows']),after=len(retry['rows']),remaining=anomaly(retry)))
                    item = retry
                if anomaly(item)=='timestamp':
                    raise ValueError('单块时间戳超出音频切片，请检查 %.3f 秒'%block[0])
                yield item
                pos += 1
            print('Qwen',pos,'/',len(spans),'批量',n,'单块复查',len(stats['retries']),flush=True)
        stats.update(batches=dict(used),peak_allocated_mib=round(cuda.max_memory_allocated()/1048576))
    finally:
        model.max_inference_batch_size = original


def review(old, new):
    """Compare only identical inputs, without feeding baseline answers into decoding."""
    before, after = a.read(old/'asr.json'), a.read(new/'asr.json')
    if not before or not after:
        return dict(status='no_baseline'), []
    for name in ('key','pcm_hash'):
        if not before['ref'].get(name) or before['ref'][name]!=after['ref'][name]:
            return dict(status='different_audio'), []
    if before['prompt']!=after['prompt']:
        return dict(status='different_prompt'), []
    spans = a.read(new/'chunks'/'spans.json')
    if not spans or spans!=a.read(old/'chunks'/'spans.json'):
        return dict(status='different_spans'), []
    metrics, clips = [], []
    for s,e in spans:
        filename = f'{round(s*16000)}_{round(e*16000)}.json'
        u,v = (a.read(root/'chunks'/filename) for root in (old,new))
        if not u or not v or any(abs(z['begin']-s)>.001 or abs(z['end']-e)>.001 for z in (u,v)):
            return dict(status='incomplete_cache'), []
        diff = speed226.compare(u,v)
        metrics.append(diff)
        if not diff['rows_equal']:
            clips.append(dict(start=s,end=e,edits=diff['edits'],shift_ms=diff['max_shift_ms'],
                category='正文' if diff['edits'] else '标点或分句' if not diff['line_text_equal'] else '时间',
                before=u['rows'],after=v['rows']))
    clips.sort(key=lambda x:(-x['edits'],x['category']=='时间',-(x['shift_ms'] or 0),x['start']))
    return dict(status='matched',chunks=len(spans),baseline_chars=sum(d['chars'][0] for d in metrics),
        edits=sum(d['edits'] for d in metrics),normalized_equal=sum(d['edits']==0 for d in metrics),
        rows_equal=sum(d['rows_equal'] for d in metrics),raw_equal=sum(d['raw_equal'] for d in metrics),
        lines=[sum(d['lines'][i] for d in metrics) for i in (0,1)],
        differences=[{k:v for k,v in c.items() if k not in ('before','after')} for c in clips]), clips
