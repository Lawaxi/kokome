"""2.15 comparison runner. Production recognition never imports this module."""
from pathlib import Path
import base64, hashlib, json, math, os, re, subprocess, sys, tempfile, wave, webbrowser
from datetime import datetime
from collections import Counter
from setup_dual import RUNTIME, MODELS, digest
if __name__=='__main__' and sys.argv[1:2]==['worker']:
    sys.path.insert(0,str(RUNTIME))
    os.environ['OPENBLAS_NUM_THREADS']=os.environ['MKL_NUM_THREADS']='1'

import numpy as np
import archive as a
import dual_worker as dw
import speaker215 as sp
from zj import engine as core
from report28 import same

TESTS=a.D/'tests'
EXPERIMENT='2.16'
LABELS=sp.LABELS
OTHER=sp.OTHER
PUBLIC={n for k,n in dw.en.NAMES.items() if k not in dw.en.LOCAL}

def read_bank(samples,sig):
    if not dw.BANK.exists():raise ValueError('未找到当前声纹库，请先检查菜单 8 的建库结果。')
    with np.load(dw.BANK,allow_pickle=False) as z:
        if str(z['signature'])!=sig or list(z['members'])!=list(dw.VOICEPRINT_MEMBERS):
            raise ValueError('标注与库不一致，已停止。请核对 6 和 8，本实验不会重建声纹库。')
        c,w,y,W,b=(z[k] for k in ('X_camp','X_wesp','y','W','b'))
    if (len(samples)!=len(y) or y.ndim!=1 or c.shape!=(len(y),192) or w.shape!=(len(y),256)
        or [x[0] for x in samples]!=[dw.VOICEPRINT_MEMBERS[i] for i in y]
        or not all(np.isfinite(t).all() for t in (c,w,W,b))):
        raise ValueError('声纹库样本顺序、数量或维度不一致，不能可靠地按来源分组。')
    return c,w,y,W,b,np.asarray([str(x[1]) for x in samples])

def shifted(times,start,limit,delta):
    shifted_times=[]
    valid=[]
    for s,e in times:
        ok=s+delta>=start and e+delta<=limit
        shifted_times.append((s+delta,e+delta) if ok else (s,e))
        valid.append(ok)
    return shifted_times,valid

def worker(task):
    job=a.read(task)
    samples,sig=dw.inputs()
    c,w,y,W,b,sources=read_bank(samples,sig)
    bank_id=digest(dw.BANK)
    if sig!=job['sig'] or bank_id!=job['bank']:raise ValueError('运行前声纹库已变化')
    eng=dw.get_engine(device=os.getenv('JXMN_VP_DEVICE','auto'),cls=sp.ReuseEngine,readonly=True)
    # The cache contains only model outputs and sample bounds, no labels or classifier decisions.
    models=[digest(MODELS/name) for name in (core.CAMP_MODEL_NAME,core.WESP_MODEL_NAME)]
    version=['2.15',eng.backend,digest(Path(core.__file__)),*models]
    print('分开拟合 CAM++ 与 WeSpeaker 分类头，参数仅在内存使用。',flush=True)
    scorer=sp.Scorer(eng,c,w,y,sources)
    results=[]
    for doc in job['jobs']:
        wav=Path(doc['wav'])
        stem=hashlib.sha256(json.dumps([version,digest(wav)]).encode()).hexdigest()
        path=dw.en.HOME/'cache215'/(stem+'.npz')
        eng.begin(path)
        print(doc['bv'],'可复用窗口',len(eng.pool),flush=True)
        scorer.memo.clear()
        eng.set_classifier(c,y,W,b)
        def run(which):
            result=sp.infer(eng,which,wav,doc['times'],doc['start'])
            if not job['jitter']:
                return result
            with wave.open(str(wav),'rb') as reader:
                limit=doc['start']+reader.getnframes()/16000
            for delta in (-.16,.16):
                print('声纹窗口偏移',round(delta*1000),'毫秒',flush=True)
                intervals,valid=shifted(doc['times'],doc['start'],limit,delta)
                moved=sp.infer(eng,which,wav,intervals,doc['start'])
                for before,after,ok in zip(result,moved,valid,strict=True):
                    if ok:before.setdefault('jitter',[]).append(after['pred'])
                    else:before['edge']=True
            for row in result:
                if row.pop('edge',False):row.pop('jitter',None)
            return result
        result={'full':run(scorer)}
        keep=sources!=doc['bv']
        result['same_bv']=int((~keep).sum())
        if job['strict']:
            if keep.all():
                result['holdout']=result['full']
            elif np.bincount(y[keep],minlength=len(LABELS)).min()<3:
                result['skipped']='排除该 BV 后有成员少于三条，整组严格对照不汇总'
            else:
                print('临时排除同 BV',result['same_bv'],'条，重新拟合分类头',flush=True)
                cc,ww,yy=c[keep],w[keep],y[keep]
                weights,bias=core.fit_calibrated_classifier(cc,ww,yy)
                eng.set_classifier(cc,yy,weights,bias)
                result['holdout']=run(sp.Scorer(eng,cc,ww,yy,sources[keep]))
        eng.commit(path)
        result.update(extracted=eng.fresh,unique_windows=len(eng.pool))
        print('本段新提取',eng.fresh,'个窗口，总窗口',len(eng.pool),flush=True)
        results.append(result)
    a.save(task.with_suffix('.out'),dict(backend=eng.backend,results=results))

