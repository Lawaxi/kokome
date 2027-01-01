"""V rechecks fixed subtitles; K audits existing labels; P appends unlabelled clips."""
from pathlib import Path
from collections import Counter, defaultdict
import sys, tempfile, wave, hashlib, json, base64, webbrowser, html, re, math
from urllib.parse import quote
import numpy as np
import archive as a
import enrollment as en
import dual_worker as dw
from report28 import present, same, measure, write


def fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()


def original_pcm(ref,root):
    import migration
    key=ref['key']
    files=list((a.D/'tests').glob(key+'_*_ref25_*.html'))
    files.sort(key=lambda p:p.stat().st_mtime,reverse=True)
    for file in files:
        try:
            s=file.read_text('utf8')
            meta=json.loads(s.split('id="data">',1)[1].split('</script>',1)[0])
            if meta['start']!=ref['start'] or meta['key']!=key or meta['sample_rate']!=16000:continue
            raw=base64.b64decode(s.split('id="pcm">',1)[1].split('</script>',1)[0].strip(),validate=True)
            if fingerprint(raw)==ref['pcm_hash']:
                print("音频匹配",file.name)
                return raw
        except (KeyError,ValueError,IndexError):
            continue
    # Only use the existing local m4a and verify it before accepting the timeline.
    for src in (a.D/'audio').rglob(key+'.m4a'):
        tmp=root/'local.wav'
        migration.convert(src,tmp,ref['start'],round(ref['end'])-ref['start'])
        with wave.open(str(tmp),'rb') as reader:raw=reader.readframes(reader.getnframes())
        if fingerprint(raw)==ref['pcm_hash']:return raw
    raise ValueError("缺少匹配原音。请将 "+key+" 对应的 2.5 B 原始 HTML 放回 data/tests。")


def changes(docs):
    rs=[r for doc in docs for r in doc['rows']]
    valid=[r for r in rs if r['truth']]
    changes=[]
    for doc in docs:
        for r in doc['rows']:
            if same(r['speaker_name'],r['replay']):continue
            changes.append(dict(key=doc['key'],**{k:r[k] for k in ('index','start_sec','end_sec','truth','replay',
                'replay_score','speaker_name','speaker_conf','decision','whole')}))
    def by_member(name):
        solo=[r for r in valid if r['truth']==name]
        return dict(single_truth=measure(solo),
            misses=sum(name in r['truth'].split('+') and name not in r['speaker_name'].split('+') for r in valid),
            extra=sum(name not in r['truth'].split('+') and name in r['speaker_name'].split('+') for r in valid),
            correct_low=sum(r['speaker_name']==name and r['speaker_conf']<.50 for r in solo))
    return dict(total=len(rs),pending=len(rs)-len(valid),
        per_speaker={name:by_member(name) for name in en.NAMES.values()},
        low_original=measure([r for r in valid if r['replay']!='其他/原声' and r['replay_score']<.5]),
        short_original=measure([r for r in valid if r['end_sec']-r['start_sec']<1]),
        high_original_dual=measure([r for r in valid if '+' in r['replay'] and r['replay_score']>=.70]),
        baseline_changes=sum(not same(r['historical'],r['replay']) for r in rs),
        overall=measure(valid),real_dual=measure([r for r in valid if '+' in r['truth']]),
        originally_single=measure([r for r in valid if '+' not in r['replay'] and r['replay']!='其他/原声']),
        per_clip={doc['key']:measure(doc['rows']) for doc in docs},
        decisions=dict(Counter(r['decision'] for r in rs)),changed=changes)


