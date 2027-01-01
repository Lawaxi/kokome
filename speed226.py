"""Paired GPU throughput test. Only reads the original full-scene inputs."""
from time import perf_counter
import gc

import archive as a
import k221 as k
import speed225 as base

REPORT = a.D/'tests'/'jxmn226_result.json'
ORDERS = ((1, 2, 4), (2, 4, 1), (4, 1, 2))


def norm(text):
    return ''.join(c for c in text.casefold() if c.isalnum())


def distance(x, y):
    if x == y:
        return 0
    row = list(range(len(y)+1))
    for i, c in enumerate(x, 1):
        prev, row = row, [i]
        for j, d in enumerate(y, 1):
            row.append(min(prev[j]+1, row[-1]+1, prev[j-1]+(c != d)))
    return row[-1]


def compare(x, y):
    left, right = x['rows'], y['rows']
    ltxt, rtxt = [[r['content'] for r in rows] for rows in (left, right)]
    u, v = norm(''.join(ltxt)), norm(''.join(rtxt))
    shift = None
    if left and ltxt == rtxt:
        shift = round(1000*max(abs(r[t]-s[t]) for r,s in zip(left,right)
                               for t in ('start_sec','end_sec')))
    return dict(start=x['begin'], end=x['end'], raw_equal=x['text']==y['text'],
                rows_equal=left==right, line_text_equal=ltxt==rtxt, lines=[len(left), len(right)],
                limits=[x.get('limit'),y.get('limit')], chars=[len(u),len(v)],
                edits=distance(u,v), max_shift_ms=shift)