def clean_job(ref,wav,raw):
    if not raw or len(raw)%2 or hashlib.sha256(raw).hexdigest()!=ref['pcm_hash']:
        raise ValueError('测试页 PCM 校验失败')
    if not re.fullmatch(r'BV[A-Za-z0-9]{10}_P[0-9]+_[0-9]+',ref['key']):
        raise ValueError('无法确认 BV 与分 P')
    times=[[r['start_sec'],r['end_sec']] for r in ref['rows']]
    start=ref['start']
    if (not times or not math.isfinite(start) or any(not (start-.05<=u<v<=start+len(raw)/32000+.15)
             for u,v in times) or any(t[0]>n[0] for t,n in zip(times,times[1:]))):
        raise ValueError('字幕为空、时间越界或未按起点排序。请核对原测试页。')
    with wave.open(str(wav),'wb') as f:
        f.setparams((1,2,16000,0,'NONE',''))
        f.writeframes(raw)
    return dict(wav=str(wav),times=times,start=start,bv=ref['key'].split('_')[0])

def custom(path,review=None):
    # Parse a local 2.8 C test report as data. Never execute the page.
    s=path.read_text('utf-8-sig')
    def field(name):
        try:return s.split('id="'+name+'">',1)[1].split('</script>',1)[0].strip()
        except IndexError:raise ValueError('请选择 T 或 9 生成的 _ref28_C.html') from None
    docs=json.loads(field('base26'))
    if len(docs)!=1:raise ValueError('请选择单段 C 测试页')
    ref=docs[0]
    pcm=base64.b64decode(field('wave0'),validate=True)
    ref['pcm_hash']=hashlib.sha256(pcm).hexdigest()
    marks=a.read(review) if review else None
    if review and (not isinstance(marks,list) or len(marks)!=len(ref['rows'])):
        raise ValueError('复核文件不存在或行数不符')
    for i,row in enumerate(ref['rows']):
        row['truth']=None
        if marks is None:continue
        m=marks[i]
        if (m['key']!=ref['key'] or m['index']!=i or
                any(m[k]!=row[k] for k in ('content','start_sec','end_sec'))):
            raise ValueError('复核与测试页不匹配，行号 '+str(i+1))
        if m['kind'] in ('未审','待定'):continue
        if m['kind'] not in ('确认','纠正'):raise ValueError('复核状态无法识别')
        truth=m['truth']
        if not isinstance(truth,str):raise ValueError('缺少人工判定')
        names=truth.split('+')
        if truth!=OTHER and (not 1<=len(names)<=2 or len(set(names))!=len(names) or not set(names)<=set(LABELS)):
            raise ValueError('复核姓名无法识别')
        row['truth']=truth
    return [ref],[pcm]

