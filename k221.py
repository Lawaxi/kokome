"""K6/K7 experiment only. Original inference, ground truth, and scoring stay separate."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import archive as a
from setup_dual import digest
from k221_rules import MODES, OTHER, predict, metrics, members
from video_admin import TESTS as VIDEO_TESTS, IDS
import k222
import k223
import k224
import k228

ROOT = a.ROOT
BASE = a.D / 'tests'
HOME = BASE / 'k221'
RESULT = BASE / 'jxmn221_result.json'
OLD = BASE / 'jxmn219_result.json'
BANK = a.D / 'private' / 'six' / 'jxmn_dual.npz'
LABELS = ['阿花','等等','茉莉','千千','血姬','臣在']
# N-only test condition. Never mutate H metadata or the shared test plan.
CHENZAI_CASE = 'BV1cd826jEfL'
TESTS = [dict(t, participants=list(dict.fromkeys([*t['participants'], IDS['臣在']])))
         if t['bvid']==CHENZAI_CASE else t for t in VIDEO_TESTS]
GUESTS = {t['bvid']:t for t in TESTS}
NAMES = {v:k for k,v in IDS.items()}
ENTRY = Path(__file__).resolve()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=path.parent,delete=False) as f:
        json.dump(value,f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    Path(f.name).replace(path)


def refs():
    return a.read(ROOT/'review28_cases.json')


def model_stamp(folder):
    return [(p.relative_to(folder).as_posix(),p.stat().st_size,p.stat().st_mtime_ns)
            for p in sorted(folder.rglob('*')) if p.is_file() and '.cache' not in p.parts]


def wav_info(path):
    with wave.open(str(path),'rb') as f:
        if f.getparams()[:3]!=(1,2,16000):
            raise ValueError('需要单声道 16 kHz PCM')
        pcm = f.readframes(f.getnframes())
        if len(pcm)!=f.getnframes()*2 or not pcm:
            raise ValueError('缓存音轨不完整')
    return len(pcm)/32000,hashlib.sha256(pcm).hexdigest()


def guest_audio(case, folder):
    import migration as m
    bv = case['bvid']
    raw = a.read(a.D/'source'/f'{bv}.json') or a.read(folder/'source.json')
    if not raw:
        raw = dict(view=a.get('web-interface/view',bvid=bv))
        if raw['view']['bvid']!=bv: raise ValueError('B 站视频编号不符')
        save(folder/'source.json',raw)
    view = raw['view']
    if view['bvid']!=bv: raise ValueError('缓存 BV 不符')
    page = next(x for x in view['pages'] if x['page']==case['page'])
    p = dict(page=page['page'],cid=page['cid'],part_title=page.get('part',''),
             duration_sec=page['duration'],url=f"https://www.bilibili.com/video/{bv}?p={page['page']}")
    event = dict(bvid=bv,bilibili=dict(title=view['title']))
    key = a.key(event,p)
    src = next((x for x in (a.D/'audio').rglob(key+'.m4a') if x.is_file()),None)
    if src is None:
        src = folder/(key+'.m4a')
        if not src.exists():
            print('缺少本地音轨，下载至实验目录',bv,flush=True)
            a.download(event,p,destination=src)
    start,end = case['start'],case['end']
    if p['duration_sec']<end-1: raise ValueError(f'{key} 时长不足，请核对分 P')
    sig = fingerprint([key,digest(src),start,end,m.AUDIO_FILTER])
    wav = folder/(sig+'.wav')
    if not wav.exists():
        tmp = folder/'new.tmp.wav'
        m.convert(src,tmp,start,end-start)
        if wav_info(tmp)[0]<end-start-1: raise ValueError('本地音频未覆盖指定时段')
        tmp.replace(wav)
    duration,pcm_hash = wav_info(wav)
    if abs(duration-(end-start))>1: raise ValueError('片段时长异常')
    return wav,dict(key=key,start=start,end=start+duration,pcm_hash=pcm_hash),event,p


def asr_worker(path):
    import migration as m
    import compare25
    from zj.terms28 import correct_rows
    job = a.read(path)
    ref = job['ref']
    started = time.perf_counter()
    rows,_ = compare25.reference_asr(Path(job['wav']),path.parent/'chunks',ref['start'],job['prompt'])
    rows = m.clip_rows(rows,ref['start'],ref['end'])
    fused,_ = m.fuse_qwen3_and_official_subtitles(rows,[])
    rows = correct_rows(m.clip_rows(fused,ref['start'],ref['end']),job['event'])
    if not rows: raise ValueError('Qwen 没有可用台词，已停止本段')
    save(path.with_suffix('.out'),dict(seconds=time.perf_counter()-started,
         rows=[{k:r[k] for k in ('start_sec','end_sec','content')} for r in rows]))


def guest_ref(case,folder):
    import migration as m
    from zj.terms28 import context
    wav,ref,e,p = guest_audio(case,folder)
    prompt = context(e,p,m.CONTEXT)
    sig = fingerprint([ref,prompt,a.cfg.get('aligner_cpu'),a.read(ROOT/'config'/'correction_rules.json'),
        model_stamp(a.M/'Qwen3-ASR-1.7B'),model_stamp(a.M/'Qwen3-ForcedAligner-0.6B'),
        [digest(ROOT/name) for name in ('compare25.py','migration.py','zj/terms28.py','zj/fusion.py')]])
    path = folder/sig/'asr.json'
    if not path.with_suffix('.out').is_file():
        save(path,dict(wav=str(wav),ref=ref,prompt=prompt,event=e))
        subprocess.run([sys.executable,str(ENTRY),'asr',str(path)],check=True)
    else: print('复用 Qwen 字幕',flush=True)
    res = a.read(path.with_suffix('.out'))
    return wav,dict(ref,rows=res['rows']),res['seconds']


def compute(case,old,bank):
    from multi_lab import environment
    bv = case['key'].split('_')[0] if old else case['bvid']
    folder = HOME/'cache'/bv
    folder.mkdir(parents=True,exist_ok=True)
    if old:
        from tools28 import original_pcm
        from lab216 import clean_job
        ref = case
        wav = folder/'fixed.wav'
        clean_job(ref,wav,original_pcm(ref,folder))
        seconds = None
    else:
        wav,ref,seconds = guest_ref(case,folder)
    # No reference answers, hand edits, or metadata roster enter the feature worker.
    clean = dict(ref,rows=[{k:r[k] for k in ('start_sec','end_sec','content')} for r in ref['rows']])
    tag = fingerprint([ref['pcm_hash'],digest(ROOT/'multi_model_worker.py'),
                       model_stamp(a.M/'Nemotron-3-Diarization')])
    path = folder/(tag+'.nem.json')
    if not path.exists():
        print('Nemotron 人数与时间轴',flush=True)
        tmp = folder/'nem.tmp.json'
        subprocess.run(environment('nemotron')+[str(ROOT/'multi_model_worker.py'),'nemotron',str(wav),str(tmp)],check=True)
        if not a.read(tmp)['segments']: raise ValueError('Nemotron 无结果')
        tmp.replace(path)
    else: print('复用 Nemotron 时间轴',flush=True)
    raw = a.read(path)
    stamp = fingerprint([bank,clean,raw['segments'],[digest(ROOT/name) for name in
        ('k219.py','speaker215.py','lab216.py','dual_worker.py','zj/engine.py','multi_lab.py','speaker28.py')]])
    task = folder/(stamp+'.json')
    if not task.with_suffix('.out').is_file():
        print('枝江 B、C、J 与局部独讲声纹，整场留出对照',flush=True)
        save(task,[dict(wav=str(wav),ref=clean,raw=raw)])
        env = dict(os.environ,OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
        subprocess.run([sys.executable,str(ROOT/'k219.py'),'worker',str(task)],check=True,env=env)
    else: print('复用声纹证据',flush=True)
    data = a.read(task.with_suffix('.out'))
    if data['bank']!=bank or digest(BANK)!=bank or data['labels']!=LABELS:
        raise ValueError('声纹库已变化或姓名顺序不一致')
    doc = data['sources'][0]
    doc.update(asr_seconds=seconds,audio=wav.name)
    return attach(doc,ref,bank,data['bank_size'],old)


def attach(doc,ref,bank,size,old):
    if doc['key']!=ref['key']: raise ValueError('测试编号不匹配')
    bv = ref['key'].split('_')[0]
    case = None if old else GUESTS[bv]
    allowed = LABELS if old else [NAMES[k] for k in case['participants']]
    if not set(allowed)<=set(LABELS): raise ValueError('测试范围超出六人库')
    for lane in doc['lanes'].values():
        for row,t in zip(lane['rows'],ref['rows'],strict=True):
            if (abs(row['start']+ref['start']-t['start_sec'])>.001 or
                abs(row['end']+ref['start']-t['end_sec'])>.001 or row['text']!=t['content']):
                raise ValueError('字幕时间或内容与固定复核不匹配')
            row['truth'] = t.get('truth') if old and t.get('kind') not in ('未审','待定') else None
    return dict(doc,bank=bank,bank_size=size,bvid=bv,group='fixed' if old else 'guest',
                allowed=allowed,has_other=False if old else case['has_other'],
                offset=ref['start'],end=ref['end'],pcm_hash=ref['pcm_hash'])


def from_old(path):
    data = a.read(path)
    if data['labels']!=LABELS: raise ValueError('2.19 姓名顺序不一致')
    by_key = {d['key']:d for d in data['sources']}
    return [attach(by_key[r['key']],r,data['bank'],data['bank_size'],True) for r in refs()]


def active():
    return a.read(HOME/'active.json',{})


def install(doc):
    # Per-BV checkpoint, so a later failure cannot drop a successful recording.
    key = fingerprint(doc)
    save(HOME/'runs'/(key+'.json'),doc)
    index = active()
    index[doc['bvid']] = key
    save(HOME/'active.json',index)


def load_docs():
    docs = [a.read(HOME/'runs'/(k+'.json')) for k in active().values()]
    # The saved acoustic evidence contains all six voices. Reapply the new
    # roster in memory before N3/N7/N8 evaluate an existing five-name run.
    case = GUESTS[CHENZAI_CASE]
    for doc in docs:
        if (doc['bvid']==CHENZAI_CASE and doc['group']=='guest'
                and doc['key'].startswith(f"{CHENZAI_CASE}_P{case['page']}_")
                and doc['offset']==case['start'] and abs(doc['end']-case['end'])<=1):
            doc['allowed'] = [NAMES[pid] for pid in case['participants']]
    return docs


def review_id(doc):
    rows = doc['lanes']['full']['rows']
    return fingerprint([doc['key'],doc['offset'],doc['pcm_hash'],
                        [(r['start'],r['end'],r['text']) for r in rows]])


def marks(doc):
    return a.read(HOME/'reviews'/(review_id(doc)+'.json'),{})


def role_path(doc):
    return HOME/'dual_roles'/(review_id(doc)+'.json')


def audit_set(rows, clip_id):
    # Disjoint groups. Choose the control sample independently of user labels.
    buckets = {'threshold':[], 'roster':[], 'control':[]}
    stable = []
    for i,row in enumerate(rows):
        p = row['pred']
        if len({members(p[x]) for x in ('Open-L','Open','Open-H')})>1:
            buckets['threshold'].append(i)
        elif members(p['Open'])!=members(p['List']):
            buckets['roster'].append(i)
        else:
            stable.append(i)
    sample = sorted(stable,key=lambda i:fingerprint([clip_id,i]))[:12]
    buckets['control'] = sorted(sample)
    return buckets


def evaluate(docs):
    report = dict(version='2.21',labels=LABELS,methods=list(MODES),sources=[],summary={},
                  rules=digest(ROOT/'k221_rules.py'))
    report['review_version'] = '2.28'
    report['rules_228'] = digest(ROOT/'k228.py')
    report['rules_224'] = digest(ROOT/'k224.py')
    report['methods_224'] = list(k224.MODES)
    report['rules_223'] = digest(ROOT/'k223.py')
    report['methods_223'] = list(k223.MODES)
    report['rules_222'] = digest(ROOT/'k222.py')
    report['methods_222'] = list(k222.MODES)
    report['comparison_222'] = {}
    groups = {}
    report['missing_guest'] = [bv for bv in GUESTS if not any(d['bvid']==bv for d in docs)]
    report['last_attempts'] = a.read(HOME/'attempts.json',{})
    batches = {}
    for doc in docs:
        out = {k:v for k,v in doc.items() if k not in ('lanes','audio')}
        report['sources'].append(out)
        out['lanes'] = {}
        out['review_id'] = review_id(doc)
        reviewed = marks(doc) if doc['group']=='guest' else {}
        roles = a.read(role_path(doc),{})
        for label,lane in doc['lanes'].items():
            rows = []
            decisions = predict(lane,LABELS,doc['allowed'],doc['has_other'])
            for i,(r,d) in enumerate(zip(lane['rows'],decisions,strict=True)):
                truth = r['truth'] if doc['group']=='fixed' else reviewed.get(str(i))
                rows.append(dict(r,truth=truth,base=r['pred'],**d))
            pairs = [(r['truth'],r['pred']) for r in rows]
            if doc['group']=='guest':
                audit = audit_set(rows,out['review_id'])
                for category,indices in audit.items():
                    for i in indices: rows[i]['audit'] = category
                for i,r in enumerate(rows):
                    r['review_status'] = ('unreviewed' if str(i) not in reviewed
                                          else 'uncertain' if r['truth'] is None else 'reviewed')
            key = (doc['group'],label,doc['bank'])
            batches.setdefault(key,[]).extend(pairs)
            out['lanes'][label] = dict(lane,rows=rows,metrics=metrics(pairs))
            k222.apply(out['lanes'][label],LABELS,doc['allowed'],doc['has_other'],roles)
            groups.setdefault(key,[]).extend(rows)
    for (group,label,bank),pairs in batches.items():
        report['comparison_222'][f'{group}/{label}/{bank}'] = k222.summarize(groups[group,label,bank])
        report['summary'][f'{group}/{label}/{bank}'] = dict(total=len(pairs),metrics=metrics(pairs))
    k223.refresh(report,recalculate=True)
    k224.refresh(report,recalculate=True)
    return k228.refresh(report,recalculate=True)


def publish(docs=None,verbose=True):
    report = evaluate(load_docs() if docs is None else docs)
    if not report['sources']: raise ValueError('没有实验数据，请先运行 N → 1')
    save(RESULT,report)
    if verbose:
        if report['missing_guest']:
            print('本次汇总缺少',', '.join(report['missing_guest']),'可用 N → 6 单独补跑')
        for key,item in report['summary'].items():
            group,lane,bank = key.split('/')
            print('固定两段' if group=='fixed' else '有其他人',lane,bank[:10], '已审',
                  item['metrics']['J'].get('n',0),'/',item['total'])
            for tag,m in item['metrics'].items():
                if m.get('n'):
                    print(f"{tag:10s} {m['ok']}/{m['n']}  双人全对 {m['dual_exact']}/{m['true_dual']}  单误双 {m['false_dual']}  纯其他误认 {m['guest_as_known']}/{m['guest_only']}")
        for doc in report['sources']:
            if doc['group']!='guest': continue
            lane = 'holdout' if 'holdout' in doc['lanes'] else 'full'
            stats = doc['lanes'][lane]['metrics']
            print(doc['bvid'],lane,'共',stats['J']['total'],'句，含其他人 / 双人（模型输出，未经人工确认）')
            print('  '.join(f"{k} {stats[k]['output_other']}/{stats[k]['output_dual']}"
                            for k in ('J','K7-plus','List','Open-L','Open','Open-H')))
        for key,stats in report['comparison_222'].items():
            print('2.22',key[:23])
            for mode,m in stats.items():
                if m:
                    print(mode,'严格',m['exact'],'/',m['n'],'已细分或单人',m['accepted'],'/',m['rated'],
                          '双人待细分',m.get('dual_pending',0),'单误双',m['false_dual'])
        k223.print_report(report)
        k224.print_report(report)
        k228.print_report(report)
        view=RESULT.with_name('N228_report.html')
        k228.write_report(report,view)
        print('逐句对照',view)
        print('回传文件',RESULT)
    return report


def run(choice):
    if choice=='4':
        if not OLD.exists(): raise ValueError('缺少 '+str(OLD))
        for doc in from_old(OLD): install(doc)
        return publish()
    if choice=='0':
        subprocess.run([sys.executable,str(ROOT/'k219.py')],check=True)
        return
    if choice=='8':
        from k222_review import serve
        return serve(sys.modules[__name__])
    if choice=='3':
        from k221_review import serve
        return serve(sys.modules[__name__])
    if choice=='7': return publish()
    cases = list(TESTS) if choice in ('1','2','6') else []
    if choice=='6':
        for i,t in enumerate(cases,1): print(i,t['bvid'],*[NAMES[k] for k in t['participants']])
        no = input('第几段 > ').strip()
        if no not in ('1','2','3'): return
        cases = [cases[int(no)-1]]
    if not BANK.exists(): raise ValueError('找不到六人库，请核对菜单 8 的建库结果')
    bank = digest(BANK)
    from lab216 import read_bank
    import dual_worker as dw
    read_bank(*dw.inputs())
    todo = []
    if choice in ('1','5'):
        reused = False
        if choice=='1' and OLD.exists():
            try:
                old = from_old(OLD)
                if old and all(x['bank']==bank for x in old):
                    for doc in old: install(doc)
                    reused = True
                    print('原两段复用 2.19，免转写、免推理')
            except (ValueError,TypeError,KeyError) as ex:
                print('2.19 记录不匹配，将重新提取',ex)
        if not reused: todo.extend((r,True) for r in refs())
    todo.extend((t,False) for t in cases)
    failures = []
    attempts = a.read(HOME/'attempts.json',{})
    for i,(case,old) in enumerate(todo,1):
        bv = case.get('key') or case['bvid']
        print(f'[{i}/{len(todo)}] {bv}',flush=True)
        key = bv.split('_')[0]
        attempts[key] = dict(status='started')
        save(HOME/'attempts.json',attempts)
        try:
            install(compute(case,old,bank))
            attempts[key] = dict(status='completed')
            save(HOME/'attempts.json',attempts)
            publish(verbose=False)
        except Exception as ex:
            failures.append(bv)
            import traceback
            frames = traceback.extract_tb(ex.__traceback__)
            stage = next((f.name for f in reversed(frames) if Path(f.filename).name==ENTRY.name),'unknown')
            if isinstance(ex,subprocess.CalledProcessError):
                cmd = [Path(str(s)).name for s in ex.cmd] if isinstance(ex.cmd,list) else []
                if 'multi_model_worker.py' in cmd: stage='nemotron'
                elif 'k219.py' in cmd: stage='voice'
                elif 'asr' in cmd: stage='qwen'
            attempts[key] = dict(status='failed',stage=stage,error=type(ex).__name__,
                                 exit_code=getattr(ex,'returncode',None))
            save(HOME/'attempts.json',attempts)
            # Local traceback only. Never embed local paths or URLs in the shared report.
            (HOME/(key+'.error.log')).write_text(traceback.format_exc(),encoding='utf8')
            print('本段失败，保留上次成功记录',bv,ex,flush=True)
            if not BANK.exists() or digest(BANK)!=bank: raise
    if active(): publish()
    if failures:
        save(HOME/'last_failure.json',dict(failed=failures))
        print('未完成，请重试。已有结果可能为历史记录，按库指纹分组',failures)
    if cases and any(bv in active() for bv in GUESTS):
        print('进入 N → 3 可续审，未审核行不计入成绩。')


def main():
    print('N  K6 / K7  2.28   只读六人库（含臣在）')
    print('1 五段对照（默认）  2 只跑三段有其他人的录播  3 连续复核 / 分歧快审')
    print('4 回放 2.19 JSON    5 原两段重新计算或读缓存  6 单选一段有其他人的录播')
    print('7 访客与单双人新旧对照（读缓存）  8 仅复核双人类型  0 旧版 2.19 全参数实验    Q 返回')
    c = input('选择 [1] > ').strip() or '1'
    if c in list('012345678'): run(c)


if __name__=='__main__':
    try:
        if sys.argv[1:2]==['asr']: asr_worker(Path(sys.argv[2]))
        elif len(sys.argv)>1: run(sys.argv[1])
        else: main()
    except KeyboardInterrupt: print('已停止，已完成的步骤保留。')
