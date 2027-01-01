"""Read-only JXMN 2.5 B regression. No production imports until a local trial is requested."""
from pathlib import Path
import os, base64, json, sys, tempfile, wave, hashlib, argparse, webbrowser
ROOT=Path(__file__).resolve().parent
TESTS=ROOT/"data"/"tests"
HERE=ROOT/"jxmn_2.6_review.html"
CLIPS=[(3316.64,3318.56),(3319.12,3321.20)]
START=[3441,3300]
END=[3698,4327]


def payload(text, name):
    return text.split('id="'+name+'">',1)[1].split('</script>',1)[0]


def load_docs():
    return json.loads(payload(HERE.read_text('utf8'),'base26'))


def read_reports(docs, paths):
    waves=[]
    for n,d in enumerate(docs):
        prefix=d['key']+f"_{START[n]}_{END[n]}_ref25_"
        choices=list(paths) or list(TESTS.glob(prefix+"*.html"))
        for p in sorted(choices,key=lambda p:p.stat().st_mtime,reverse=True):
            if not p.name.startswith(prefix): continue
            raw=p.read_text('utf8')
            try:
                report=json.loads(payload(raw,'data'))
                if report['key']!=d['key'] or report['sample_rate']!=16000 or report['start']!=START[n]:continue
                pcm=base64.b64decode(payload(raw,'pcm').strip(),validate=True)
                if hashlib.sha256(pcm).hexdigest()!=d['pcm_hash']:continue
            except (IndexError,KeyError,ValueError):
                continue
            waves.append(pcm)
            print("音频已核验",p.name)
            break
        else:
            raise ValueError(f"未找到相同音频的 2.5 报告，请把 {prefix}B.html 放回 data/tests 再试。")
    return waves


def setup():
    from setup_dual import RUNTIME,MODELS
    sys.path.insert(0,str(RUNTIME))
    os.environ['JXMN_REFINE']='0'
    os.environ["OPENBLAS_NUM_THREADS"]="1"
    os.environ["MKL_NUM_THREADS"]="1"
    import numpy as np
    import dual_worker as dw
    from zj import engine as core
    class Capture(core.VoiceprintEngine):
        def extract_spans_batch(self,fetch,spans,sr,**opts):
            result=super().extract_spans_batch(fetch,spans,sr,**opts)
            self.pairs.update(zip(spans,result))
            return result
    if not dw.BANK.exists():raise ValueError("未找到 2.5 已建库的 jxmn_dual.npz，本工具不会建库。")
    with np.load(dw.BANK,allow_pickle=False) as z:
        bank={k:z[k] for k in ('signature','X_camp','X_wesp','y','members')}
    eng=Capture(cache_dir=MODELS,device=os.getenv('JXMN_VP_DEVICE','auto'),
                bank_path=dw.BANK,batch_size=32,num_threads=2,use_fp16=False)
    eng.trace_windows=True
    return eng,bank


def evidence(eng,pair,mode):
    from enrollment import NAMES
    import numpy as np
    if pair is None:return dict(label="无有效特征",counts=[],ranking=[])
    vc,vj=pair
    lbl,sps,ov,cos,prob=eng.score_window(vc,vj,eng.members)
    # Observe the unmodified score_window, including each speaker's OWN score.
    logits=(vj@eng.W+eng.b).astype(np.float64)
    probs=np.exp(logits-logits.max())
    probs/=probs.sum()
    ranking=[]
    for i in np.argsort(-probs):
        sims=eng._camp_by_cls[i]@vc
        k=min(5,len(sims))
        ranking.append([NAMES[eng.members[i]],round(float(np.partition(sims,-k)[-k:].mean()),4),round(float(probs[i]),4)])
    counted=mode=='multi' and (ov or (prob>=.72 and cos>=.42))
    return dict(label='+'.join(NAMES[k] for k in sps) or '其他/原声',
                counts=[NAMES[k] for k in sps] if counted else [],ranking=ranking)