def measure(rows,mode):
    valid=[r for r in rows if r['truth']]
    pick=lambda r:r['pred'][mode]
    hit=lambda r:same(pick(r),r['truth'])
    old=lambda r:same(r['pred']['C'],r['truth'])
    return dict(n=len(valid),ok=sum(map(hit,valid)),
        gain=sum(hit(r) and not old(r) for r in valid),
        loss=sum(old(r) and not hit(r) for r in valid),
        changes=sum(not same(pick(r),r['pred']['C']) for r in valid))

def metrics(rows,mode):
    valid=[r for r in rows if r['truth']]
    def subset(fn):return measure([r for r in valid if fn(r)],mode)
    def pred(r):return sp.parts(r['pred'][mode])
    def true(r):return sp.parts(r['truth'])
    def group(r):
        if r['pred']['B']==OTHER:return '拒识'
        s=r['Bscore']
        return '<0.4' if s<.4 else '0.4–0.5' if s<.5 else '0.5–0.6' if s<.6 else '0.6–0.7' if s<.7 else '≥0.7'
    counts={}
    for name in LABELS:
        counts[name]=dict(solo=subset(lambda r:r['truth']==name),
            hit=sum(name in true(r)&pred(r) for r in valid),
            extra=sum(name in pred(r)-true(r) for r in valid),
            missed=sum(name in true(r)-pred(r) for r in valid))
    return dict(all=measure(valid,mode),per_member=counts,
        solo=subset(lambda r:len(true(r))==1),dual=subset(lambda r:len(true(r))==2),
        short=subset(lambda r:r['end']-r['start']<1),
        low=subset(lambda r:r['pred']['B']!=OTHER and r['Bscore']<.5),
        high_double=subset(lambda r:'+' in r['pred']['B'] and r['Bscore']>=.7),
        score_bands={name:subset(lambda r:group(r)==name) for name in
                     ['<0.4','0.4–0.5','0.5–0.6','0.6–0.7','≥0.7','拒识']},
        clips={key:subset(lambda r:r['key']==key) for key in dict.fromkeys(r['key'] for r in rows)},
        false_dual=sum(len(pred(r))==2 and len(true(r))<2 for r in valid),
        missing_dual=sum(len(pred(r))<2 and len(true(r))==2 for r in valid),
        other=sum(not pred(r) for r in valid),
        public=dict(hit=sum(len(pred(r)&true(r)&PUBLIC) for r in valid),
            extra=sum(len((pred(r)-true(r))&PUBLIC) for r in valid),
            missed=sum(len((true(r)-pred(r))&PUBLIC) for r in valid),
            staff_only_as_member=sum(bool(pred(r)&PUBLIC) and true(r)==set(LABELS)-PUBLIC for r in valid)),
        confusion=dict(Counter(r['truth']+' → '+r['pred'][mode] for r in valid if not same(r['truth'],r['pred'][mode]))))


def modes(timed):
    result={**sp.MODES,'G':'按原判分流'}
    if timed:result['J']='三次取音复核'
    return result

def route(p):
    # Trust same-recording anchors only for resolving an existing double.
    if '+' in p['C']:return p['D6']
    if p['C']==OTHER:return OTHER
    return p['D5']