def windows(spans, part):
    # Sample contiguous quartets in three time strata. Choose the upper
    # middle of the dialogue distribution, not the busiest single burst.
    valid = [(s,e) for s,e in spans if 0 <= s < e <= part['duration']+.01]
    groups = [valid[i:i+4] for i in range(0,len(valid)-3,4)]
    def count(group):
        return sum(len(norm(r['content'])) for r in part['rows']
                   if group[0][0] <= (r['start_sec']+r['end_sec'])/2 < group[-1][1])
    groups = [(n,g) for g in groups if (n:=count(g))>0]
    size = min(3,len(groups))
    chosen = []
    for i in range(size):
        section = sorted(groups[i*len(groups)//size:(i+1)*len(groups)//size])
        chosen.append(section[(len(section)-1)*2//3][1])
    return chosen


def select(home,bvs):
    candidates = sorted(base.available(home,bvs),
        key=lambda item:len(item[1]['rows'])/max(.01,item[1]['duration']), reverse=True)
    sources, seen = [], set()
    for doc,p,f in candidates:
        bv = doc['bvid']
        if bv in seen:
            continue
        try:
            job = a.read(f/'asr.json')
            if job['ref']['key']!=a.key(doc,p) or k.wav_info(f/'source.wav')[1]!=job['ref']['pcm_hash']:
                raise ValueError('音频和转写任务不匹配')
            groups = windows(a.read(f/'chunks'/'spans.json'),p)
            if not groups:
                raise ValueError('有台词的切块不足一组')
            sources.append((bv,p,f,job['prompt'],groups))
        except (TypeError, KeyError, OSError, ValueError) as ex:
            print('跳过',bv,p['page'],ex)
            continue
        print(bv,'P'+str(p['page']),'每分钟 %.2f 条字幕，共抽 %d 块' %
              (len(p['rows'])*60/p['duration'],len(groups)*4), flush=True)
        seen.add(bv)
        if len(seen)==2:
            break
    if not sources:
        raise ValueError('未找到可用的整场 WAV 和切块缓存。请检查 F → 2 对应目录。')
    return sources


def measure(model, blocks, prompt, b, cuda):
    model.max_inference_batch_size = b
    cuda.synchronize()
    cuda.reset_peak_memory_stats()
    out = []
    started = perf_counter()
    for i in range(0,len(blocks),b):
        out.extend(base.batch_decode(model,blocks[i:i+b],prompt))
    cuda.synchronize()
    return out, dict(seconds=perf_counter()-started,
                     allocated_mib=round(cuda.max_memory_allocated()/1048576),
                     reserved_mib=round(cuda.max_memory_reserved()/1048576))


def summarize(groups,b):
    paired = [g for g in groups if str(b) in g['runs'] and '1' in g['runs']]
    if not paired:
        return None
    tests = [g['runs'][str(b)] for g in paired]
    total = sum(t['seconds'] for t in tests)
    diffs = [d for g in paired for d in g['vs_single'][str(b)]]
    return dict(chunks=len(diffs),seconds=total,baseline_sec=sum(g['runs']['1']['seconds'] for g in paired),
                speedup=sum(g['runs']['1']['seconds'] for g in paired)/total,
                peak_allocated_mib=max(t['allocated_mib'] for t in tests),
                raw_equal=sum(d['raw_equal'] for d in diffs),
                rows_equal=sum(d['rows_equal'] for d in diffs),
                normalized_equal=sum(d['edits']==0 for d in diffs),
                lines=[sum(d['lines'][i] for d in diffs) for i in (0,1)],
                edits=sum(d['edits'] for d in diffs), baseline_chars=sum(d['chars'][0] for d in diffs))


def run(home,bvs):
    import torch
    import migration as m
    from zj.reference import _read_wav_span_chunks_as_float32 as read_audio
    sources = select(home,bvs)
    report = dict(version='2.26',status='running',gpu=torch.cuda.get_device_name(),
                  aligner_cpu=bool(a.cfg.get('aligner_cpu')),oom=[],groups=[],summary={})
    model = m.get_model()
    disabled, warmed = set(), set()
    print('仅测 Qwen 含对齐。加载、读盘和预热不计时。',flush=True)
    with torch.inference_mode():
        for bv,p,f,prompt,windows_ in sources:
            for i,spans in enumerate(windows_):
                blocks = read_audio(f/'source.wav',spans)
                if len(blocks)!=4:
                    raise ValueError('WAV 切块不完整')
                g = dict(bvid=bv,page=p['page'],spans=spans,audio_sec=sum(e-s for s,e in spans),
                         order=[],runs={},vs_single={})
                outputs = {}
                for b in ORDERS[i]:
                    if b in disabled:
                        continue
                    print(bv,'组',i+1,'批量',b,flush=True)
                    step = 'warmup'
                    try:
                        if b not in warmed:
                            measure(model,blocks[:b],prompt,b,torch.cuda)
                            warmed.add(b)
                        step = 'timed'
                        outputs[b],stats = measure(model,blocks,prompt,b,torch.cuda)
                    except RuntimeError as ex:
                        if b==1 or not (isinstance(ex,torch.cuda.OutOfMemoryError)
                                        or 'out of memory' in str(ex).lower()):
                            raise
                        disabled.update(x for x in (2,4) if x>=b)
                        report['oom'].append(dict(bvid=bv,page=p['page'],group=i+1,batch=b,stage=step))
                    if b in disabled:
                        gc.collect()
                        torch.cuda.empty_cache()
                        print('显存不足，跳过该批量及更大批量，不用降档结果充当测速。',flush=True)
                        continue
                    g['runs'][str(b)] = stats
                    g['order'].append(b)
                    print('  %.2f 秒，峰值分配 %d MiB'%(stats['seconds'],stats['allocated_mib']), flush=True)
                for b in (2,4):
                    if b in outputs:
                        g['vs_single'][str(b)] = [compare(u,v) for u,v in zip(outputs[1],outputs[b],strict=True)]
                # Existing single-block answers serve as a repeatability check only.
                cached = [a.read(f/'chunks'/f'{round(s*16000)}_{round(e*16000)}.json') for s,e in spans]
                if all(cached):
                    g['old_vs_single'] = [compare(u,v) for u,v in zip(cached,outputs[1],strict=True)]
                report['groups'].append(g)
                k.save(REPORT,report)
    for b in (2,4):
        if b in disabled:
            continue
        result = summarize(report['groups'],b)
        if result:
            report['summary'][str(b)] = result
            print('批量 %d  加速 %.2f 倍  忽略标点空格后正文相同 %d/%d 块  含分句和时间完全相同 %d 块'%
                  (b,result['speedup'],result['normalized_equal'],result['chunks'],result['rows_equal']))
    report['status']='complete'
    k.save(REPORT,report)
    print('一致性不代表正确率。回传文件',REPORT)