def validate():
    from compare25 import attribute
    refs=a.read(a.ROOT/'review28_cases.json')
    result_dir=a.D/'tests'
    result_dir.mkdir(parents=True,exist_ok=True)
    docs=[];audio=[]
    sig=dw.inputs()[1]
    with tempfile.TemporaryDirectory(dir=result_dir) as job:
        root=Path(job)
        for ref in refs:
            raw=original_pcm(ref,root)
            audio.append(raw)
            wav=root/'part.wav'
            with wave.open(str(wav),'wb') as f:
                f.setparams((1,2,16000,0,'NONE',''));f.writeframes(raw)
            # No human labels, model decisions, or notes reach the speaker subprocess.
            clean=[{k:r[k] for k in ('start_sec','end_sec','content')} for r in ref['rows']]
            tagged=attribute(wav,clean,ref['start'],'C',True,readonly=True)
            view=[present(r,i,ref['rows'][i]) for i,r in enumerate(tagged)]
            docs.append(dict(key=ref['key'],start=ref['start'],end=ref['end'],rows=view))
    if dw.inputs()[1]!=sig:raise RuntimeError('标注在复跑时发生变动，请单独运行 V。')
    summary=changes(docs)
    summary['original_bank']=all(r['bank']==sig for r in refs)
    if not summary['original_bank'] or summary['baseline_changes']:
        print('注意：声纹库或原判已变化。统计按本次重算的原判与 C 对照。')
    print('本次复跑',summary['overall'],'真实双人',summary['real_dual'])
    try:
        summary['audit']=audit(False)
    except (OSError,KeyError,ValueError,RuntimeError) as ex:
        print('K 未完成，V 结果仍保留',ex)
        summary['audit']='请单独运行 K 查看原因'
    a.save(result_dir/'jxmn28_result.json',summary)
    print('请回传这份小文件',result_dir/'jxmn28_result.json')
    out=result_dir/'jxmn28_validation.html'
    write(out,docs,audio)
    webbrowser.open(out.as_uri())


def rank_samples(samples,camp,wesp,y):
    """Cross-BV nearest-neighbor diagnostic. Never treat the sample as its own neighbor."""
    import collections
    speakers=list(dw.VOICEPRINT_MEMBERS)
    if len(y)!=len(samples) or [speakers[i] for i in y]!=[s[0] for s in samples]:
        raise ValueError("库与样本顺序不一致，请核对 7 的有效样本数，不要按旧下标改标。")
    joint=dw._l2_norm(np.hstack([.75*camp,.25*wesp]))
    bv=np.asarray([s[1] for s in samples])
    out=[]
    for i,(speaker,bvid,path,_) in enumerate(samples):
        candidates=[]
        sims=joint@joint[i]
        for n,key in enumerate(speakers):
            valid=np.flatnonzero((bv!=bvid)&(y==n))
            if not len(valid):continue
            ids=valid[np.argsort(-sims[valid])[:5]]
            candidates.append((key,float(sims[ids].mean()),samples[int(ids[0])][2].name,len(ids)))
        mine=next((v for v in candidates if v[0]==speaker),None)
        rival=max((v for v in candidates if v[0]!=speaker),key=lambda v:v[1],default=None)
        gap=round(mine[1]-rival[1],5) if mine and rival else None
        out.append(dict(speaker=speaker,bvid=bvid,clip=path.name,other=rival[0] if rival else None,
                        own=round(mine[1],4) if mine else None,rival=round(rival[1],4) if rival else None,
                        own_count=mine[3] if mine else 0,other_count=rival[3] if rival else 0,
                        margin=gap,neighbor=rival[2] if rival else None,
                        own_neighbor=mine[2] if mine else None,flag=gap is not None and gap<=0))
    return sorted(out,key=lambda x:(x['margin'] is None,x['margin'] or 0))