def combine(p,why,offsets,timed):
    preds=dict(p,G=route(p))
    reason=dict(why)
    if not same(preds['G'],p['C']):
        reason['G']='双人由同场清晰句复核' if '+' in p['C'] else '相邻句和本句声纹支持'
    out=dict(pred=preds,reason=reason)
    if not timed:return out
    center=preds['G']
    preds['J']=center
    reason['J']=reason.get('G','沿用 G 判定')
    if not offsets or len(offsets)!=2:
        reason['J']='边界无法双向移动，沿用 G'
        return out
    early,late=(dict(v,G=route(v)) for v in offsets)
    out['jitter']=[early,late]
    out['sensitive']=any(not same(x['G'],center) for x in (early,late))
    target=early['G']
    if (target in LABELS and target==late['G'] and center!=OTHER and
        (center in LABELS or target in center.split('+')) and target!=center):
        preds['J']=target
        reason['J']='提前与推后都指向同一单人，原 G 为 '+center
    return out

def collect(refs,res,lane,timed=False):
    rows=[]
    for doc,(ref,block) in enumerate(zip(refs,res,strict=True)):
        for idx,(r,p) in enumerate(zip(ref['rows'],block[lane],strict=True)):
            # Compute G/J before attaching any manual decision. No time, BV, or identity exceptions.
            p={**p,**combine(p['pred'],p['reason'],p.get('jitter'),timed)}
            rows.append(dict(doc=doc,key=ref['key'],index=idx,start=r['start_sec'],end=r['end_sec'],
                             truth=r.get('truth'),**p))
    scores={k:metrics(rows,k) for k in modes(timed)}
    eligible=[r for r in rows if r['truth'] and 'jitter' in r]
    if eligible:
        for k,s in scores.items():
            if k=='J':
                # J depends on both offset runs. Do not pretend it was stressed independently.
                s['by_G_stability']={name:measure([r for r in eligible if r['sensitive']==flag],k)
                                     for name,flag in [('unstable',True),('stable',False)]}
                continue
            def hit(r):return same(r['truth'],r['pred'][k])
            def steady(r):return all(same(r['pred'][k],m[k]) for m in r['jitter'])
            s['jitter']=dict(n=len(eligible),
                correct=sum(map(hit,eligible)),
                early_correct=sum(same(r['truth'],r['jitter'][0][k]) for r in eligible),
                late_correct=sum(same(r['truth'],r['jitter'][1][k]) for r in eligible),
                changed=sum(not steady(r) for r in eligible),
                all_correct=sum(steady(r) and hit(r) for r in eligible),
                rescued=sum(not hit(r) and any(same(r['truth'],m[k]) for m in r['jitter']) for r in eligible))
    return dict(scores=scores,rows=rows,pending=sum(not r['truth'] for r in rows))