def run_engine(eng,wav,d,start,trial=False):
    import dual_worker as dw
    from zj import engine as core
    items=[dict(start_sec=x['start_sec'],end_sec=x['end_sec'],content=x['content']) for x in d['rows']]
    eng.pairs={}
    tagged=dw.tag(eng,wav,items,start)
    if trial:
        for item,r in zip(tagged,d['rows'],strict=True):
            r['trial']=item['speaker_name']
            r['trial_score']=item['speaker_conf']
        return
    # Probe upstream's whole-line fallback on multi-speaker outputs as an independent control.
    extra={}
    with core.WavSliceReader(wav) as reader:
        sr=reader.sr
        for i,item in enumerate(tagged):
            if item['methods'][0]!='vote' or not item['overlap']:continue
            s,e=item['start_sec']-start,item['end_sec']-start
            extra[i]=(core._snap_audio_bounds(s,e,reader.total_samples,sr,bucket_samples=core._SOLO_BUCKET_SAMPLES)
                      if eng.device=='cuda' else (max(0,int(s*sr)),min(reader.total_samples,int(e*sr))))
        before=eng.pairs.copy()
        if extra:
            eng.extract_spans_batch(reader.read_float32,list(extra.values()),sr,need_wesp=True,
                batch_int16_fetcher=reader.read_int16_batch if reader.supports_int16_batch else None)
    for i,(item,r) in enumerate(zip(tagged,d['rows'],strict=True)):
        r.update(replay=item['speaker_name'],replay_score=item['speaker_conf'],windows=[],replay_method=item['methods'][0])
        for mode,l,h in item['voice_windows']:
            info=evidence(eng,before[l,h],mode)
            r['windows'].append(dict(mode=mode,l=l,h=h,**info))
        if i in extra:
            l,h=extra[i]
            info=evidence(eng,eng.pairs[l,h],"probe")
            r['windows'].append(dict(mode="probe",l=l,h=h,**info))
            r['whole']=info['label'] if info['ranking'] else None
    eng.pairs.clear()


def temporary_bank(eng,bank,pcm):
    import numpy as np
    from zj.engine import _l2_norm,fit_calibrated_classifier
    raw=np.frombuffer(pcm,'<i2')
    audio=[raw[round((s-3300)*16000):round((e-3300)*16000)].astype('float32')/32768 for s,e in CLIPS]
    pairs=eng.extract_pairs_batch(audio,16000)
    if any(p is None or p[1] is None or not np.isfinite(p[1]).all() for p in pairs):
        raise ValueError("候选样本无法提取，停止本次试验。")
    c=np.vstack([bank['X_camp'],_l2_norm(np.stack([p[0] for p in pairs]))])
    w=np.vstack([bank['X_wesp'],_l2_norm(np.stack([p[1][192:] for p in pairs]))])
    y=np.r_[bank['y'],np.full(len(pairs),eng.idx_map['ahua'],dtype=bank['y'].dtype)]
    W,b=fit_calibrated_classifier(c,w,y)
    eng.set_classifier(c,y,W,b)


def compare(docs,waves,trial):
    eng,bank=setup()
    from enrollment import NAMES
    meta=dict(backend=str(eng.backend),bank=str(bank["signature"]),
              counts={NAMES[x]:int((bank["y"]==i).sum()) for i,x in enumerate(bank["members"])},trial=trial)
    print("当前声纹库",meta['counts'],meta['backend'])
    with tempfile.TemporaryDirectory() as temp:
        paths=[]
        for i,(d,pcm) in enumerate(zip(docs,waves,strict=True)):
            path=Path(temp)/f"{i}.wav"
            with wave.open(str(path),'wb') as f:
                f.setparams((1,2,16000,0,'NONE',''));f.writeframes(pcm)
            paths.append(path)
            print("复跑原库",d['key'],flush=True)
            run_engine(eng,path,d,START[i])
        if trial:
            print("只在内存中增补阿花两条自然声。")
            temporary_bank(eng,bank,waves[1])
            for i,d in enumerate(docs):
                print("临时库",d['key'],flush=True)
                run_engine(eng,paths[i],d,START[i],True)
    return meta


def write_report(docs,waves,meta,out):
    html=HERE.read_text('utf8')
    # Replace fixed slots before inserting any user data.
    html=html.replace('id="meta26">{}</script>','id="meta26">'+json.dumps(meta,ensure_ascii=False).replace('<',r'\u003c')+'</script>')
    for i,pcm in enumerate(waves):
        slot=f'id="wave{i}">'
        html=html.replace(slot+'</script>',slot+base64.b64encode(pcm).decode('ascii')+'</script>')
    data=payload(html,'base26')
    html=html.replace(data,json.dumps(docs,ensure_ascii=False,allow_nan=False).replace('<',r'\u003c'),1)
    out.parent.mkdir(parents=True,exist_ok=True)
    tmp=out.with_suffix(".html.tmp")
    tmp.write_text(html,'utf8')
    tmp.replace(out)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--trial',action='store_true',help='另做阿花自然声临时库试验')
    ap.add_argument('--audio',action='store_true',help='仅载入音频，不读声纹库')
    ap.add_argument('--no-open',action='store_true')
    ap.add_argument("paths",nargs="*",type=Path)
    args=ap.parse_args()
    docs=load_docs()
    waves=read_reports(docs,args.paths)
    if not args.audio:
        for doc in docs:
            for row in doc['rows']:
                for field in ('replay','replay_score','windows','replay_method','whole','trial','trial_score'):
                    row.pop(field,None)
    meta={} if args.audio else compare(docs,waves,args.trial)
    out=TESTS/('jxmn27_'+('audio' if args.audio else 'trial' if args.trial else 'votes')+'.html')
    write_report(docs,waves,meta,out)
    print("本地复核报告",out)
    if not args.no_open:webbrowser.open(out.as_uri())


if __name__=='__main__':main()