def audit(open_page=True):
    samples,sig=dw.inputs()
    if not dw.BANK.exists():raise ValueError("没有双模型库，请确认是否运行过 7。")
    with np.load(dw.BANK,allow_pickle=False) as z:
        if str(z['signature'])!=sig or list(z['members'])!=list(dw.VOICEPRINT_MEMBERS):
            raise ValueError("标签与当前声纹库不一致。K 不会重建或改变标注。")
        ranking=rank_samples(samples,z['X_camp'],z['X_wesp'],z['y'])
    summary={}
    for k in dw.VOICEPRINT_MEMBERS:
        mine=[r for r in ranking if r['speaker']==k]
        summary[en.NAMES[k]]=dict(samples=len(mine),videos=len({r['bvid'] for r in mine}),
            flagged=sum(r['flag'] for r in mine),no_cross_video=sum(r['margin'] is None for r in mine),
            rivals=dict(Counter(en.NAMES[r['other']] for r in mine if r['flag'])))
    a.save(en.HOME/'audit28.json',dict(signature=sig,items=ranking,summary=summary))
    out=en.HOME/'audit28.html'
    def button(name,label):
        if not name:return '—'
        return '<button data-src="clips/'+quote(name,safe='')+'">'+html.escape(label)+'</button>'
    with out.open("w",encoding="utf8") as f:
        f.write("""<!doctype html><meta charset="utf-8"><title>见习魔女 · 声纹库排查</title>
<style>body{font:15px/1.6 system-ui;color:#263043;margin:3vw}table{width:100%;border-collapse:collapse}td,th{text-align:left;border-bottom:1px solid #ddd;padding:8px}button{border:1px solid #dcd7ee;background:white;padding:7px;color:#533fb1;cursor:pointer;border-radius:6px}tr.bad{background:#fff2df}header{position:sticky;top:0;background:white;padding:6px}</style>
<h2>跨录播样本核对</h2><p>同一 BV 全部排除。比较联合声纹最接近的至多五条样本的平均余弦相似度，按本人减他人的差值排序。橙色仅表示更像其他人，可能来自相同的录音条件。请先试听。本页只读，改标请从 6 → 4 进入。</p>
<header><audio controls></audio>　<label><input type="checkbox">只看橙色</label></header>
<table><tr><th>序号 / BV</th><th>原标注</th><th>跨场本人</th><th>最相近他人</th><th>差值</th></tr>""")
        for i,r in enumerate(ranking,1):
            f.write('<tr class="'+('bad' if r['flag'] else 'normal')+'"><td>'+str(i)+'　'+html.escape(r['bvid'])+'</td><td>'+
                    button(r['clip'],'听 '+en.NAMES[r['speaker']])+'</td><td>'+
                    button(r['own_neighbor'],str(r['own'])+f"（{r['own_count']} 条）")+'</td><td>'+
                    button(r['neighbor'],en.NAMES.get(r['other'],'')+' '+str(r['rival'])+f"（{r['other_count']} 条）")+'</td><td>'+
                    (str(r['margin']) if r['margin'] is not None else '缺跨场参照')+'</td></tr>')
        f.write("""</table><script>const a=document.querySelector('audio');document.onclick=e=>{if(e.target.dataset.src){a.src=e.target.dataset.src;a.play()}};document.querySelector('input').onchange=e=>document.querySelectorAll('tr.normal').forEach(x=>x.hidden=e.target.checked)</script>""")
    print('K 只读对照',out)
    for n,v in summary.items():print(n,v)
    if open_page:webbrowser.open(out.as_uri())
    return summary


def seconds(text):
    parts=text.strip().replace('：',':').split(':')
    if not 1<=len(parts)<=3 or not all(v.isdecimal() for v in parts) or any(int(v)>=60 for v in parts[1:]):
        raise ValueError("时间格式请用秒、分:秒或时:分:秒")
    return sum(int(v)*60**i for i,v in enumerate(reversed(parts)))


def supplement():
    import group_samples as g
    from voice import run_worker
    from unattended import awake
    en.load()
    events={e['bvid']:e for e in a.catalog()}
    print('从已收录的不同 BV 的 P1 中追加候选。不会自动标注。默认每场最多 5 条。')
    jobs=[];seen=set()
    while True:
        key=input("粘贴 BV、开始、结束，以空格分开，回车开始提取 > ").strip()
        if not key:break
        bv,l,r=key.split()
        if bv not in events:raise ValueError('请从已扫描的录播中选择 BV')
        if bv in seen:raise ValueError('同一轮每个 BV 只选一个时段')
        s,e=seconds(l),seconds(r)
        if e-s<3 or not g.training_ranges(bv,s,e):raise ValueError('时段太短或与验证时段重合')
        seen.add(bv);jobs.append((bv,s,e))
    if not jobs:return
    weights=a.M/'pyannote-community-1'/'embedding'/'pytorch_model.bin'
    with awake():
        todo=g.plan(jobs)
        run_worker(en.uncached(todo,weights))
        g.collect(todo,limit=5)
    print('候选已追加，6 → 5 仅听本次补样。确认前不会进入声纹库。')


if __name__=='__main__':
    {'v':validate,'k':audit,'p':supplement}[sys.argv[1].lower()]()