def report(path,result,refs,audio):
    template=(a.ROOT/'lab216.html').read_text('utf8')
    caption=[dict(key=d['key'],start=d['start'],text=[r['content'] for r in d['rows']]) for d in refs]
    data=json.dumps(dict(**result,clips=caption),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    body=template.replace('%%JSON%%',data)
    before,after=body.split('<!--AUDIO215-->',1)
    tmp=path.with_suffix('.html.tmp')
    with tmp.open('w',encoding='utf8') as f:
        f.write(before)
        for i,raw in enumerate(audio):
            f.write(f'<script type="application/octet-stream" id="pcm{i}">')
            for start in range(0,len(raw),3*65536):
                f.write(base64.b64encode(raw[start:start+3*65536]).decode('ascii'))
            f.write('</script>')
        f.write(after)
    tmp.replace(path)

def run(choice,custom_page=None,review=None):
    import tools28
    TESTS.mkdir(parents=True,exist_ok=True)
    samples,sig=dw.inputs()
    read_bank(samples,sig)
    stamp=digest(dw.BANK)
    strict=choice in ('2','3','5')
    timed=choice in ('3','5')
    with tempfile.TemporaryDirectory(dir=TESTS) as work:
        root=Path(work)
        if choice=='3':
            refs,audio=custom(custom_page,review)
        else:
            refs=a.read(a.ROOT/'review28_cases.json')
            audio=[tools28.original_pcm(ref,root) for ref in refs]
        jobs=[clean_job(d,root/f'clip{i}.wav',raw) for i,(d,raw) in enumerate(zip(refs,audio,strict=True))]
        task=root/'infer.json'
        a.save(task,dict(jobs=jobs,sig=sig,bank=stamp,strict=strict,jitter=timed))
        cmd=[sys.executable,str(a.ROOT/'lab216.py'),'worker',str(task)]
        proc=subprocess.run(cmd)
        if proc.returncode:
            if os.getenv('JXMN_VP_DEVICE')=='cpu' or proc.returncode in (-2,130,-1073741510,3221225786):
                proc.check_returncode()
            print('声纹进程异常，尝试 CPU。若两次均失败请保留上面的日志。')
            subprocess.run(cmd,env=dict(os.environ,JXMN_VP_DEVICE='cpu'),check=True)
        data=a.read(task.with_suffix('.out'))
    if sig!=dw.inputs()[1] or digest(dw.BANK)!=stamp:raise RuntimeError('运行期间库或标注发生变化，本次作废')
    res=data['results']
    output=dict(version=EXPERIMENT,choice=choice,backend=data['backend'],bank=stamp[:16],bank_size=len(samples),
        labels=LABELS,score_columns=['joint','cosine','camp','wesp','balanced_similarity'],
        modes=modes(timed),created=datetime.now().isoformat(timespec='seconds'),
        sources=[dict(key=ref['key'],pcm=ref['pcm_hash'][:16],**{k:v for k,v in x.items() if k not in ('full','holdout')})
                  for ref,x in zip(refs,res,strict=True)],runs={})
    for block in res:
        if block.get('skipped'):print(block['skipped'])
    for lane in (['full','holdout'] if strict and all('holdout' in r for r in res) else ['full']):
        block=collect(refs,res,lane,timed)
        output['runs'][lane]=block
        print('全库' if lane=='full' else '排除同 BV','计分',block['scores']['C']['all']['n'],'待定或未审',block['pending'])
        if not block['scores']['C']['all']['n']:
            print('未提供已审标签，仅比较各版本预测。')
            continue
        for k,m in block['scores'].items():
            print(f"{k:3} {m['all']['ok']}/{m['all']['n']}  相对 C 改对 {m['all']['gain']} 改错 {m['all']['loss']}  真双人 {m['dual']['ok']}/{m['dual']['n']}  五人多标 {m['public']['extra']} 漏标 {m['public']['missed']}")
        if block['scores']['C'].get('jitter'):
            print('±160 ms 压力测试，C 的三次判定都正确',block['scores']['C']['jitter']['all_correct'],
                '句，G 三次都正确',block['scores']['G']['jitter']['all_correct'],'句')
    name='jxmn216_result' if choice!='3' else 'jxmn216_'+refs[0]['key']+'_'+str(int(refs[0]['start']))
    path=TESTS/(name+'.json')
    # Keep previous JSON comparisons; no retained copies of audio reports.
    if path.is_file():
        hist=TESTS/'history216'
        hist.mkdir(exist_ok=True)
        (hist/(path.stem+'_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.json')).write_bytes(path.read_bytes())
    tmp=path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(output,ensure_ascii=False,allow_nan=False,separators=(',',':')),encoding='utf8')
    tmp.replace(path)
    print('回传这个 JSON 即可',path)
    view=path.with_suffix('.html')
    report(view,output,refs,audio)
    print('本地试听页',view)
    webbrowser.open(view.as_uri())

def ask_path(prompt):
    path=input(prompt).strip().strip('"').strip("'")
    return Path(path) if path else None

if __name__=='__main__':
    choice=sys.argv[1] if len(sys.argv)>1 else '1'
    if choice=='worker':
        worker(Path(sys.argv[2]))
    elif choice in ('1','2','5'):run(choice)
    elif choice=='3':
        page=ask_path('拖入一份 T 或 9 生成的 _ref28_C.html > ')
        if page:run(choice,page,ask_path('拖入该页导出的 jxmn28_review.json，回车仅看预测 > '))
    else:sys.exit('请选 1、2 或 3')
